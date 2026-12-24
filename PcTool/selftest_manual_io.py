# -*- coding: utf-8 -*-
"""manual_io_tool.py 的无硬件 GUI/命令/回显自测。

python selftest_manual_io.py
python selftest_manual_io.py --screenshot logs/manual_io_smoke.png
"""

import argparse
import time
import tkinter as tk
from pathlib import Path

import protocols as P
from ble_screen_interface_test import read_register, read_variable, write_register, write_variable
from manual_io_tool import ManualIoApp


class FakeLink(object):
    def __init__(self):
        self.frames = []

    def send(self, data):
        self.frames.append(bytes(data))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()

    if args.screenshot:
        # 在创建 Tk 窗口前固定 DPI 感知，避免 ImageGrab 中途改变窗口缩放。
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()

    root = tk.Tk()
    root.geometry("900x860+80+20")
    app = ManualIoApp(root)
    fake = FakeLink()
    app.link = fake
    app.connected = True
    app._set_io_enabled(True)

    # 模拟主板接受人工模式。
    app._on_host(P.RSP[P.CMD_MANUAL_MODE], b"\x01")
    assert app.manual_ready

    # 测试键/KEY1/KEY3 按下，回读 PC13、PC15 和四路灯有效，PD0 关闭。
    app._on_host(P.RSP[P.CMD_MANUAL_IN], bytes([1, 0b1101, 1, 0, 0b00111111]))
    assert app.input_labels[0]["text"] == "按下"
    assert app.input_labels[1]["text"] == "松开"
    assert app.input_labels[2]["text"] == "按下"
    assert app.input_labels[3]["text"] == "按下"
    assert app.output_labels[P.MANUAL_OUT_RELAY]["text"] == "吸合"
    assert app.output_labels[P.MANUAL_OUT_POWER_KEY]["text"] == "按下"
    assert app.output_labels[P.MANUAL_OUT_DISCHARGE]["text"] == "关闭"
    assert app.output_labels[P.MANUAL_OUT_LED1]["text"] == "亮"
    assert app.output_labels[P.MANUAL_OUT_LED2]["text"] == "亮"
    assert app.output_labels[P.MANUAL_OUT_LED3]["text"] == "亮"
    assert app.output_labels[P.MANUAL_OUT_TEST_LED]["text"] == "亮"
    assert app.dut_label["text"] == "按下"
    assert app.dischg_label["text"] == "关闭"

    # 操作灯输出与全停，检查实际 HOST 帧。
    app._set_output(P.MANUAL_OUT_LED2, 1)
    assert P.host_frame(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_LED2, 1])) in fake.frames
    app._all_off()
    assert P.host_frame(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0])) in fake.frames

    # 串口屏命令、版本/日期/页号/文本/背光/触摸键值回显。
    app._read_screen_info()
    assert P.host_frame(P.CMD_VGUS_READ, read_register(0x00, 1)) in fake.frames
    assert P.host_frame(P.CMD_VGUS_READ, read_register(0xF0, 3)) in fake.frames
    app._on_screen_read(b"\xA5\x5A\x04\x81\x00\x01\x43")
    app._on_screen_read(b"\xA5\x5A\x06\x81\xF0\x03\x24\x07\x05")
    assert app.screen_version_text.get() == "屏版本：V4.3"
    assert app.screen_date_text.get() == "固件日期：2024-07-05"
    app._set_screen_page(1)
    assert P.host_frame(P.CMD_VGUS_RAW, write_register(0x03, b"\x00\x01")) in fake.frames
    app._on_screen_read(b"\xA5\x5A\x05\x81\x03\x02\x00\x01")
    assert "1（测试明细）" in app.screen_page_text.get()
    app._write_screen_test_text()
    text = b"IF-OK".ljust(14, b" ") + b"\xFF\xFF"
    assert P.host_frame(P.CMD_VGUS_RAW, write_variable(0x0160, text)) in fake.frames
    app._on_screen_read(b"\xA5\x5A\x14\x83\x01\x60\x08" + text)
    assert app.screen_text_value.get() == "机型文本：IF-OK"
    app._set_backlight(0x38)
    assert P.host_frame(P.CMD_VGUS_RAW, write_register(0x01, b"\x38")) in fake.frames
    app._on_screen_read(b"\xA5\x5A\x04\x81\x01\x01\x38")
    assert app.screen_bl_text.get() == "背光：56 / 64"
    app._screen_buzzer()
    assert P.host_frame(P.CMD_VGUS_RAW, write_register(0x02, b"\x14")) in fake.frames
    app._read_touch_key()
    assert P.host_frame(P.CMD_VGUS_READ, read_variable(0x0200, 1)) in fake.frames
    assert P.host_frame(P.CMD_VGUS_READ, read_register(0x05, 6)) in fake.frames
    assert P.host_frame(P.CMD_VGUS_READ, read_register(0x0B, 1)) in fake.frames
    assert P.host_frame(P.CMD_VGUS_READ, read_register(0xF3, 4)) in fake.frames
    app._enable_touch()
    assert P.host_frame(P.CMD_VGUS_RAW, write_register(0x0B, b"\xFF")) in fake.frames
    app._on_screen_read(b"\xA5\x5A\x06\x83\x02\x00\x01\x00\x04")
    assert "0x0004（明细）" in app.screen_key_text.get()
    app._on_screen_read(b"\xA5\x5A\x09\x81\x05\x06\x5A\x01\x01\x02\x03\x04")
    assert app.screen_coord_text.get() == "触摸坐标：标志=0x5A 状态=0x01 X=258 Y=772"
    app._on_screen_read(b"\xA5\x5A\x04\x81\x0B\x01\xFF")
    assert app.screen_touch_enable_text.get() == "触摸使能：0xFF（已启用）"
    app._on_screen_read(b"\xA5\x5A\x07\x81\xF3\x04\x00\x00\x00\x03")
    assert "Config 异常" in app.screen_selftest_text.get()
    app._on_screen_read(b"\xA5\x5A\x07\x81\xF3\x04\x00\x00\x00\x00")
    assert app.screen_selftest_text.get() == "系统自检：00 00 00 00（未发现错误）"

    # 模拟量读取命令、流程状态及四路电压换算。
    app.analog_auto.set(False)
    app._read_analog()
    assert P.host_frame(P.CMD_VGUS_READ, read_variable(0x0100, 16)) in fake.frames
    assert P.host_frame(P.CMD_VGUS_READ, read_variable(0x0140, 4)) in fake.frames
    state = "请放置主板，按【启动】".encode("gbk").ljust(32, b"\x00")
    app._on_screen_read(b"\xA5\x5A" + bytes([4 + len(state), 0x83, 0x01, 0x00, 16]) + state)
    assert app.analog_state_text.get() == "流程状态：请放置主板，按【启动】"
    analog = b"\x10\x68\x2E\xE0\x13\x88\x0C\xE4"  # 42.00V/12V/5V/3.3V
    app._on_screen_read(b"\xA5\x5A\x0C\x83\x01\x40\x04" + analog)
    assert app.analog_value_labels[0]["text"] == "42.00 V"
    assert app.analog_value_labels[1]["text"] == "12.000 V"
    assert app.analog_value_labels[2]["text"] == "5.000 V"
    assert app.analog_value_labels[3]["text"] == "3.300 V"
    assert app.analog_word_labels[0]["text"] == "字：4200"

    # 人工勾选统计：7 路输出、4 路按键及屏/模拟量项目共 111 项。
    app.check_vars["out1"].set(True)
    app.check_vars["key1"].set(True)
    app._update_confirm()
    assert app.confirm_text.get() == "人工确认：2 / 111"

    # 模拟最终全停回读，保持截图处于安全状态。
    app._on_host(P.RSP[P.CMD_MANUAL_IN], bytes([1, 0, 0, 0, 0]))
    app.version_text.set("固件：v1.0.24（仿真）")
    app._log("GUI 自测：输出命令、按键回显、GPIO 状态和全停均通过")
    root.update_idletasks()
    root.update()

    if args.screenshot:
        import ctypes
        from PIL import ImageGrab
        args.screenshot.parent.mkdir(parents=True, exist_ok=True)
        root.lift()
        root.update()
        time.sleep(0.25)

        # 使用 Win32 窗口外框的物理像素坐标，避免 125%/150% DPI 下截小。
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        if not ctypes.windll.user32.GetWindowRect(root.winfo_id(), ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect 失败")
        ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                       all_screens=True).save(args.screenshot)
        print("截图：%s" % args.screenshot.resolve())

        app.tabs.select(app.screen_tab)
        root.update_idletasks()
        root.update()
        time.sleep(0.25)
        if not ctypes.windll.user32.GetWindowRect(root.winfo_id(), ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect 失败")
        screen_shot = args.screenshot.with_name(args.screenshot.stem + "_screen" + args.screenshot.suffix)
        ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                       all_screens=True).save(screen_shot)
        print("串口屏页签截图：%s" % screen_shot.resolve())

        app.tabs.select(app.analog_tab)
        root.update_idletasks()
        root.update()
        time.sleep(0.25)
        if not ctypes.windll.user32.GetWindowRect(root.winfo_id(), ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect 失败")
        analog_shot = args.screenshot.with_name(args.screenshot.stem + "_analog" + args.screenshot.suffix)
        ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                       all_screens=True).save(analog_shot)
        print("模拟量页签截图：%s" % analog_shot.resolve())

    app.closing = True
    root.destroy()
    print("人工核对 GUI 自测通过：命令帧、输入回显、输出回显、附加输入、全停、确认计数")


if __name__ == "__main__":
    main()
