# -*- coding: utf-8 -*-
"""v1.0.24 人工分步流程只读监视器。

只发送 PING、MANUAL_IN 和 DUT_COMM_STATUS 查询；不进入人工模式，
不发送 MANUAL_OUT，也不主动发送 DUT 0x9B 请求。
"""
import argparse
import datetime
import json
import time
from pathlib import Path

import protocols as P
from ble_dut_comm_debug import decode_status
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from workflow import HostClient


class SingleStepMonitor:
    def __init__(self, address, duration):
        self.address = address
        self.duration = duration
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = Path(__file__).resolve().parent / "logs" / (
            "ble_single_step_%s.log" % stamp)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.fp = self.log_path.open("w", encoding="utf-8")
        self.link = None
        self.host = None
        self.transitions = []

    def log(self, message):
        line = "[%s] %s" % (
            datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], message)
        print(line, flush=True)
        self.fp.write(line + "\n")
        self.fp.flush()

    def on_data(self, data):
        if self.host is not None:
            self.host.feed(data)

    def request(self, cmd):
        payload = self.host.req(cmd, timeout=1.2, retry=2)
        if payload is None:
            raise RuntimeError("HOST 0x%02X 无应答" % cmd)
        return payload

    @staticmethod
    def snapshot(io, comm):
        if len(io) < 5:
            raise RuntimeError("MANUAL_IN 长度不足：%d" % len(io))
        return {
            "manual": bool(io[0]),
            "key1": bool(io[1] & 0x01),
            "key2": bool(io[1] & 0x02),
            "key3": bool(io[1] & 0x04),
            "test_key": bool(io[1] & 0x08),
            "power_key": bool(io[2]),
            "pd0": bool(io[3]),
            "relay": bool(io[4] & 0x01),
            "boot_key": bool(io[4] & 0x02),
            "discharge": bool(io[4] & 0x40),
            "key1_led": bool(io[4] & 0x04),
            "key2_led": bool(io[4] & 0x08),
            "key3_led": bool(io[4] & 0x10),
            "test_led": bool(io[4] & 0x20),
            "version_ok": comm["version_ok"],
            "online": comm["online"],
            "realtime_ok": comm["realtime_ok"],
            "model": comm["model"],
            "version": comm["version"],
            "rx_count": comm["rx_count"],
            "drop_count": comm["drop_count"],
            "err_count": comm["err_count"],
        }

    @staticmethod
    def changed_fields(old, new):
        keys = (
            "manual", "key1", "key2", "key3", "test_key", "power_key",
            "relay", "boot_key", "discharge", "key1_led", "key2_led",
            "key3_led", "test_led", "version_ok", "online", "realtime_ok",
            "model", "version",
        )
        return {key: {"from": old.get(key), "to": new[key]}
                for key in keys if old.get(key) != new[key]}

    def run(self):
        previous = None
        final = None
        try:
            self.log("日志：%s" % self.log_path)
            self.log("只读约束：不进入人工模式、不控制输出、不主动发送 0x9B")
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, self.address, self.on_data, self.log, chunk=20)
            self.host = HostClient(self.link.send, self.log)
            self.link.open()
            ping = self.request(P.CMD_PING)
            version = tuple(ping[:3])
            self.log("治具 APP：v%d.%d.%d，板型 0x%02X" % (*version, ping[3]))
            if version != (1, 0, 24):
                raise RuntimeError("人工分步监视要求 APP v1.0.24")

            deadline = time.monotonic() + self.duration
            self.log("开始 %.0f 秒监视：上电键送电；测试键1秒脉冲；第1路通讯；第2路切屏；第3路结束" % self.duration)
            while time.monotonic() < deadline:
                io = self.request(P.CMD_MANUAL_IN)
                comm = decode_status(self.request(P.CMD_DUT_COMM_STATUS))
                current = self.snapshot(io, comm)
                final = current
                if previous is None:
                    changes = {"initial": True}
                else:
                    changes = self.changed_fields(previous, current)
                if changes:
                    event = {
                        "at": datetime.datetime.now().isoformat(timespec="milliseconds"),
                        "changes": changes,
                        "state": current,
                    }
                    self.transitions.append(event)
                    self.log(
                        "状态：PC14=%d PC2=%d KEY1=%d KEY2=%d KEY3=%d | PC13=%d PC15=%d PD0=%d "
                        "测试灯=%d KEY1灯=%d KEY2灯=%d | 0xBB=%d 机型=%s 版本=%s | "
                        "RX=%d DROP=%d ERR=%d" % (
                            current["power_key"], current["test_key"], current["key1"],
                            current["key2"], current["key3"], current["relay"],
                            current["boot_key"], current["discharge"], current["test_led"],
                            current["key1_led"], current["key2_led"], current["version_ok"],
                            current["model"] or "<空>", current["version"] or "<空>",
                            current["rx_count"], current["drop_count"], current["err_count"]))
                previous = current
                time.sleep(0.15)

            if final is None:
                raise RuntimeError("没有采集到状态")
            self.log("监视结束：PC13=%d PC15=%d PD0=%d，0xBB=%d，机型=%s，版本=%s" % (
                final["relay"], final["boot_key"], final["discharge"],
                final["version_ok"], final["model"] or "<空>", final["version"] or "<空>"))
            result = {
                "app": "1.0.24",
                "read_only": True,
                "duration_s": self.duration,
                "initial": self.transitions[0]["state"] if self.transitions else None,
                "final": final,
                "transitions": self.transitions,
            }
            self.log_path.with_suffix(".json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            self.log("JSON：%s" % self.log_path.with_suffix(".json"))
            return 0 if final["version_ok"] else 2
        except Exception as exc:
            self.log("监视异常：%s: %s" % (type(exc).__name__, exc))
            return 1
        finally:
            if self.link is not None:
                self.link.close()
            self.fp.close()


def main():
    parser = argparse.ArgumentParser(description="v1.0.24 人工分步流程只读监视")
    parser.add_argument("--address", default=DEFAULT_ADDRESS)
    parser.add_argument("--duration", type=float, default=90.0)
    args = parser.parse_args()
    if args.duration <= 0:
        parser.error("--duration 必须大于 0")
    return SingleStepMonitor(args.address.strip().upper(), args.duration).run()


if __name__ == "__main__":
    raise SystemExit(main())
