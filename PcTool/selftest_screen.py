# -*- coding: utf-8 -*-
"""
selftest_screen.py —— 屏下载协议无硬件自测
复刻《串口在线下载文件功能说明》(AppNote44) 的接收端状态机，让 screen.ScreenSession 当发送端跑一遍：
  850501 握手 → 850502 文件信息 → 数据包(2048+2) → 850503 C5/5D/CC → 850504/05 容量 → 850506 结束
校验：帧格式、LEN、文件名规则、包校验、落盘内容一致。
"""

import os
import sys
import tempfile

import screen as S

CAP0 = 0x51C000


class FakeScreen(object):
    def __init__(self):
        self.buf = bytearray()
        self.crc_on = False
        self.name = None
        self.size = 0
        self.mode = 1
        self.got = bytearray()
        self.saved = {}
        self.cap = CAP0
        self.restarted = False
        self.frames = 0
        self.in_data = False
        self.out = None

    # ---- 发 ----
    def _tx(self, sub, payload=b''):
        self.out(S.build(sub, payload, self.crc_on))

    # ---- 收 ----
    def feed(self, data):
        self.buf.extend(data)
        while True:
            # 数据阶段：裸字节，按 2048+2 切
            if self.in_data:
                remain = self.size - len(self.got)
                n = min(S.PACK_DATA, remain) + 2
                if len(self.buf) < n:
                    return
                pkt = bytes(self.buf[:n])
                del self.buf[:n]
                self._on_data(pkt)
                continue

            i = self.buf.find(S.SOF)
            if i < 0:
                return
            if i > 0:
                del self.buf[:i]
            if len(self.buf) < 4:
                return
            ln = self.buf[2]
            total = 3 + ln
            if len(self.buf) < total:
                return
            f = bytes(self.buf[:total])
            del self.buf[:total]
            self._on_cmd(f)

    def _on_cmd(self, f):
        self.frames += 1
        sub = f[5]
        body = f[6:len(f) - (2 if self.crc_on else 0)]
        if sub == S.SUB_HS:
            self._tx(S.SUB_HS, bytes([body[0]]))
        elif sub == S.SUB_FILE:
            self.size = int.from_bytes(body[0:4], 'big')
            self.mode = body[4]
            self.name = body[5:].decode('ascii')
            ok, _ = S.valid_filename(self.name)
            if not ok or self.size > self.cap:
                self._tx(S.SUB_RSP, bytes([S.RSP_BAD]))
                self.size = 0
                return
            self.got = bytearray()
            self.in_data = True
            self._tx(S.SUB_RSP, bytes([S.RSP_OK]))
        elif sub == S.SUB_CAP:
            if body[0] == 0xAA:
                self._tx(S.SUB_CAP_RSP, self.cap.to_bytes(4, 'big'))
            else:
                self.saved.clear()
                self.cap = CAP0
                self._tx(S.SUB_CAP_RSP, self.cap.to_bytes(4, 'big'))
        elif sub == S.SUB_END:
            self.restarted = True

    def _on_data(self, pkt):
        data, tail = pkt[:-2], pkt[-2:]
        v = S.crc16(data) if self.mode == 1 else S.sum16(data)
        if tail != bytes([v & 0xFF, (v >> 8) & 0xFF]):
            self._tx(S.SUB_RSP, bytes([S.RSP_PACK_ERR]))
            return
        self.got.extend(data)
        self._tx(S.SUB_RSP, bytes([S.RSP_OK]))
        if len(self.got) >= self.size:
            self.saved[self.name] = bytes(self.got[:self.size])
            self.cap -= (self.size + 4095) // 4096 * 4096
            self.in_data = False
            self._tx(S.SUB_RSP, bytes([S.RSP_BUSY]))
            self._tx(S.SUB_RSP, bytes([S.RSP_SAVED]))
            self.size = 0


def main():
    ok = True
    tmp = tempfile.mkdtemp(prefix='vtc_')

    # 1) 厂家 CRC 独立样例：80 03 00 01 -> 数值 0x2418 -> 线路字节 18 24
    crc_sample = bytes.fromhex('80 03 00 01')
    crc_value = S.crc16(crc_sample)
    crc_wire = bytes([crc_value & 0xFF, (crc_value >> 8) & 0xFF])
    crc_ok = (crc_value == 0x2418 and crc_wire == b'\x18\x24')
    print('VGUS CRC 厂家样例：值=0x%04X 线路=%s %s' % (
        crc_value, crc_wire.hex(' ').upper(), 'OK' if crc_ok else 'FAIL'))
    ok &= crc_ok

    # 2) 文件名规则
    for name, want in [('VTc_Project.bin', True), ('VTc_Firmware.bin', True),
                       ('12.RIMG', True), ('abc.bin', False), ('VTc Project.bin', False)]:
        got, kind = S.valid_filename(os.path.join(tmp, name))
        flag = 'OK' if got == want else 'FAIL'
        print('文件名 %-18s -> %-5s %s  (%s)' % (name, got, flag, kind))
        ok &= (got == want)

    # 2) 造一个 5000 字节工程（跨 3 个数据包）
    p = os.path.join(tmp, 'VTc_Project.bin')
    payload = bytes((i * 7 + 3) & 0xFF for i in range(5000))
    open(p, 'wb').write(payload)

    scr = FakeScreen()
    logs = []
    sess = S.ScreenSession(lambda b: None, logs.append, timeout=0.5)
    scr.out = sess.feed
    sess.send = scr.feed

    if not sess.handshake(2):
        print('握手 FAIL')
        return 1
    if not sess.download(p, mode=1):
        print('下载 FAIL')
        return 1

    same = scr.saved.get('VTc_Project.bin') == payload
    print('落盘内容一致：%s（%d 字节）' % ('OK' if same else 'FAIL', len(scr.saved.get('VTc_Project.bin', b''))))
    ok &= same

    cap = scr.cap
    got_cap = sess.query_capacity()
    print('容量查询：屏=%d 会话=%s %s' % (cap, got_cap, 'OK' if got_cap == cap else 'FAIL'))
    ok &= (got_cap == cap)

    sess.clear_appendix()
    print('清空追加后容量：%d %s' % (scr.cap, 'OK' if scr.cap == CAP0 else 'FAIL'))
    ok &= (scr.cap == CAP0)

    sess.finish()
    print('850506 结束指令：%s' % ('OK' if scr.restarted else 'FAIL'))
    ok &= scr.restarted

    print('\n=== 屏下载协议自测%s ===' % ('通过' if ok else '失败'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())