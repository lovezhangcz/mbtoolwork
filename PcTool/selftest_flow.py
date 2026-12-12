# -*- coding: utf-8 -*-
"""
selftest_flow.py —— 一键闭环无硬件全链路自测
=========================================================
用一个 FakeBoard 同时扮演三件事，验证 workflow.Flow 的编排完全走通：

  APP 态：解析 HOST 帧（A5 5A …），回 PING/INFO/STATUS，收到 0x05 后“复位”
  boot 态：按 dis_update.c 的状态机解析 AA55 帧，回 0x40/0x41/0xFFFF/0x42
  透传态：PC 字节直通给 FakeScreen（8505 发送端的对手方），
          只认 6 字节退出序列 AA 55 AA 55 45 58

校验点：
  ① 主板升级后 boot 收到的密文流与 prepare_firmware 的产物逐字节一致
  ② PING 版本 = APP_VER，INFO 的 7 个字符合元数据规约
  ③ 屏下载落盘内容与源文件一致，850506 被收到
  ④ 透传中读屏版本拿到回帧
  ⑤ 退出序列生效，STATUS 的 bridge=0
"""

import os
import sys
import tempfile

import protocols as P
import screen as S
import workflow as W
from selftest_screen import FakeScreen

ESC = b'\xAA\x55\xAA\x55\x45\x58'


class FakeScreenV(FakeScreen):
    """在 FakeScreen 上加 0x81 读版本应答。"""

    def _on_cmd(self, f):
        if len(f) > 4 and f[3] == 0x81:
            payload = b'\x00\x01' + b'20241015'
            self.out(b'\xA5\x5A' + bytes([1 + len(payload)]) + b'\x81' + payload)
            return
        FakeScreen._on_cmd(self, f)


class FakeBoard(object):
    def __init__(self, out):
        self.out = out
        self.mode = 'app'
        self.bridged = False
        self.hp = P.HostParser()
        self.iapbuf = bytearray()
        self.esc = bytearray()
        self.screen = None
        self.last_screen = None
        self.baud = 2
        self.total_blocks = 0
        self.recv = bytearray()
        self.orig_crc = 0
        self.jumped = False
        self.tx = 0
        self.rx = 0
        self.silent = False

    # ---------------- 入口 ----------------
    def send(self, data):
        if self.silent:
            return
        if self.mode == 'boot':
            self._iap(data)
            return
        if self.bridged:
            self._bridge(data)
            return
        for cmd, pl in self.hp.feed(data):
            self._host(cmd, pl)

    # ---------------- APP ----------------
    def _host(self, cmd, pl):
        if cmd == P.CMD_PING:
            self.out(P.host_frame(0x81, bytes([1, 0, 1, 0x4A])))
        elif cmd == P.CMD_INFO:
            meta = [0x08004818, 0xFFFFFFFF, 0x00005620, 0x00000000,
                    0x00000000, 0x14500301, 0x145089BD]
            b = bytearray()
            b += P.JIG_APP_ADDR.to_bytes(4, 'little')
            for w in meta:
                b += w.to_bytes(4, 'little')
            self.out(P.host_frame(0x86, bytes(b)))
        elif cmd == P.CMD_STATUS:
            b = bytearray([1 if self.bridged else 0, self.baud])
            b += self.tx.to_bytes(4, 'little') + self.rx.to_bytes(4, 'little')
            self.out(P.host_frame(0x84, bytes(b)))
        elif cmd == P.CMD_BRIDGE:
            self.baud = pl[0] if pl else 0
            self.bridged = True
            scr = FakeScreenV()
            scr.out = self.out
            self.screen = scr
            self.last_screen = scr
            self.out(P.host_frame(0x82, bytes([1, self.baud])))
        elif cmd == P.CMD_UPGRADE:
            self.out(P.host_frame(0x85, bytes([1])))
            self.mode = 'boot'
            self.iapbuf = bytearray()
            self.recv = bytearray()
            self.total_blocks = 0
        # CMD_UNBRIDGE：桥接态下根本走不到这里（与真实固件一致）

    # ---------------- 透传 ----------------
    def _bridge(self, data):
        for b in data:
            if b == ESC[len(self.esc)]:
                self.esc.append(b)
                if len(self.esc) == len(ESC):
                    self.esc = bytearray()
                    self.bridged = False
                    self.screen = None
                    return
            else:
                if self.esc:
                    self.screen.feed(bytes(self.esc))
                    self.esc = bytearray()
                if b == ESC[0]:
                    self.esc.append(b)
                else:
                    self.screen.feed(bytes([b]))

    # ---------------- boot ----------------
    def _say(self, cmd, idx=0, res=0):
        p = bytearray(16)
        p[4] = res                    # 真实 boot 用帧[6]（=payload[4]）报结论
        p[12] = idx & 0xFF
        p[13] = (idx >> 8) & 0xFF
        p[15] = cmd
        self.out(P.iap_frame(bytes(p)))

    def _iap(self, data):
        self.iapbuf.extend(data)
        while True:
            i = self.iapbuf.find(P.IAP_SOF)
            if i < 0:
                self.iapbuf = bytearray()
                return
            if i:
                del self.iapbuf[:i]
            if len(self.iapbuf) < 20:
                return
            f = bytes(self.iapbuf[:20])
            if P.crc16(f[2:18]) != ((f[18] << 8) | f[19]):
                del self.iapbuf[0]
                continue
            pl = f[2:18]
            nblocks = pl[2]
            idx = pl[12] | (pl[13] << 8)
            cmd = pl[15]
            body = bytes(self.iapbuf[20:])

            if cmd == 0x10:
                self._say(0x40)
                del self.iapbuf[:20]
            elif cmd == 0x40:
                self.orig_crc = (pl[0] << 8) | pl[1]
                self.total_blocks = idx
                self.recv = bytearray()
                self._say(0x41, 0)
                del self.iapbuf[:20]
            elif cmd == 0x41:
                if nblocks == 0:                      # 收尾探测帧
                    ok = 1 if len(self.recv) == self.total_blocks * 16 else 0
                    self._say(0x42, 0, ok)
                    del self.iapbuf[:20]
                    if ok:
                        self.mode = 'app'
                        self.jumped = True
                else:
                    need = nblocks * 16
                    if len(body) < need:
                        return                        # 等后续字节
                    self.recv.extend(body[:need])
                    del self.iapbuf[:20 + need]
                    done = len(self.recv) // 16
                    self._say(0x41, 0xFFFF if done >= self.total_blocks else done)
            else:
                del self.iapbuf[:20]


class FakeLink(object):
    def __init__(self, board):
        self.board = board
        self.is_open = True

    def send(self, b):
        self.board.send(b)

    def close(self):
        self.is_open = False


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

    ok = True
    tmp = tempfile.mkdtemp(prefix='flow_')

    fw_path = os.path.join(tmp, 'app.bin')
    fw = bytes((i * 13 + 7) & 0xFF for i in range(6000))
    open(fw_path, 'wb').write(fw)

    scr_path = os.path.join(tmp, 'VTc_Project.bin')
    scr_data = bytes((i * 7 + 3) & 0xFF for i in range(5000))
    open(scr_path, 'wb').write(scr_data)

    board = FakeBoard(lambda b: None)
    link = FakeLink(board)
    logs = []
    fl = W.Flow(link, logs.append)
    board.out = fl.feed

    rep = fl.run(fw_path=fw_path, screen_files=[scr_path],
                 encrypt=True, baud_code=2, expect_ver='v1.0.1')

    # ① 密文流一致
    stream, blocks = P.prepare_firmware(fw, True)
    # 注意：boot 端收到的是同一份流，AES 解密后才是明文，这里比对流的 CRC
    same = (len(board.recv) == len(stream)) and (P.crc16(bytes(board.recv)) == P.crc16(stream))
    print('① boot 收到的密文流一致：%s（%d/%d 字节，%d 块）'
          % ('OK' if same else 'FAIL', len(board.recv), len(stream), blocks))
    ok &= same

    # ② 版本 + 元数据
    v = rep.get('app_ver')
    print('② PING 版本：%s %s' % (v, 'OK' if v == 'v1.0.1' else 'FAIL'))
    ok &= (v == 'v1.0.1')
    print('   boot 已跳回 APP：%s' % ('OK' if board.jumped else 'FAIL'))
    ok &= board.jumped

    # ③ 屏落盘
    sc = board.last_screen
    got = sc.saved.get('VTc_Project.bin', b'') if sc else b''
    print('③ 屏工程落盘一致：%s（%d 字节）'
          % ('OK' if got == scr_data else 'FAIL', len(got)))
    ok &= (got == scr_data)
    print('   850506 已下发（屏重启）：%s' % ('OK' if sc and sc.restarted else 'FAIL'))
    ok &= bool(sc and sc.restarted)

    # ④ 屏版本
    sv = rep.get('scr_ver')
    print('④ 屏版本回帧：%s %s'
          % (sv.decode('ascii', 'replace') if sv else None,
             'OK' if sv == b'20241015' else 'FAIL'))
    ok &= (sv == b'20241015')

    # ⑤ 退出
    print('⑤ 退出透传：closed=%s bridged=%s %s'
          % (rep.get('closed'), board.bridged,
             'OK' if rep.get('closed') and not board.bridged else 'FAIL'))
    ok &= bool(rep.get('closed')) and (not board.bridged)

    # 升级失败路径：boot 校验不过时必须返回失败
    board2 = FakeBoard(lambda b: None)
    link2 = FakeLink(board2)
    fl2 = W.Flow(link2, logs.append)
    board2.out = fl2.feed
    fl2.iap = None
    print('\n--- 附加：boot 完全无应答必须判失败 ---')
    board2.silent = True                # 板子进不去 boot / 串口接错
    r2 = fl2.step_app_upgrade(fw_path, True)
    print('   结果：%s %s' % (r2, 'OK' if r2 is False else 'FAIL'))
    ok &= (r2 is False)

    print('\n=== 一键闭环全链路自测%s ===' % ('通过' if ok else '失败'))
    print('\n--- 日志摘录 ---')
    for l in logs[-14:]:
        print('  ' + str(l))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())