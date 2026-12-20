# -*- coding: utf-8 -*-
"""
workflow.py —— 一键闭环流程编排
================================================================
把三段链路串成一次可自动跑的序列（失败即停，全部写日志）：

  ① 主板固件升级   HOST 0x05 → 等 2s → IAP(AA55) 下发 → 0x42 成功
  ② 主板自检       PING(0x81) 版本 / INFO(0x86) 元数据 7 字
  ③ 屏工程下载     HOST 0x02 进透传 → 850501 握手 → 逐文件 850502+数据包 → 850506
  ④ 屏自检         透传中直发 VGUS 读版本(0xA5 5A 03 81 00 01) → 解析 0x81 回帧
  ⑤ 收尾           HOST 0x03 退出透传 → MCU 恢复 115200 并重刷主页 → PING 复核

用法（GUI 里点“一键闭环”，或命令行 python workflow.py COM8 fw.bin screen.bin）
"""

import queue
import time

import protocols as P
import screen as S


class HostClient(object):
    """HOST 帧的请求/应答（带重试）。"""

    def __init__(self, send, log):
        self.send = send
        self.log = log
        self.p = P.HostParser()
        self.q = queue.Queue()

    def feed(self, data):
        for cmd, payload in self.p.feed(data):
            self.q.put((cmd, payload))

    def drain(self):
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                return

    def req(self, cmd, data=b'', want=None, timeout=2.0, retry=3):
        wants = want if want is not None else P.RSP.get(cmd)
        wants = wants if isinstance(wants, (list, tuple, set)) else (wants,)
        for i in range(retry):
            self.drain()
            self.send(P.host_frame(cmd, data))
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    rc, pl = self.q.get(timeout=max(0.01, deadline - time.time()))
                except queue.Empty:
                    break
                if rc in wants:
                    return pl
            self.log('  (0x%02X 无应答，重试 %d)' % (cmd, i + 1))
        return None


class Flow(object):
    def __init__(self, link, log, progress=None):
        self.link = link
        self.log = log
        self.progress = progress or (lambda p: None)
        self.host = HostClient(link.send, log)
        self.iap = None
        self.scr = None
        self.raw = bytearray()
        self.screen_tx = bytearray()       # 本次透传实际交给 MCU 的屏数据（不含退出序列）
        self.last_status = None

    def send_screen(self, data):
        """透传发送统一入口，供退出后的 MCU/PC 内容校验比对。"""
        self.screen_tx.extend(data)
        self.link.send(data)

    # ---------------- 数据入口（GUI 把收到的字节都丢这里）----------------
    def feed(self, data):
        if self.iap is not None:
            self.iap.feed(data)
            return
        if self.scr is not None:
            self.scr.feed(data)
            self.raw.extend(data)          # 留一份给屏版本解析
            return
        self.host.feed(data)

    # ---------------- ① 主板升级 ----------------
    def step_app_upgrade(self, fw_path, encrypt=True, pkt=27):
        self.log('== ① 主板固件升级 ==')
        data, _ = P.load_firmware(fw_path)
        if len(data) > P.JIG_APP_MAX:
            self.log('!! 固件 %d 字节超过 APP 区上限 %d' % (len(data), P.JIG_APP_MAX))
            return False
        stream, blocks = P.prepare_firmware(data, encrypt)
        self.log('固件 %d B，对齐后 %d B，%d 块' % (len(data), len(stream), blocks))

        self.host.req(P.CMD_UPGRADE, timeout=1.0, retry=2)   # 应答可能丢，不强制
        self.log('已请求进入 boot，等待复位…')
        time.sleep(2.0)

        self.iap = P.IapSession(self.link.send, self.log, blocks=pkt,
                                timeout=1.5, retry=5, on_progress=self.progress)
        try:
            ok = self.iap.run(stream, blocks)
        finally:
            self.iap = None
        if not ok:
            return False
        self.log('升级成功，等板子跳新固件…')
        time.sleep(2.5)
        return True

    # ---------------- ② 主板自检 ----------------
    def step_verify_app(self, expect=None):
        self.log('== ② 主板自检 ==')
        pl = self.host.req(P.CMD_PING, timeout=1.5, retry=5)
        if pl is None:
            self.log('!! PING 无应答：板子没起来或串口不对')
            return None
        ver = 'v%d.%d.%d' % (pl[0], pl[1], pl[2])
        tag = ('治具板' if pl[3] == 0x4A else '未知(0x%02X)' % pl[3])
        self.log('PING -> %s  %s' % (ver, tag))
        if expect and expect != ver:
            self.log('!! 版本与期望 %s 不符（升级没生效？）' % expect)
            return None

        meta = self.host.req(P.CMD_INFO, timeout=1.5, retry=3)
        if meta is None:
            self.log('!! INFO 无应答')
            return ver
        addr = int.from_bytes(meta[0:4], 'little')
        w = [int.from_bytes(meta[4 + i * 4:8 + i * 4], 'little') for i in range(7)]
        self.log('APP 起址 0x%08X  末尾指针 0x%08X  Mark 0x%08X '
                 'SIGN 0x%08X  END 0x%08X' % (addr, w[0], w[1], w[5], w[6]))
        good = (addr == 0x08002800 and w[1] == 0xFFFFFFFF
                and w[5] == 0x14500301 and w[6] == 0x145089BD)
        self.log('元数据校验：%s' % ('通过' if good else '异常'))
        return ver if (good or not expect) else None

    # ---------------- ③ 屏下载 ----------------
    def step_screen_download(self, files, baud_code=2, crc_on=False, mode=1,
                             end_command=True):
        self.log('== ③ 屏工程下载 ==')
        pl = self.host.req(P.CMD_BRIDGE, bytes([baud_code]), timeout=1.5, retry=5)
        if pl is None:
            self.log('!! 未收到 0x82，透传未建立')
            return False
        self.log('MCU 已进透传，屏侧波特率码 %d' % baud_code)
        self.screen_tx = bytearray()
        self.last_status = None
        self.log('保持透传静默 3.3s，让屏退出可能残留的下载状态…')
        time.sleep(3.3)

        sess = S.ScreenSession(self.send_screen, self.log, crc_on=crc_on)
        self.scr = sess
        self.raw = bytearray()
        try:
            if not sess.handshake(baud_code):
                return False
            for p in files:
                if not sess.download(p, progress=self.progress, mode=mode):
                    return False
            if end_command:
                sess.finish()
                self.log('屏正在重启，等 3s…')
            else:
                self.log('当前屏固件不支持 850506；等待 3s 无数据超时自动重启…')
            time.sleep(3.0)
        finally:
            pass
        return True

    # ---------------- ④ 屏自检（透传中读版本）----------------
    def step_verify_screen(self):
        self.log('== ④ 屏自检 ==')
        ver = None
        for k in range(3):
            self.raw = bytearray()
            # 屏内核版本：0x81 读 0x0000
            self.send_screen(b'\xA5\x5A\x03\x81\x00\x01')
            time.sleep(0.8)
            ver = self._pick_ver(bytes(self.raw))
            if ver:
                break
            self.log('  第 %d 次读版本无回帧，重试' % (k + 1))
            time.sleep(0.5)
        if ver:
            txt = ''.join(chr(c) if 32 <= c < 127 else '.' for c in ver)
            self.log('屏版本回帧：%s' % ver.hex(' ').upper())
            self.log('屏版本 ASCII：%s' % txt)
        else:
            self.log('!! 没解析到屏版本回帧（屏固件太老或帧头/CRC 与屏参不一致）')
        self.scr = None
        return ver

    @staticmethod
    def _pick_ver(buf):
        """从透传回包里找 VGUS 0x81 应答：A5 5A LEN 81 地址(2) 版本数据..."""
        i = buf.find(b'\xA5\x5A')
        while i >= 0 and i + 4 <= len(buf):
            ln = buf[i + 2]
            if ln < 3:
                i = buf.find(b'\xA5\x5A', i + 1)
                continue
            if i + 3 + ln > len(buf):
                return None
            if buf[i + 3] == 0x81:
                return buf[i + 6:i + 3 + ln]
            i = buf.find(b'\xA5\x5A', i + 1)
        return None

    # ---------------- ⑤ 收尾 ----------------
    def step_close(self):
        self.log('== ⑤ 退出透传 ==')
        self.scr = None
        # MCU 在透传态只认 6 字节退出序列，不解析 HOST 帧，所以必须发裸序列。
        # 新固件要求序列前有 50ms 空闲，避免屏工程二进制中的相同字节误退出。
        time.sleep(0.08)
        self.link.send(b'\xAA\x55\xAA\x55\x45\x58')
        time.sleep(0.5)
        pl = self.host.req(P.CMD_STATUS, timeout=1.5, retry=5)
        if pl is None:
            self.log('!! 退出后 STATUS 无应答')
            return False
        self.last_status = pl
        self.log('透传状态=%d 波特率码=%d 发%dB 收%dB'
                 % (pl[0], pl[1], int.from_bytes(pl[2:6], 'little'),
                    int.from_bytes(pl[6:10], 'little')))
        if len(pl) >= 26:
            self.log('屏口硬件收%dB 缓冲丢弃%dB 接收错误%d次；UART4缓冲丢弃%dB'
                     % tuple(int.from_bytes(pl[o:o + 4], 'little')
                             for o in (10, 14, 18, 22)))
        if len(pl) >= 32:
            data = bytes(self.screen_tx)
            mcu = tuple(int.from_bytes(pl[o:o + 2], 'little') for o in (26, 28, 30))
            pc = (S.sum16(data), S.crc16(data), P.crc16(data))
            self.log('透传内容校验 MCU：SUM=%04X A001=%04X 1021=%04X' % mcu)
            self.log('透传内容校验 PC ：SUM=%04X A001=%04X 1021=%04X' % pc)
            if int.from_bytes(pl[2:6], 'little') != len(data) or mcu != pc:
                self.log('!! MCU 实际转发内容与 PC 发送流不一致')
                return False
            self.log('透传内容逐字节一致：通过')
        if pl[0] != 0:
            self.log('!! 仍在透传态（序列未生效？）')
            return False
        self.log('已回到命令态，MCU 屏口恢复 115200')
        return True

    # ---------------- 总流程 ----------------
    def run(self, fw_path=None, screen_files=None, encrypt=True,
            baud_code=2, crc_on=False, expect_ver=None):
        t0 = time.time()
        rep = {}
        try:
            if fw_path:
                if not self.step_app_upgrade(fw_path, encrypt):
                    self.log('!! 主板升级失败，流程中止')
                    return rep
            rep['app_ver'] = self.step_verify_app(expect_ver)
            if rep['app_ver'] is None:
                self.log('!! 主板自检未通过，流程中止')
                return rep
            if screen_files:
                if not self.step_screen_download(screen_files, baud_code, crc_on):
                    self.log('!! 屏下载失败')
                    self.step_close()
                    return rep
                rep['scr_ver'] = self.step_verify_screen()
            rep['closed'] = self.step_close()
            rep['secs'] = round(time.time() - t0, 1)
            self.log('== 闭环结束：%s（%.1fs）=='
                     % ('全部通过' if rep.get('closed') else '收尾异常', rep['secs']))
        except Exception as e:
            self.log('!! 流程异常：%s' % e)
        return rep