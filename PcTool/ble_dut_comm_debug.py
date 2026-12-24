# -*- coding: utf-8 -*-
"""治具与被测主板 UART 到位测试（主板原生 0x9B -> 0xBB）。

安全约束：仅人工模式发送读版本命令；不启动电机，不吸合 PC13 供电继电器，
不动作 PC15 开机键或 PD0 放电输出。被测主板需由用户另行安全上电。

用法：
    python ble_dut_comm_debug.py
    python ble_dut_comm_debug.py D7:BE:84:86:3C:86
"""

import datetime
import sys
import time
from pathlib import Path

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from workflow import HostClient


def decode_status(payload):
    if len(payload) != 28:
        raise RuntimeError("DUT 通讯状态长度错误：%d != 28，%s" % (
            len(payload), payload.hex(" ").upper()))

    def text(raw):
        return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")

    return {
        "version_ok": bool(payload[0]),
        "online": bool(payload[1]),
        "realtime_ok": bool(payload[2]),
        "model": text(payload[4:12]),
        "version": text(payload[12:16]),
        "rx_count": int.from_bytes(payload[16:20], "little"),
        "drop_count": int.from_bytes(payload[20:24], "little"),
        "err_count": int.from_bytes(payload[24:28], "little"),
    }


class DutCommDebug:
    def __init__(self, address=DEFAULT_ADDRESS, attempts=3, response_timeout=1.0):
        self.address = address
        self.attempts = attempts
        self.response_timeout = response_timeout
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_dut_comm_%s.log" % stamp)
        self.fp = self.log_path.open("w", encoding="utf-8")
        self.link = None
        self.host = None

    def log(self, message):
        line = str(message)
        if not line.startswith("["):
            line = "[%s] %s" % (
                datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], line)
        print(line, flush=True)
        self.fp.write(line + "\n")
        self.fp.flush()

    def on_data(self, data):
        if self.host is not None:
            self.host.feed(data)

    def request(self, cmd, data=b"", retry=3, timeout=1.5):
        payload = self.host.req(cmd, data, timeout=timeout, retry=retry)
        if payload is None:
            raise RuntimeError("HOST 0x%02X 无应答" % cmd)
        return payload

    def status(self):
        return decode_status(self.request(P.CMD_DUT_COMM_STATUS))

    def run(self):
        code = 1
        try:
            self.log("日志：%s" % self.log_path)
            self.log("判定依据：治具 USART2 发原生 0x9B，收到有效 0xBB 才算双向通讯到位")
            self.log("安全约束：不启动电机，不控制 PC13/PC15/PD0；请另行安全给被测主板上电")
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            self.link = SyncRefBle(ref, self.address, self.on_data, self.log, chunk=20)
            self.host = HostClient(self.link.send, self.log)
            self.link.open()

            ping = self.request(P.CMD_PING)
            version = tuple(ping[:3])
            self.log("治具 APP：v%d.%d.%d，板型 0x%02X" % (*version, ping[3]))
            if version < (1, 0, 19):
                raise RuntimeError("需要支持 DUT 原生版本测试的 v1.0.19+")
            if self.request(P.CMD_MANUAL_MODE, b"\x01") != b"\x01":
                raise RuntimeError("未进入人工核对模式")
            self.request(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]))
            io = self.request(P.CMD_MANUAL_IN)
            if len(io) < 5 or (io[4] & 0x43):
                raise RuntimeError("PC13/PC15/PD0 未处于安全关闭状态")

            initial = self.status()
            passed = False
            last = initial
            for attempt in range(1, self.attempts + 1):
                accepted = self.request(P.CMD_DUT_VER_REQ)
                if accepted != b"\x01":
                    raise RuntimeError("治具拒绝发送 DUT 版本请求")
                self.log("第 %d/%d 次：已发送 0x9B 读版本，等待 0xBB……" % (
                    attempt, self.attempts))
                deadline = time.monotonic() + self.response_timeout
                while time.monotonic() < deadline:
                    time.sleep(0.1)
                    last = self.status()
                    if last["version_ok"]:
                        passed = True
                        break
                self.log(
                    "  状态：0xBB=%d，合法帧=%d，周期包=%d，RX=%d(+%d)，DROP=%d(+%d)，ERR=%d(+%d)" % (
                        last["version_ok"], last["online"], last["realtime_ok"],
                        last["rx_count"], last["rx_count"] - initial["rx_count"],
                        last["drop_count"], last["drop_count"] - initial["drop_count"],
                        last["err_count"], last["err_count"] - initial["err_count"]))
                if passed:
                    break

            if passed:
                self.log("通讯到位：收到有效 0xBB，机型=%s，版本=%s" % (
                    last["model"] or "<空>", last["version"] or "<空>"))
                self.log("结论：治具 TX→主板 RX、主板 TX→治具 RX、115200 8N1 和帧格式均匹配")
                code = 0
            else:
                delta = last["rx_count"] - initial["rx_count"]
                if delta == 0:
                    self.log("通讯未到位：三次请求后 USART2 没有收到任何字节")
                    self.log("优先检查：被测板是否上电、治具 RX/主板 TX、共地/隔离器、接插件")
                else:
                    self.log("通讯未到位：USART2 有字节，但三次均未收到有效 0xBB")
                    self.log("优先检查：115200 8N1、TX/RX 是否交叉、主板 APP 是否运行、帧格式")
                if last["err_count"] != initial["err_count"]:
                    self.log("检测到 USART2 硬件接收错误增加，重点检查波特率、干扰和接线")
                if last["drop_count"] != initial["drop_count"]:
                    self.log("检测到 USART2 接收缓冲丢字节，重点检查数据洪峰和固件调度")
                code = 2
        except Exception as exc:
            self.log("测试异常：%s: %s" % (type(exc).__name__, exc))
        finally:
            try:
                if self.link is not None and self.link.is_open:
                    self.request(P.CMD_MANUAL_OUT,
                                 bytes([P.MANUAL_OUT_ALL_OFF, 0]), retry=1)
                    self.request(P.CMD_MANUAL_MODE, b"\x00", retry=1)
            except Exception as exc:
                self.log("收尾全停异常：%s" % exc)
            if self.link is not None:
                self.link.close()
            self.fp.close()
        return code


if __name__ == "__main__":
    addr = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ADDRESS
    raise SystemExit(DutCommDebug(addr).run())
