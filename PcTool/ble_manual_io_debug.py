# -*- coding: utf-8 -*-
"""人工核对模式的真机安全自测；不会吸合继电器或按被测板开机键。"""

import datetime
import time
from pathlib import Path

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from workflow import HostClient


class Runner(object):
    def __init__(self):
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_manual_io_%s.log" % stamp)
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

    def inputs(self):
        payload = self.request(P.CMD_MANUAL_IN)
        if len(payload) < 5:
            raise RuntimeError("人工输入应答长度不足：%s" % payload.hex())
        self.log("输入回读：manual=%d KEY=%s ACT_ON=%d DISCHG=%d OUT=%s" % (
            payload[0], format(payload[1], "03b"), payload[2], payload[3],
            format(payload[4], "05b")))
        return payload

    def output(self, oid, on):
        payload = self.request(P.CMD_MANUAL_OUT, bytes([oid, on]))
        if len(payload) < 3 or payload[2] != 1:
            raise RuntimeError("输出命令被拒绝：%s" % payload.hex(" "))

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
            if version != "v1.0.6":
                raise RuntimeError("需要 v1.0.6，实际 %s" % version)

            mode = self.request(P.CMD_MANUAL_MODE, b"\x01")
            if mode != b"\x01":
                raise RuntimeError("未进入人工核对模式")
            self.output(P.MANUAL_OUT_ALL_OFF, 0)
            initial = self.inputs()
            if initial[0] != 1 or initial[4] != 0:
                raise RuntimeError("人工模式初始状态不是全部关闭")

            # 只动作 KEY1 灯，不动作继电器和被测板开机键。
            self.output(P.MANUAL_OUT_LED1, 1)
            if not self.inputs()[4] & 0x04:
                raise RuntimeError("KEY1 灯开启后 GPIO 回读仍为零")
            self.output(P.MANUAL_OUT_LED1, 0)
            if self.inputs()[4] & 0x04:
                raise RuntimeError("KEY1 灯关闭后 GPIO 回读仍为一")
            self.log("KEY1 灯开启/关闭及 GPIO 回读：通过")

            self.log("停止人工命令 5.6 秒，验证断链兜底（期间输出保持全关）…")
            time.sleep(5.6)
            expired = self.inputs()
            if expired[0] != 0 or expired[4] != 0:
                raise RuntimeError("5 秒超时后未安全退出/输出未全关")
            self.log("5 秒无命令自动全停并退出人工模式：通过")
            self.log("未自动动作主电源继电器和被测板开机键；请在 GUI 中人工核对")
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
