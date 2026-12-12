# -*- coding: utf-8 -*-
"""
selftest.py —— 无硬件自测：用 Python 复刻 boot_jig/src/dis_update.c 的接收状态机，
让 IapSession 对着它跑一遍完整升级，校验：
  1) CRC16-CCITT 与 boot 的 YModemCrc 一致
  2) 帧格式/命令/索引导航正确
  3) AES 与 CRC 顺序（CRC 算密文）
  4) 收尾探测帧能把 boot 从 finishflg=1 推到 0x42
  5) 最终 flash 内容 == 原始固件（补 0xFF 后）
运行：python selftest.py [固件路径]
"""

import os
import sys

import protocols as P

try:
    from Crypto.Cipher import AES
except Exception:
    AES = None

APP_START = 0x08002800


def dec_block(chain, blk):
    d = AES.new(P.AES_KEY, AES.MODE_ECB).decrypt(blk)
    return bytes(a ^ b for a, b in zip(d, chain))


class FakeBoot(object):
    """照抄 dis_update_pro 的判定顺序（0x10 / 0x40 / 0x41 / 收尾）。"""

    def __init__(self):
        self.buf = bytearray()
        self.flash = bytearray()
        self.rev = 0
        self.total = 0
        self.crc_total = 0
        self.crc_calc = 0
        self.finishflg = 0
        self.checkok = 0
        self.eraseflg = 0
        self.chain = b'\x00' * 16
        self.out = None
        self.log = []

    # ---------------- 主循环里的收尾动作 ----------------
    def _mainloop(self):
        if self.finishflg == 1:
            self.checkok = 1 if self.crc_calc == self.crc_total else 0
            self.finishflg = 2

    def _reply(self, cmd, pct=0, idx=0, ok=0):
        f = bytearray(20)
        f[0], f[1] = 0xAA, 0x55
        f[2] = pct & 0xFF
        f[6] = ok
        f[14] = idx & 0xFF
        f[15] = (idx >> 8) & 0xFF
        f[16] = 0x70
        f[17] = cmd
        c = P.crc16(f[2:18])
        f[18] = (c >> 8) & 0xFF
        f[19] = c & 0xFF
        self.out(bytes(f))

    def feed(self, data):
        self.buf.extend(data)
        while len(self.buf) >= 20:
            if self.buf[0] != 0xAA or self.buf[1] != 0x55:
                del self.buf[0]
                continue
            hdr = bytes(self.buf[:20])
            if P.crc16(hdr[2:18]) != ((hdr[18] << 8) | hdr[19]):
                del self.buf[0]
                continue
            cmd = hdr[17]
            need = 20
            nb = hdr[4] | (hdr[5] << 8)
            if cmd == P.IAP_CMD_DATA:
                need = 20 + nb * 16
            if len(self.buf) < need:
                return
            frame = bytes(self.buf[:need])
            del self.buf[:need]
            self._handle(hdr, frame)

    def _handle(self, f, frame):
        cmd = f[17]
        if cmd == P.IAP_CMD_START:
            self.rev = self.total = 0
            self.crc_total = self.crc_calc = 0
            self.finishflg = 0
            self._reply(0x40)
            return

        if cmd == P.IAP_CMD_INFO:
            self.crc_total = (f[2] << 8) | f[3]
            self.total = f[14] | (f[15] << 8)
            self.rev = 0
            self.crc_calc = 0
            self.chain = b'\x00' * 16
            self.finishflg = 0
            self.checkok = 0
            if self.eraseflg == 0:
                self.flash = bytearray(self.total * 16)
                self.eraseflg = 1
            self._reply(0x41, 0, self.rev)
            return

        if cmd == P.IAP_CMD_DATA:
            if self.total == 0:
                self._reply(0x40)
                return
            if self.rev < self.total:
                idx = f[14] | (f[15] << 8)
                nb = f[4] | (f[5] << 8)
                if self.rev == idx and nb <= 27:
                    payload = frame[20:20 + nb * 16]
                    if ((f[2] << 8) | f[3]) == P.crc16(payload):
                        self.crc_calc = P.crc16(payload, self.crc_calc)
                        for i in range(nb):
                            blk = payload[i * 16:(i + 1) * 16]
                            self.flash[self.rev * 16 + i * 16:
                                       self.rev * 16 + i * 16 + 16] = \
                                dec_block(self.chain, blk) if AES else blk
                            self.chain = blk
                        self.rev += nb
                        self.eraseflg = 0
                self._reply(0x41, self.rev * 100 // self.total, self.rev)
            else:
                if self.finishflg < 2:
                    self.finishflg = 1
                    self._reply(0x41, 0, 0xFFFF)
                else:
                    if self.checkok == 0:
                        self._reply(0x42, 0, 0xFFFF, 0)
                    else:
                        self._reply(0x42, 100, 0xFFFF, 1)
            return

        self.log.append('未知命令 0x%02X' % cmd)

    def run_mainloop(self):
        self._mainloop()


def main():
    fw = sys.argv[1] if len(sys.argv) > 1 else None
    if not fw:
        cand = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            '..', 'mbtoolcode', 'app_motor_control',
                            'project', 'obj', 'singlewheel_spi.bin')
        cand = os.path.normpath(cand)
        if os.path.exists(cand):
            fw = cand
    if not fw or not os.path.exists(fw):
        print('找不到固件，请传入 .bin 路径')
        return 2

    ok = True

    # 1) CRC 自检
    c = P.crc16(b'123456789')
    print('CRC16("123456789") = 0x%04X  %s' % (c, 'OK' if c == 0x31C3 else 'FAIL'))
    ok &= (c == 0x31C3)

    # 2) 真实固件跑完整流程
    data = open(fw, 'rb').read()
    stream, blocks = P.prepare_firmware(data, encrypt=(AES is not None))
    print('固件 %d B -> %d B, %d 块' % (len(data), len(stream), blocks))

    boot = FakeBoot()
    sess = P.IapSession(lambda b: None, lambda s: None, blocks=27, timeout=0.5,
                        retry=3)
    boot.out = sess.feed
    sess.send = boot.feed          # 上位机发出的字节直接进 boot
    sess.timeout = 0.5

    # 模拟真实串口：boot 回帧后走主循环检查
    orig_handle = boot._handle

    def handle_and_loop(f, frame):
        orig_handle(f, frame)
        boot.run_mainloop()
    boot._handle = handle_and_loop

    res = sess.run(stream, blocks)
    print('IapSession 返回：%s' % res)
    ok &= bool(res)

    # 3) 内容比对：boot 落盘的是**解密后**的明文
    if AES:
        plain = AES.new(P.AES_KEY, AES.MODE_CBC, b'\x00' * 16).decrypt(stream)
    else:
        plain = stream
    got = bytes(boot.flash)
    same = got[:len(plain)] == plain
    print('flash 长度 %d，与原始固件（补 0xFF）一致：%s'
          % (len(got), 'OK' if same else 'FAIL'))
    ok &= same

    if AES:
        head = plain[:len(data)]
        print('解密后与原始固件一致：%s' % ('OK' if head == data else 'FAIL'))
        ok &= (head == data)

    # 4) HOST 帧回环
    hp = P.HostParser()
    fr = P.host_frame(P.CMD_INFO)
    got_cmd = [c for c, _ in hp.feed(fr + P.host_frame(P.CMD_PING, b'\x01\x02'))]
    print('HOST 帧解析：%s  %s' % (got_cmd, 'OK' if got_cmd == [P.CMD_INFO, P.CMD_PING] else 'FAIL'))
    ok &= (got_cmd == [P.CMD_INFO, P.CMD_PING])

    print('\n=== 自测%s ===' % ('通过' if ok else '失败'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())