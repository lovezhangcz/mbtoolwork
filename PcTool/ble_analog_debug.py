# -*- coding: utf-8 -*-
"""通过现有屏变量连续回读 ADS131 四路电压，不修改任何硬件输出。"""

import datetime
import sys
import time
from pathlib import Path

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_screen_interface_test import read_variable, vgus_frames
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from workflow import HostClient


class AnalogDebug:
    def __init__(self, address, count=6, interval=1.0):
        self.address = address
        self.count = count
        self.interval = interval
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_analog_%s.log" % stamp)
        self.fp = self.log_path.open("w", encoding="utf-8")
        self.link = None
        self.host = None

    def log(self, message):
        line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], message)
        print(line, flush=True)
        self.fp.write(line + "\n")
        self.fp.flush()

    def on_data(self, data):
        if self.host is not None:
            self.host.feed(data)

    def request(self, cmd, data=b"", retry=3):
        payload = self.host.req(cmd, data, timeout=1.5, retry=retry)
        if payload is None:
            raise RuntimeError("HOST 0x%02X 无应答" % cmd)
        return payload

    def read_words(self, address, count):
        payload = self.request(P.CMD_VGUS_READ, read_variable(address, count))
        for cmd, got_address, data in vgus_frames(payload):
            if cmd == 0x83 and got_address == address and len(data) == count * 2:
                return data
        raise RuntimeError("VP 0x%04X 回帧不匹配：%s" % (address, payload.hex(" ").upper()))

    def read_voltages(self):
        data = self.read_words(0x0140, 4)
        return [int.from_bytes(data[i:i + 2], "big") for i in range(0, 8, 2)]

    def read_state(self):
        data = self.read_words(0x0100, 16)
        raw = data.split(b"\xFF\xFF", 1)[0].rstrip(b"\x00 ")
        return raw.decode("gbk", "replace") if raw else "（空）"

    def run(self):
        code = 1
        try:
            self.log("日志：%s" % self.log_path)
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, self.address, self.on_data, self.log, chunk=20)
            self.host = HostClient(self.link.send, self.log)
            self.link.open()

            ping = self.request(P.CMD_PING)
            self.log("治具 APP：v%d.%d.%d，板型 0x%02X" % tuple(ping[:4]))
            if self.request(P.CMD_MANUAL_MODE, b"\x01") != b"\x01":
                raise RuntimeError("未进入人工核对模式")
            self.request(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]))
            self.log("已保持继电器、开机键和按键灯全部关闭")
            self.log("当前流程状态：%s" % self.read_state())
            time.sleep(1.0)

            samples = []
            for index in range(self.count):
                words = self.read_voltages()
                samples.append(words)
                self.log("第 %d 次：母线 %.2f V，12 V 通道 %.3f V，5 V 通道 %.3f V，3.3 V 通道 %.3f V；屏变量字=%s" % (
                    index + 1, words[0] / 100.0, words[1] / 1000.0,
                    words[2] / 1000.0, words[3] / 1000.0, words))
                if index + 1 < self.count:
                    time.sleep(self.interval)

            changing = [len({sample[ch] for sample in samples}) > 1 for ch in range(4)]
            self.log("四个通道采样期间是否有数值变化：%s" % changing)
            self.log("说明：数值不变不等于 ADC 故障，也可能是被测电压稳定；需用已知电压变化做功能核对。")
            code = 0
        except Exception as exc:
            self.log("读取失败：%s: %s" % (type(exc).__name__, exc))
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


if __name__ == "__main__":
    addr = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ADDRESS
    sys.exit(AnalogDebug(addr).run())
