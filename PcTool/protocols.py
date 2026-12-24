# -*- coding: utf-8 -*-
"""
protocols.py —— 三套协议的打包/解包
------------------------------------------------
1) HOST 帧（APP 运行态，UART4）：A5 5A | LEN | CMD | DATA | SUM
2) IAP 帧（boot 升级态，UART4）：AA 55 | 16B 载荷 | CRC16(H) CRC16(L)
3) VGUS 帧（屏，USART3）：A5 5A | LEN | CMD | DATA   —— 调试页直接用裸字节发
"""

import os
import queue
import struct
import time

# ======================================================================
# CRC16-CCITT（poly 0x1021，初值 0，MSB first，与 boot 的 YModemCrc 一致）
# ======================================================================
def crc16(data, crc=0):
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc & 0xFFFF


# ======================================================================
# HOST 帧（上位机 <-> APP）
# ======================================================================
HOST_SOF = b'\xA5\x5A'

CMD_PING = 0x01
CMD_BRIDGE = 0x02
CMD_UNBRIDGE = 0x03
CMD_STATUS = 0x04
CMD_UPGRADE = 0x05
CMD_INFO = 0x06
CMD_VGUS_RAW = 0x10
CMD_VGUS_READ = 0x11          # 直发 + 回读屏应答（0x91）
CMD_MANUAL_MODE = 0x20        # 1=进入人工核对并全停，0=退出
CMD_MANUAL_OUT = 0x21         # [输出ID, 0/1]；ID=0 为全部关闭
CMD_MANUAL_IN = 0x22          # 读取实体按键、检测输入和实际输出状态
CMD_ADC_DIAG = 0x23           # 人工模式下读取 ADS131 ID、DRDY 和连续两帧原始码
CMD_ADC_REG = 0x24            # 人工模式下只读一个 ADS131 寄存器
CMD_ADC_TRACE = 0x25          # 读取一次完整诊断过程中的逐帧响应字
CMD_ADC_FRAME = 0x26          # 读取诊断时保存的完整 6×24 位 DOUT 帧
CMD_DUT_VER_REQ = 0x27        # 人工模式下向被测主板发原生 0x9B 读版本命令
CMD_DUT_COMM_STATUS = 0x28    # 读取 0xBB 应答、机型版本和 USART2 诊断计数

RSP = {0x01: 0x81, 0x02: 0x82, 0x03: 0x83, 0x04: 0x84, 0x05: 0x85, 0x06: 0x86,
       0x10: 0x91, 0x11: 0x91, 0x20: 0xA0, 0x21: 0xA1, 0x22: 0xA2,
       0x23: 0xA3, 0x24: 0xA4, 0x25: 0xA5, 0x26: 0xA6,
       0x27: 0xA7, 0x28: 0xA8}

MANUAL_OUT_ALL_OFF = 0
MANUAL_OUT_RELAY = 1             # PC13 主板供电继电器
MANUAL_OUT_POWER_KEY = 2         # PC15 主板开机键
MANUAL_OUT_LED1 = 3
MANUAL_OUT_LED2 = 4
MANUAL_OUT_LED3 = 5
MANUAL_OUT_TEST_LED = 6          # PC1 测试键灯
MANUAL_OUT_DISCHARGE = 7         # PD0 残电排放；开启前固件先断主供电


def host_frame(cmd, data=b''):
    ln = 1 + len(data) + 1
    s = ln + cmd + sum(data)
    return bytes([0xA5, 0x5A, ln & 0xFF, cmd]) + data + bytes([s & 0xFF])


class HostParser(object):
    """HOST 帧解析：逐字节喂，回调 (cmd, data)。"""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        out = []
        for b in data:
            self.buf.append(b)
            if len(self.buf) < 2:
                continue
            if self.buf[0] != 0xA5 or self.buf[1] != 0x5A:
                self.buf.pop(0)
                continue
            if len(self.buf) < 3:
                continue
            ln = self.buf[2]
            if ln < 2 or ln > 42:
                self.buf = self.buf[1:]
                continue
            total = 3 + ln
            if len(self.buf) < total:
                continue
            frame = bytes(self.buf[:total])
            self.buf = self.buf[total:]
            if (ln + frame[3] + sum(frame[4:total - 1])) & 0xFF == frame[total - 1]:
                out.append((frame[3], frame[4:total - 1]))
        return out


# ======================================================================
# IAP 帧（上位机 -> boot）
# ======================================================================
IAP_SOF = b'\xAA\x55'
IAP_CMD_START = 0x10
IAP_CMD_INFO = 0x40
IAP_CMD_DATA = 0x41
IAP_CMD_RESULT = 0x42

JIG_APP_ADDR = 0x08002800
JIG_APP_MAX = 0x0003D000

AES_KEY = bytes([
    0x11, 0x96, 0x5C, 0x6C, 0x2A, 0x7D, 0x1A, 0x18,
    0x2B, 0x4C, 0xE2, 0x27, 0x45, 0xD9, 0x48, 0xBD,
    0xE2, 0xAB, 0xCA, 0x7F, 0x36, 0xE2, 0xB2, 0x4A,
    0x4B, 0xB2, 0x3A, 0x29, 0x2A, 0xCF, 0x29, 0x3F,
])


def iap_frame(payload16):
    assert len(payload16) == 16
    c = crc16(payload16)
    return IAP_SOF + payload16 + bytes([(c >> 8) & 0xFF, c & 0xFF])


def iap_frame_info(total_crc, total_blocks):
    p = bytearray(16)
    p[0] = (total_crc >> 8) & 0xFF
    p[1] = total_crc & 0xFF
    p[12] = total_blocks & 0xFF
    p[13] = (total_blocks >> 8) & 0xFF
    p[15] = IAP_CMD_INFO
    return iap_frame(bytes(p))


def iap_frame_data(pack_crc, nblocks, index, blocks):
    p = bytearray(16)
    p[0] = (pack_crc >> 8) & 0xFF
    p[1] = pack_crc & 0xFF
    p[2] = nblocks & 0xFF
    p[3] = 0
    p[12] = index & 0xFF
    p[13] = (index >> 8) & 0xFF
    p[15] = IAP_CMD_DATA
    return iap_frame(bytes(p)) + blocks


def iap_frame_start():
    p = bytearray(16)
    p[15] = IAP_CMD_START
    return iap_frame(bytes(p))


# ======================================================================
# 固件准备
# ======================================================================
def load_firmware(path):
    """返回 (data, base_addr)。支持 .bin 与 Intel HEX。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == '.hex':
        return _load_hex(path)
    return open(path, 'rb').read(), None


def _load_hex(path):
    mem = {}
    base = 0
    low = None
    for line in open(path, 'r', encoding='ascii', errors='ignore'):
        line = line.strip()
        if not line.startswith(':'):
            continue
        raw = bytes.fromhex(line[1:])
        ln, addr, typ = raw[0], (raw[1] << 8) | raw[2], raw[3]
        data = raw[4:4 + ln]
        if typ == 0x00:
            a = base + addr
            for i, b in enumerate(data):
                mem[a + i] = b
            if low is None or a < low:
                low = a
        elif typ == 0x04:
            base = ((data[0] << 8) | data[1]) << 16
        elif typ == 0x02:
            base = ((data[0] << 8) | data[1]) << 4
    if not mem:
        raise ValueError('HEX 文件没有数据记录')
    low = low if low is not None else min(mem)
    high = max(mem)
    if low != JIG_APP_ADDR:
        raise ValueError('HEX 起始地址 0x%08X 不是 APP 区 0x%08X' % (low, JIG_APP_ADDR))
    buf = bytearray(b'\xFF' * (high - low + 1))
    for a, b in mem.items():
        buf[a - low] = b
    return bytes(buf), low


def prepare_firmware(data, encrypt=True):
    """补 0xFF 到 16 字节对齐；可选 AES-256-CBC(IV=0) 加密。
    返回 (stream, blocks)。注意：CRC 一律对最终下发的密文流计算。"""
    if len(data) % 16:
        data = data + b'\xFF' * (16 - len(data) % 16)
    if encrypt:
        from Crypto.Cipher import AES
        data = AES.new(AES_KEY, AES.MODE_CBC, b'\x00' * 16).encrypt(data)
    return data, len(data) // 16


# ======================================================================
# IAP 会话
# ======================================================================
class IapSession(object):
    """在后台线程里跑完整升级流程：0x10 -> 0x40 -> 0x41*N -> 0x41(探测) -> 0x42

    与 boot_jig/src/dis_update.c 严格对齐：
      · 0x10  -> boot 回 0x40（不擦除，只复位接收状态）
      · 0x40  -> boot 擦除并回 0x41，tem[14..15] = 已收块索引（续传用）
      · 0x41  -> boot 回 0x41，索引等于“已接受到的块数”；索引到顶后回 0xFFFF
      · 收到 0xFFFF 说明数据发完，需**再发一包探测帧**（nblocks=0，不写 flash）
        才能让 boot 走完校验并发 0x42 结论（其 finishflg 是两步推进的）
    """

    def __init__(self, send, log, blocks=27, timeout=1.5, retry=5,
                 on_progress=None):
        self.send = send
        self.log = log
        self.blocks = blocks          # 每包块数（boot 上限 27）
        self.timeout = timeout
        self.retry = retry
        self.on_progress = on_progress
        self.q = queue.Queue()
        self.buf = bytearray()

    def feed(self, data):
        """由传输层回调调用，解析 boot 回帧入队。"""
        self.buf.extend(data)
        while True:
            i = self.buf.find(IAP_SOF)
            if i < 0:
                if len(self.buf) > 4096:
                    self.buf.clear()
                return
            if i > 0:
                del self.buf[:i]
            if len(self.buf) < 20:
                return
            frame = bytes(self.buf[:20])
            if crc16(frame[2:18]) != ((frame[18] << 8) | frame[19]):
                del self.buf[0]
                continue
            del self.buf[:20]
            self.q.put((frame[17], frame))

    def _wait(self, want):
        """want 为单值或集合；返回 (cmd, frame, idx)，超时返回 (None, None, None)。"""
        wants = want if isinstance(want, (set, tuple, list)) else (want,)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            try:
                cmd, f = self.q.get(timeout=max(0.01, deadline - time.time()))
            except queue.Empty:
                break
            if cmd not in wants:
                continue
            idx = f[14] | (f[15] << 8)
            return cmd, f, idx
        return None, None, None

    def _probe(self):
        """探测/推进帧：nblocks=0，boot 在 else 分支不碰 flash。"""
        return iap_frame_data(0, 0, 0, b'')

    def run(self, stream, blocks):
        total_crc = crc16(stream)
        npkt = (blocks + self.blocks - 1) // self.blocks
        self.log('固件块数 %d，分 %d 包，总 CRC 0x%04X' % (blocks, npkt, total_crc))
        if self.on_progress:
            self.on_progress(0)

        # ---- 0x10 起始，等 0x40 ----
        for _ in range(self.retry):
            self.send(iap_frame_start())
            cmd, f, _ = self._wait(IAP_CMD_INFO)
            if f is not None:
                self.log('boot 已握手（收到 0x40 应答）')
                break
        else:
            self.log('!! 无应答：确认板子已进升级模式、串口 115200 未被占用')
            return False

        # ---- 0x40 文件信息，等 0x41（可能带回断点） ----
        for _ in range(self.retry):
            self.send(iap_frame_info(total_crc, blocks))
            cmd, f, idx = self._wait(IAP_CMD_DATA)
            if f is not None and idx != 0xFFFF:
                self.log('擦除完成，boot 请求从第 %d 块继续' % idx)
                acked = idx
                break
        else:
            self.log('!! 文件信息未被确认（检查 APP 区大小是否超 240KB）')
            return False

        # ---- 0x41 数据 ----
        stall = 0
        while acked < blocks:
            start = acked
            n = min(self.blocks, blocks - start)
            payload = stream[start * 16:(start + n) * 16]
            frame = iap_frame_data(crc16(payload), n, start, payload)

            moved = False
            for _ in range(self.retry):
                self.send(frame)
                cmd, f, idx = self._wait((IAP_CMD_DATA, IAP_CMD_RESULT))
                if f is None:
                    continue
                if cmd == IAP_CMD_RESULT:
                    acked = blocks          # 万一 boot 直接给了结论
                    moved = True
                    break
                if idx == 0xFFFF:
                    acked = blocks          # 数据已收满，进收尾
                    moved = True
                    break
                if idx > start:
                    acked = idx
                    moved = True
                    break
            if not moved:
                stall += 1
                self.log('…… 第 %d 包未确认，重试（%d/3）' % (start, stall))
                if stall >= 3:
                    self.log('!! 连续丢包，停止（最后确认块 %d/%d）' % (acked, blocks))
                    return False
                continue
            stall = 0
            pct = acked * 100 // max(1, blocks)
            if self.on_progress:
                self.on_progress(pct)
            self.log('进度 %d%%（%d/%d 块）' % (pct, acked, blocks))

        # ---- 收尾：发探测帧，直到 0x42 ----
        f = None
        for i in range(10):
            self.send(self._probe())
            cmd, f2, idx2 = self._wait((IAP_CMD_DATA, IAP_CMD_RESULT))
            if cmd == IAP_CMD_RESULT:
                f = f2
                break
            if cmd == IAP_CMD_DATA and idx2 == 0xFFFF:
                self.log('boot 已收满数据，等待校验…（%d）' % (i + 1))
                continue
            if cmd is None:
                self.log('等待 boot 校验/收尾…（%d）' % (i + 1))
        if f is None:
            self.log('!! 未收到结论帧，请观察板子运行灯/蜂鸣器')
            return False

        ok = (f[6] == 1)
        if self.on_progress:
            self.on_progress(100 if ok else 0)
        self.log('升级结果：%s（末尾标记检查 %s）'
                 % ('成功' if ok else '失败', '通过' if f[6] == 1 else '未通过'))
        return ok