# -*- coding: utf-8 -*-
"""显示控件真机安全冒烟：写入/回读/保持；不动作任何硬件输出。

只证明 BLE→APP→屏变量存储链路及周期覆盖已消除；控件是否真正显示正确，
仍需在 manual_io_tool.py 中由人工看屏勾选。
"""

import datetime
import time
from pathlib import Path

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_screen_interface_test import (
    read_variable, vgus_frames, write_register, write_variable,
)
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from display_control_panel import DETAIL_SPECS, MAIN_SPECS, SETTING_SPECS, spec_data
from workflow import HostClient


class Runner(object):
    def __init__(self):
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_display_controls_%s.log" % stamp)
        self.fp = self.log_path.open("w", encoding="utf-8")
        self.link = None
        self.host = None

    def log(self, message):
        line = str(message)
        if not line.startswith("["):
            line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], line)
        print(line, flush=True)
        self.fp.write(line + "\n")
        self.fp.flush()

    def request(self, cmd, data=b"", retry=3):
        payload = self.host.req(cmd, data, timeout=1.5, retry=retry)
        if payload is None:
            raise RuntimeError("HOST 0x%02X 无应答" % cmd)
        return payload

    def raw(self, frame):
        self.host.send(P.host_frame(P.CMD_VGUS_RAW, frame))
        time.sleep(0.12)

    def page(self, page):
        self.raw(write_register(0x03, page.to_bytes(2, "big")))

    def write(self, address, data):
        self.raw(write_variable(address, data))

    def read(self, address, words):
        payload = self.request(P.CMD_VGUS_READ, read_variable(address, words))
        for cmd, addr, data in vgus_frames(payload):
            if cmd == 0x83 and addr == address:
                return data
        raise RuntimeError("VP 0x%04X 无匹配回帧：%s" % (address, payload.hex(" ")))

    def check_spec(self, spec):
        self.page(spec["page"])
        expected = spec_data(spec, 0)
        self.write(spec["address"], expected)
        got = self.read(spec["address"], len(expected) // 2)
        if got != expected:
            raise RuntimeError("%s 写入/回读不符：%s != %s" %
                               (spec["name"], got.hex(" "), expected.hex(" ")))
        self.log("PASS %s：%s" % (spec["name"], spec["expected"][0]))

    def run(self):
        code = 1
        try:
            self.log("日志：%s" % self.log_path)
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, DEFAULT_ADDRESS, self._on_data, self.log, chunk=244)
            self.host = HostClient(self.link.send, self.log)
            self.link.open()
            ping = self.request(P.CMD_PING)
            version = "v%d.%d.%d" % (ping[0], ping[1], ping[2])
            self.log("主板版本：%s" % version)
            if version != "v1.0.15":
                raise RuntimeError("需要 v1.0.15，实际 %s" % version)
            if self.request(P.CMD_MANUAL_MODE, b"\x01") != b"\x01":
                raise RuntimeError("未进入人工模式")
            out = self.request(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]))
            if len(out) < 3 or out[2] != 1:
                raise RuntimeError("全停命令被拒绝")
            inputs = self.request(P.CMD_MANUAL_IN)
            if len(inputs) < 5 or inputs[4] != 0:
                raise RuntimeError("输出未全部关闭：%s" % inputs.hex(" "))

            # 覆盖文本、普通数值、有符号数、进度/图标、明细双控件和设置页。
            samples = (MAIN_SPECS[0], MAIN_SPECS[2], MAIN_SPECS[3],
                       MAIN_SPECS[4], MAIN_SPECS[9], DETAIL_SPECS[0][0],
                       DETAIL_SPECS[0][1], SETTING_SPECS[0], SETTING_SPECS[1])
            for spec in samples:
                self.check_spec(spec)

            # v1.0.14 会在 200ms 内覆盖 0x0140；连续 3 次间隔回读验证修复。
            bus = MAIN_SPECS[4]
            expected = spec_data(bus, 0)
            self.request(P.CMD_MANUAL_IN)  # 刷新 5 秒人工看门狗；GUI 会周期执行此命令。
            self.page(0)
            self.write(bus["address"], expected)
            for index in range(3):
                time.sleep(0.65)
                got = self.read(bus["address"], 1)
                if got != expected:
                    raise RuntimeError("母线测试值第 %d 次保持失败：%s" %
                                       (index + 1, got.hex(" ")))
            self.log("PASS 0x0140=40.00 连续约 2 秒未被 SensorTask 覆盖")

            # 仅恢复变量和主页；不把协议回读当成人工视觉通过。
            for spec in samples:
                data = b"\xFF\xFF" if spec["kind"] == "text" else b"\x00\x00"
                self.write(spec["address"], data)
            self.page(0)
            self.log("真机变量链路自测完成；90 个控件的视觉结果仍需人工逐项确认")
            code = 0
        except Exception as exc:
            self.log("自测失败：%s: %s" % (type(exc).__name__, exc))
        finally:
            try:
                if self.link is not None and self.link.is_open:
                    self.request(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]), retry=1)
                    self.request(P.CMD_MANUAL_MODE, b"\x00", retry=1)
            except Exception as exc:
                self.log("收尾全停异常：%s" % exc)
            if self.link is not None:
                self.link.close()
            self.fp.close()
        return code

    def _on_data(self, data):
        if self.host is not None:
            self.host.feed(data)


if __name__ == "__main__":
    raise SystemExit(Runner().run())
