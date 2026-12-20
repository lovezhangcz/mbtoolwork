# -*- coding: utf-8 -*-
"""
screen.py —— VTc 串口屏在线下载协议（发送端）
==================================================
依据：中显《串口在线下载文件功能说明》AppNote44（20241016）

通用帧：A5 5A | LEN | 85 05 | 子命令 | 数据 | [CRC16]
  LEN = 2(指令) + 1(子命令) + len(数据)，屏参启用 CRC 时再加 2
  本项目屏参：115200 / R3=A5 / RA=5A / RC=00 → **CRC 关**，LEN 不含 CRC

子命令：
  01 握手         请求码 0/1:57600/2:115200/3:460800/4:576000/5:921600
  02 文件下载     文件大小(4B 大端) + 单包校验方式(0=SUM,1=CRC16) + 文件名
  03 接收端回复   代码见 RSP_*
  04 追加文件容量 0xAA 查询 / 0x55 清空
  05 容量回复     可用容量(4B 大端)
  06 下载结束     屏立即重启（需屏固件 ≥20241015）

数据包：每包 2048 字节 + 2 字节校验，逐包等 C5；失败 5D 可重发 2 次。
整文件发完后等 CC(成功) / 3A(处理中) / 5B / 5C / 5A。
超时：3s（双方向）。
"""

import os
import queue
import time

SOF = b'\xA5\x5A'
CMD = b'\x85\x05'

SUB_HS = 0x01
SUB_FILE = 0x02
SUB_RSP = 0x03
SUB_CAP = 0x04
SUB_CAP_RSP = 0x05
SUB_END = 0x06

RSP_OK = 0xC5
RSP_SAVED = 0xCC
RSP_PACK_ERR = 0x5D
RSP_DATA_ERR = 0x5C
RSP_SAVE_ERR = 0x5B
RSP_BAD = 0x5A
RSP_BUSY = 0x3A

BAUD_MAP = {0: '当前', 1: 57600, 2: 115200, 3: 460800, 4: 576000, 5: 921600}

PACK_DATA = 2048


def crc16(data, crc=0xFFFF):
    """VGUS ANSI/Modbus CRC16（poly 0xA001、初值 0xFFFF、LSB first）。

    与 Boot 使用的 CRC16-CCITT 完全不同；厂家样例 80 03 00 01 的结果为
    数值 0x2418，在线路上低字节先传，即 18 24。
    """
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xA001) & 0xFFFF if crc & 1 else (crc >> 1) & 0xFFFF
    return crc & 0xFFFF


def sum16(data):
    s = sum(data) & 0xFFFF
    return s


def build(sub, payload=b'', crc_on=False):
    body = CMD + bytes([sub]) + payload
    ln = len(body) + (2 if crc_on else 0)
    frame = SOF + bytes([ln]) + body
    if crc_on:
        c = crc16(frame[3:])
        frame += bytes([c & 0xFF, (c >> 8) & 0xFF])
    return frame


def valid_filename(name):
    """协议要求：仅字母/数字/下划线/点号，且必须 VTc_Project*/VTc_Firmware*/数字编号.RIMG"""
    base = os.path.basename(name)
    for ch in base:
        if not (ch.isalnum() or ch in '_.'):
            return False, '文件名只允许字母/数字/下划线/点号'
    up = base.upper()
    if up.startswith('VTC_PROJECT') and up.endswith('.BIN'):
        return True, '界面工程文件'
    if up.startswith('VTC_FIRMWARE') and up.endswith('.BIN'):
        return True, '屏固件'
    stem = up.rsplit('.', 1)[0]
    if up.endswith('.RIMG') and stem.isdigit():
        return True, '追加文件 RIMG'
    return False, '文件名不符合规范（VTc_ProjectXXX.bin / VTc_Firmware.bin / 数字.RIMG）'


class ScreenSession(object):
    """把 8505 系列指令跑在**已经打开 MCU 透传**的链路上。"""

    def __init__(self, send, log=None, timeout=3.0, crc_on=False):
        self.send = send
        self.log = log or (lambda s: None)
        self.timeout = timeout
        self.crc_on = crc_on
        self.q = queue.Queue()
        self.buf = bytearray()
        self.rspq = queue.Queue()

    # ---------------- 收 ----------------
    def feed(self, data):
        """传输层回调：收到屏的任何字节都往这里丢。"""
        self.buf.extend(data)
        while True:
            i = self.buf.find(SOF)
            if i < 0:
                if len(self.buf) > 4096:
                    self.buf.clear()
                return
            if i > 0:
                del self.buf[:i]
            if len(self.buf) < 4:
                return
            ln = self.buf[2]
            if ln < 3 or ln > 72:
                del self.buf[0]
                continue
            total = 3 + ln
            if len(self.buf) < total:
                return
            frame = bytes(self.buf[:total])
            del self.buf[:total]
            if frame[3:5] != CMD:
                continue
            self._on_frame(frame)

    def _on_frame(self, f):
        sub = f[5]
        payload_end = len(f) - 2 if self.crc_on else len(f)
        payload = f[6:payload_end]
        if sub == SUB_HS:
            self.q.put(('hs', payload))
        elif sub == SUB_RSP:
            self.q.put(('rsp', payload[:1]))
        elif sub == SUB_CAP_RSP:
            self.q.put(('cap', payload))
        else:
            self.q.put(('other', f))

    def _wait(self, kind, timeout=None):
        deadline = time.time() + (timeout or self.timeout)
        while time.time() < deadline:
            try:
                k, v = self.q.get(timeout=max(0.01, deadline - time.time()))
            except queue.Empty:
                break
            if k == kind:
                return v
        return None

    def _drain(self):
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                return

    # ---------------- 握手 ----------------
    def handshake(self, baud_code, retry=5):
        """发 850501，屏会切到下载波特率并原样回声。"""
        self._drain()
        for i in range(retry):
            self.send(build(SUB_HS, bytes([baud_code]), self.crc_on))
            if self._wait('hs', 1.0) is not None:
                self.log('屏握手成功，下载波特率 %s' % BAUD_MAP.get(baud_code, '?'))
                return True
            self.log('握手无应答，重试 %d' % (i + 1))
        self.log('!! 握手失败：确认已进入透传、屏波特率与本端一致')
        return False

    # ---------------- 单文件 ----------------
    def download(self, path, progress=None, mode=1):
        data = open(path, 'rb').read()
        name = os.path.basename(path)
        ok, kind = valid_filename(name)
        if not ok:
            self.log('!! %s' % kind)
            return False
        self.log('开始下载 %s（%s，%d 字节）' % (name, kind, len(data)))

        size = len(data).to_bytes(4, 'big')
        self._drain()
        self.send(build(SUB_FILE, size + bytes([mode]) + name.encode('ascii'), self.crc_on))

        rsp = self._wait('rsp')
        if rsp is None:
            self.log('!! 未收到文件下载应答')
            return False
        if rsp[0] == RSP_BAD:
            self.log('!! 屏拒绝该文件（0x5A 文件信息不符），检查文件名/大小/剩余容量')
            return False
        if rsp[0] != RSP_OK:
            self.log('!! 文件下载指令被拒，代码 0x%02X' % rsp[0])
            return False

        off = 0
        total = len(data)
        while off < total:
            chunk = data[off:off + PACK_DATA]
            tail = (self._pack_check(chunk, mode))
            pkt = chunk + tail
            got_ok = False
            for _ in range(3):          # 协议允许重发 2 次
                self.send(pkt)
                r = self._wait('rsp')
                if r is None:
                    continue
                if r[0] == RSP_OK:
                    got_ok = True
                    break
                if r[0] == RSP_PACK_ERR:
                    self.log('包校验失败，重发第 %d 包' % (off // PACK_DATA))
                    continue
                self.log('!! 数据阶段异常代码 0x%02X' % r[0])
                return False
            if not got_ok:
                self.log('!! 第 %d 包重发 3 次仍失败' % (off // PACK_DATA))
                return False
            off += len(chunk)
            if progress:
                progress(off * 100 // total)

        # 等保存结果
        while True:
            r = self._wait('rsp', 10.0)
            if r is None:
                self.log('!! 未收到保存结果')
                return False
            c = r[0]
            if c == RSP_BUSY:
                self.log('屏正在保存/校验，继续等待…')
                continue
            if c == RSP_SAVED:
                self.log('%s 保存成功' % name)
                return True
            if c == RSP_DATA_ERR:
                self.log('!! 0x5C 文件数据异常（校验不过或格式不对）')
            elif c == RSP_SAVE_ERR:
                self.log('!! 0x5B 文件保存失败（Flash 写入/空间问题）')
            elif c == RSP_BAD:
                self.log('!! 0x5A 文件不符合要求')
            else:
                self.log('!! 未知结果代码 0x%02X' % c)
            return False

    def _pack_check(self, chunk, mode):
        v = crc16(chunk) if mode == 1 else sum16(chunk)
        return bytes([v & 0xFF, (v >> 8) & 0xFF])

    # ---------------- 追加文件容量 ----------------
    def query_capacity(self):
        self._drain()
        self.send(build(SUB_CAP, b'\xAA', self.crc_on))
        p = self._wait('cap')
        if p is None or len(p) < 4:
            self.log('!! 未收到容量回复')
            return None
        cap = int.from_bytes(p[:4], 'big')
        self.log('追加文件可用容量：%d 字节（%.1f KB）' % (cap, cap / 1024.0))
        return cap

    def clear_appendix(self):
        self._drain()
        self.send(build(SUB_CAP, b'\x55', self.crc_on))
        cap = self._wait('cap')
        if cap is None or len(cap) < 4:
            self.log('清空追加文件：未收到容量回复（可能已执行）')
            return None
        c = int.from_bytes(cap[:4], 'big')
        self.log('已清空追加文件，可用容量 %d 字节' % c)
        return c

    def finish(self):
        """850506：屏收到后立即重启（屏固件 ≥20241015）。"""
        self.send(build(SUB_END, b'', self.crc_on))
        self.log('已下发下载结束指令，屏将重启')