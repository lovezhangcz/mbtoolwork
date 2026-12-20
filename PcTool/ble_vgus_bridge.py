# -*- coding: utf-8 -*-
"""厂家 VGUS 工具经虚拟串口、BLE 和治具 APP 连接串口屏。

用法：先运行本脚本（默认 COM8），再让厂家“串口调试工具2”打开 COM9。
脚本记录双向原始字节，便于与 PcTool 的在线下载实现逐字节对比。
"""

import argparse
import datetime
import threading
import time
from pathlib import Path

import serial

import protocols as P
import workflow as W
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool


class VgusBridge:
    def __init__(self, args):
        self.args = args
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.base = log_dir / ("vgus_bridge_%s" % stamp)
        self.log_fp = self.base.with_suffix(".log").open("w", encoding="utf-8")
        self.pc_fp = self.base.with_suffix(".pc_to_screen.bin").open("wb")
        self.screen_fp = self.base.with_suffix(".screen_to_pc.bin").open("wb")
        self.write_lock = threading.Lock()
        self.ser = None
        self.link = None
        self.flow = None

    def log(self, message):
        line = str(message)
        if not line.startswith("["):
            line = "[%s] %s" % (
                datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], line)
        print(line, flush=True)
        self.log_fp.write(line + "\n")
        self.log_fp.flush()

    def on_screen_data(self, data):
        data = bytes(data)
        if self.flow is not None:
            self.flow.feed(data)
        if self.ser is not None and self.ser.is_open and data:
            with self.write_lock:
                self.ser.write(data)
                self.ser.flush()
            self.screen_fp.write(data)
            self.screen_fp.flush()

    def run(self):
        code = 1
        try:
            self.log("虚拟串口 %s，厂家工具请使用串口对的另一端" % self.args.com)
            self.ser = serial.Serial(self.args.com, self.args.baud, timeout=0.03)
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, self.args.address, self.on_screen_data,
                                   self.log, chunk=244)
            self.link.open()
            self.flow = W.Flow(self.link, self.log)
            if self.flow.step_verify_app() is None:
                raise RuntimeError("治具 APP 自检失败")
            pl = self.flow.host.req(P.CMD_BRIDGE, bytes([2]), timeout=1.5, retry=4)
            if pl is None:
                raise RuntimeError("治具未进入透传")
            self.log("BLE 透传已建立，等待厂家工具数据；按 Ctrl+C 结束")
            while True:
                data = self.ser.read(4096)
                if data:
                    self.pc_fp.write(data)
                    self.pc_fp.flush()
                    self.link.send(data)
            code = 0
        except KeyboardInterrupt:
            self.log("收到结束请求")
            code = 0
        except Exception as exc:
            self.log("桥接异常：%s: %s" % (type(exc).__name__, exc))
        finally:
            try:
                if self.flow is not None:
                    self.log("退出治具透传")
                    self.flow.step_close()
            except Exception as exc:
                self.log("退出透传异常：%s" % exc)
            if self.ser is not None:
                self.ser.close()
            if self.link is not None:
                self.link.close()
            self.pc_fp.close()
            self.screen_fp.close()
            self.log_fp.close()
        return code


def main():
    parser = argparse.ArgumentParser(description="VGUS 工具 BLE 透传桥")
    parser.add_argument("--address", default=DEFAULT_ADDRESS)
    parser.add_argument("--com", default="COM8")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()
    return VgusBridge(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
