# -*- coding: utf-8 -*-
"""通过治具 APP 的 HOST 0x10/0x11 测试串口屏基本接口。

只读版本、读写显示变量并切页；不进入透传，不执行 8505 下载，
不操作继电器、开机键或其他硬件输出。所有被修改的变量均恢复原值。
"""

import datetime
import sys
import time
from pathlib import Path

import protocols as P
import workflow as W
from ble_screen_debug import SyncRefBle
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool


def vgus_frames(buf):
    """返回 (命令, 地址, 数据)；0x83 数据不含字数字节。"""
    out = []
    pos = 0
    while True:
        i = buf.find(b"\xA5\x5A", pos)
        if i < 0 or i + 4 > len(buf):
            return out
        ln = buf[i + 2]
        end = i + 3 + ln
        if ln < 2 or end > len(buf):
            pos = i + 2
            if end > len(buf):
                return out
            continue
        cmd = buf[i + 3]
        if cmd == 0x81 and ln >= 3:
            # 寄存器地址 1 字节，应答含地址、字节数、数据。
            out.append((cmd, buf[i + 4], buf[i + 6:end]))
        elif cmd == 0x82 and ln >= 3:
            out.append((cmd, (buf[i + 4] << 8) | buf[i + 5], buf[i + 6:end]))
        elif cmd in (0x80, 0x83) and ln >= 4:
            out.append((cmd, (buf[i + 4] << 8) | buf[i + 5], buf[i + 7:end]))
        pos = end


def read_register(address, words=1):
    return b"\xA5\x5A\x03\x81" + bytes([address, words])


def read_variable(address, words):
    return b"\xA5\x5A\x04\x83" + address.to_bytes(2, "big") + bytes([words])


def write_variable(address, data):
    if len(data) % 2:
        raise ValueError("VGUS 写变量数据必须整字")
    return (b"\xA5\x5A" + bytes([3 + len(data), 0x82]) +
            address.to_bytes(2, "big") + data)


def write_register(address, data):
    return (b"\xA5\x5A" + bytes([2 + len(data), 0x80]) +
            bytes([address]) + data)


class InterfaceTest:
    def __init__(self, address):
        self.address = address
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_screen_interface_%s.log" % stamp)
        self.log_fp = self.log_path.open("w", encoding="utf-8")
        self.ref = load_ref_tool(DEFAULT_REF_TOOL)
        self.flow = None
        self.link = None
        self.results = []

    def log(self, message):
        line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], message)
        print(line, flush=True)
        self.log_fp.write(line + "\n")
        self.log_fp.flush()

    def on_data(self, data):
        if self.flow is not None:
            self.flow.feed(data)

    def record(self, name, ok, detail=""):
        self.results.append((name, bool(ok)))
        self.log("%s %s%s" % ("PASS" if ok else "FAIL", name,
                              ("：" + detail) if detail else ""))

    def raw(self, frame):
        self.link.send(P.host_frame(P.CMD_VGUS_RAW, frame))
        time.sleep(0.15)

    def read(self, frame, cmd, address):
        payload = self.flow.host.req(P.CMD_VGUS_READ, frame, timeout=1.0, retry=3)
        if payload is None:
            return None
        self.log("屏回帧原始数据：%s" % (payload.hex(" ").upper() or "空"))
        for rc, addr, data in vgus_frames(payload):
            if rc == cmd and addr == address:
                return data
        self.log("未匹配的屏回帧：%s" % payload.hex(" ").upper())
        return None

    def test_text_variable(self):
        address = 0x0160
        original = self.read(read_variable(address, 8), 0x83, address)
        if original is None or len(original) != 16:
            self.record("文本变量读取", False, "VP 0x0160 无有效 16B 回帧")
            return
        self.record("文本变量读取", True, "原值 " + original.hex(" ").upper())
        test = b"IF-OK".ljust(14, b" ") + b"\xFF\xFF"
        try:
            self.raw(write_variable(address, test))
            got = self.read(read_variable(address, 8), 0x83, address)
            self.record("文本变量写入/回读", got == test,
                        "回读 " + (got.hex(" ").upper() if got is not None else "无"))
        finally:
            self.raw(write_variable(address, original))
            restored = self.read(read_variable(address, 8), 0x83, address)
            self.record("文本变量恢复原值", restored == original)

    def test_numeric_variable(self):
        address = 0x0170
        original = self.read(read_variable(address, 1), 0x83, address)
        if original is None or len(original) != 2:
            self.record("数值变量读取", False, "VP 0x0170 无有效回帧")
            return
        value = int.from_bytes(original, "big")
        self.record("数值变量读取", True, "背光回显原值 %d" % value)
        test_value = (value + 1) % 101
        test = test_value.to_bytes(2, "big")
        try:
            self.raw(write_variable(address, test))
            got = self.read(read_variable(address, 1), 0x83, address)
            self.record("数值变量写入/回读", got == test,
                        "写入 %d，回读 %s" % (test_value,
                            str(int.from_bytes(got, "big")) if got and len(got) == 2 else "无"))
        finally:
            self.raw(write_variable(address, original))
            restored = self.read(read_variable(address, 1), 0x83, address)
            self.record("数值变量恢复原值", restored == original)

    def test_pages(self):
        original = self.read(read_register(0x03, 2), 0x81, 0x03)
        original_page = int.from_bytes(original, "big") if original and len(original) == 2 else 0
        self.record("当前页读取", original is not None,
                    "页 %d" % original_page if original is not None else "无回帧")
        try:
            for page in (1, 2, 0):
                self.raw(write_register(0x03, page.to_bytes(2, "big")))
                time.sleep(1.0)
                got = self.read(read_register(0x03, 2), 0x81, 0x03)
                value = int.from_bytes(got, "big") if got and len(got) == 2 else None
                self.record("切换到第 %d 页" % page, value == page,
                            "当前页回读 %s" % (str(value) if value is not None else "无"))
                if value is None:
                    ver = self.read(read_register(0x00), 0x81, 0x00)
                    self.log("切页失败后补充读版本：%s" %
                             (ver.hex(" ").upper() if ver is not None else "无"))
        finally:
            restore = original_page if original_page in (0, 1, 2) else 0
            self.raw(write_register(0x03, restore.to_bytes(2, "big")))

    def run(self):
        code = 1
        try:
            self.link = SyncRefBle(self.ref, self.address, self.on_data, self.log, chunk=20)
            self.flow = W.Flow(self.link, self.log)
            self.link.open()
            version = self.flow.step_verify_app()
            self.record("治具 APP BLE/HOST 通信", version is not None,
                        version or "无 PING 应答")
            if version is None:
                return code

            ver = self.read(read_register(0x00), 0x81, 0x00)
            self.record("屏版本读取", ver is not None,
                        ver.hex(" ").upper() if ver is not None else "无回帧")
            date = self.read(read_register(0xF0, 3), 0x81, 0xF0)
            self.record("屏固件日期读取", date is not None and len(date) == 3,
                        date.hex(" ").upper() if date is not None else "无回帧")

            self.test_text_variable()
            self.test_numeric_variable()
            self.test_pages()
            passed = sum(1 for _, ok in self.results if ok)
            self.log("结果汇总：%d/%d 项通过" % (passed, len(self.results)))
            code = 0 if passed == len(self.results) else 2
        except Exception as exc:
            self.log("流程异常：%s: %s" % (type(exc).__name__, exc))
        finally:
            if self.link is not None:
                self.link.close()
            self.log("日志文件：%s" % self.log_path)
            self.log_fp.close()
        return code


if __name__ == "__main__":
    address = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ADDRESS
    sys.exit(InterfaceTest(address).run())
