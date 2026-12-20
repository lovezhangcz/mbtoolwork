# -*- coding: utf-8 -*-
"""通过 HOST 0x23 直接核验 ADS131M04 的 ID、DRDY 与连续两帧原始码。"""

import datetime
import struct
import sys
import time
from pathlib import Path

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from workflow import HostClient


CHANNELS = (
    ("母线", 21.0),
    ("12 V", 5.7),
    ("5 V", 2.5),
    ("3.3 V", 1.62),
)


def raw_to_mv(raw, divider):
    return raw * 1200.0 / 8388608.0 * divider


class AdcCommDebug:
    def __init__(self, address, count=3, interval=0.3):
        self.address = address
        self.count = count
        self.interval = interval
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_adc_comm_%s.log" % stamp)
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

    def request(self, cmd, data=b"", retry=3, timeout=3.0):
        payload = self.host.req(cmd, data, timeout=timeout, retry=retry)
        if payload is None:
            raise RuntimeError("HOST 0x%02X 无应答" % cmd)
        return payload

    def read_diag(self):
        payload = self.request(P.CMD_ADC_DIAG)
        if len(payload) != 40:
            raise RuntimeError("ADC 诊断应答长度错误：%d != 40，%s" % (
                len(payload), payload.hex(" ").upper()))
        frame_payload = self.request(P.CMD_ADC_FRAME)
        if len(frame_payload) != 18:
            raise RuntimeError("完整帧应答长度错误：%d != 18，%s" % (
                len(frame_payload), frame_payload.hex(" ").upper()))
        frame = [int.from_bytes(frame_payload[i:i + 3], "big")
                 for i in range(0, len(frame_payload), 3)]
        return {
            "init_ok": payload[0],
            "read1_ok": payload[1],
            "read2_ok": payload[2],
            "id": payload[3] | (payload[4] << 8),
            "drdy": payload[5],
            "raw1": struct.unpack("<4i", payload[6:22]),
            "raw2": struct.unpack("<4i", payload[22:38]),
            "response": payload[38] | (payload[39] << 8),
            "frame": frame,
        }

    def read_reg(self, address):
        payload = self.request(P.CMD_ADC_REG, bytes([address]))
        if len(payload) != 5 or payload[0] != address or not payload[1]:
            raise RuntimeError("寄存器 0x%02X 读取失败：%s" % (
                address, payload.hex(" ").upper()))
        value = payload[2] | (payload[3] << 8)
        return value, payload[4]

    def read_trace(self):
        payload = self.request(P.CMD_ADC_TRACE)
        if not payload or len(payload) != 1 + payload[0] * 2:
            raise RuntimeError("逐帧响应长度错误：%s" % payload.hex(" ").upper())
        return [payload[i] | (payload[i + 1] << 8) for i in range(1, len(payload), 2)]

    def log_diag(self, index, diag):
        strict_id = (diag["id"] & 0xFF00) == 0x2400
        frame = diag["frame"]
        frame_bytes = b"".join(value.to_bytes(3, "big") for value in frame)
        crc_expected = (frame[5] >> 8) & 0xFFFF
        crc_actual = P.crc16(frame_bytes[:15], 0xFFFF)
        crc_ok = crc_actual == crc_expected
        # STATUS 低 4 位是 DRDY3~DRDY0；0x0500 和 0x050F 都是有效响应。
        status_ok = (diag["response"] & 0xFFF0) == 0x0500
        self.log(
            "第 %d 次：init=%d，read1=%d，read2=%d，ID=0x%04X（严格 ID %s），DRDY=%d，响应=0x%04X（NULL/STATUS %s）" % (
                index, diag["init_ok"], diag["read1_ok"], diag["read2_ok"],
                diag["id"], "通过" if strict_id else "不通过", diag["drdy"], diag["response"],
                "通过" if status_ok else "不通过"))
        self.log("  完整 DOUT 帧：%s" % " ".join(
            "FRAME[%d]=0x%06X" % (i, value) for i, value in enumerate(frame)))
        self.log("  输出 CRC：接收=0x%04X，计算=0x%04X，%s" % (
            crc_expected, crc_actual, "通过" if crc_ok else "不通过"))
        for frame_name in ("raw1", "raw2"):
            raw = diag[frame_name]
            raw_hex = " ".join("0x%06X" % (value & 0xFFFFFF) for value in raw)
            self.log("  %s 原始码：%s；十进制=%s" % (frame_name, raw_hex, list(raw)))
            values = [raw_to_mv(value, divider) for value, (_, divider) in zip(raw, CHANNELS)]
            self.log("  %s 换算：母线 %.3f V，12 V %.3f V，5 V %.3f V，3.3 V %.3f V" % (
                frame_name, *values))
        return (strict_id and diag["read1_ok"] and diag["read2_ok"]
                and crc_ok and status_ok)

    def run(self):
        code = 1
        try:
            self.log("日志：%s" % self.log_path)
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, self.address, self.on_data, self.log, chunk=20)
            self.host = HostClient(self.link.send, self.log)
            self.link.open()

            ping = self.request(P.CMD_PING)
            version = "v%d.%d.%d" % tuple(ping[:3])
            self.log("治具 APP：%s，板型 0x%02X" % (version, ping[3]))
            if tuple(ping[:3]) < (1, 0, 14):
                raise RuntimeError("需要支持低速 SPI 与 CS 延时的 v1.0.14+，实际 %s" % version)
            if self.request(P.CMD_MANUAL_MODE, b"\x01") != b"\x01":
                raise RuntimeError("未进入人工核对模式")
            self.request(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]))
            self.log("已进入人工模式，继电器、开机键和按键灯保持关闭")

            passed = True
            for index in range(1, self.count + 1):
                diag = self.read_diag()
                passed = self.log_diag(index, diag) and passed
                trace = self.read_trace()
                self.log("  逐帧响应：%s" % " ".join("0x%04X" % value for value in trace))
                if index < self.count:
                    time.sleep(self.interval)

            self.log("寄存器 0x00~0x0F 只读转储：")
            for address in range(16):
                value, drdy = self.read_reg(address)
                self.log("  REG[0x%02X]=0x%04X，DRDY=%d" % (address, value, drdy))

            self.log("严格 ID 与连续 16 帧读取总体结果：%s" % ("通过" if passed else "未通过"))
            self.log("注意：本测试核验数字通信和原始转换；模拟输入准确性仍需已知电压对照。")
            code = 0 if passed else 2
        except Exception as exc:
            self.log("诊断失败：%s: %s" % (type(exc).__name__, exc))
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
    sys.exit(AdcCommDebug(addr).run())
