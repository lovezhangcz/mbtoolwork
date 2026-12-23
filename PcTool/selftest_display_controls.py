# -*- coding: utf-8 -*-
"""显示控件核对页的无硬件协议/GUI 自测。

python selftest_display_controls.py
python selftest_display_controls.py --screenshot logs/display_controls.png
"""

import argparse
import time
import tkinter as tk
from pathlib import Path

import protocols as P
from ble_screen_interface_test import write_register, write_variable
from display_control_panel import (
    DETAIL_SPECS, MAIN_SPECS, SETTING_SPECS, DisplayControlPanel,
    encode_text, spec_data,
)
from manual_io_tool import ManualIoApp


class FakeLink(object):
    def __init__(self):
        self.frames = []

    def send(self, data):
        self.frames.append(bytes(data))


def all_specs():
    yield from MAIN_SPECS
    for value, icon in DETAIL_SPECS:
        yield value
        yield icon
    yield from SETTING_SPECS


def verify_definitions():
    assert len(MAIN_SPECS) == 18                 # 进度行对应两个显示控件
    assert len(DETAIL_SPECS) == 34
    assert len(SETTING_SPECS) == 3
    specs = list(all_specs())
    assert len(specs) == 89                      # 18+68+3 个操作，90 个物理控件
    keys = [spec["key"] for spec in specs]
    assert len(keys) == len(set(keys))
    check_keys = [key for spec in specs for key, _text in spec["checks"]]
    assert len(check_keys) == 90
    assert len(check_keys) == len(set(check_keys))

    addresses = []
    for index, (value, icon) in enumerate(DETAIL_SPECS):
        assert value["address"] == 0x0180 + index * 2
        assert icon["address"] == value["address"] + 1
        assert value["page"] == icon["page"] == 1
        addresses.extend((value["address"], icon["address"]))
    assert addresses == list(range(0x0180, 0x01C4))
    assert DETAIL_SPECS[-1][0]["address"] == 0x01C2
    assert DETAIL_SPECS[-1][1]["address"] == 0x01C3

    assert encode_text("显示核对", 64) == "显示核对".encode("gbk") + b"\xFF\xFF"
    assert encode_text("ZZ-TEST", 16) == b"ZZ-TEST \xFF\xFF"
    assert spec_data(MAIN_SPECS[9]) == b"\xFF\x85"       # -123，有符号补码
    for spec in specs:
        for state in range(len(spec["expected"])):
            data = spec_data(spec, state)
            assert len(data) % 2 == 0
            frame = write_variable(spec["address"], data)
            assert len(frame) <= 40, (spec["key"], len(frame))


def make_app(screenshot=False):
    if screenshot:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.geometry("1180x900+20+20")
    app = ManualIoApp(root)
    return root, app


def verify_gui_and_frames():
    root, app = make_app()
    fake = FakeLink()
    app.link = fake

    # 未连接时所有动作按钮均禁用，包括新增的显示控件测试按钮。
    assert not app.connected
    for widget in app.io_buttons:
        assert str(widget.cget("state")) == "disabled"
    assert str(app.stop_button.cget("state")) == "disabled"
    assert len(app.check_vars) == 109            # 原有 19 + 显示 90
    assert app.confirm_text.get() == "人工确认：0 / 109"

    app.connected = True
    app.manual_ready = True
    app._set_io_enabled(True)
    action_frames = []

    for spec in all_specs():
        for state in range(len(spec["expected"])):
            start = len(fake.frames)
            app.display_panel.run_spec(spec)
            sent = fake.frames[start:]
            assert len(sent) == 2, spec["key"]
            assert sent[0] == P.host_frame(
                P.CMD_VGUS_RAW, write_register(0x03, spec["page"].to_bytes(2, "big")))
            assert sent[1] == P.host_frame(
                P.CMD_VGUS_RAW, write_variable(spec["address"], spec_data(spec, state)))
            assert app.display_panel.expected_vars[spec["key"]].get() == \
                   "应显示：" + spec["expected"][state]
            action_frames.extend(sent)

    # 所有显示测试只发 VGUS_RAW，绝不能动作继电器、开机键、灯或蜂鸣器。
    assert action_frames
    assert all(frame[3] == P.CMD_VGUS_RAW for frame in action_frames)
    assert not any(frame[3] in (P.CMD_MANUAL_OUT, P.CMD_MANUAL_MODE)
                   for frame in action_frames)
    assert not any(var.get() for key, var in app.check_vars.items()
                   if key.startswith("display_"))

    # 清零/恢复待机仍遵守 40B 限制；明细按 8 项一帧，共 5 帧。
    start = len(fake.frames)
    app.display_panel.clear_specs(MAIN_SPECS, 0)
    main_clear = fake.frames[start:]
    assert len(main_clear) == 1 + len(MAIN_SPECS)
    assert all(len(frame) - 5 <= 40 for frame in main_clear)

    start = len(fake.frames)
    app.display_panel.clear_details()
    detail_clear = fake.frames[start:]
    assert len(detail_clear) == 6
    expected_sizes = (8, 8, 8, 8, 2)
    for index, count in enumerate(expected_sizes):
        host_payload = detail_clear[index + 1][4:-1]
        expected = write_variable(0x0180 + index * 16, bytes(count * 4))
        assert host_payload == expected
        assert len(host_payload) <= 40

    start = len(fake.frames)
    app.display_panel.clear_specs(SETTING_SPECS, 2)
    assert len(fake.frames) - start == 1 + len(SETTING_SPECS)

    # 模拟量回读仍只更新模拟量标签，不改变显示核对预期或人工勾选。
    app.display_panel.run_spec(MAIN_SPECS[4])
    before = app.display_panel.expected_vars[MAIN_SPECS[4]["key"]].get()
    app._on_screen_read(b"\xA5\x5A\x0C\x83\x01\x40\x04" +
                        b"\x10\x68\x2E\xE0\x13\x88\x0C\xE4")
    assert app.analog_value_labels[0]["text"] == "42.00 V"
    assert app.display_panel.expected_vars[MAIN_SPECS[4]["key"]].get() == before

    app.closing = True
    root.destroy()
    print("显示控件自测通过：90 控件、34 项地址、三态、文本、负数、40B 上限、无 IO 动作")


def capture(app, root, path, page):
    import ctypes
    from PIL import ImageGrab

    class RECT(ctypes.Structure):
        _fields_ = (("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long))

    app.tabs.select(app.display_tab)
    app.display_panel.pages.select(page)
    root.update_idletasks()
    root.update()
    root.lift()
    time.sleep(0.25)
    rect = RECT()
    if not ctypes.windll.user32.GetWindowRect(root.winfo_id(), ctypes.byref(rect)):
        raise RuntimeError("GetWindowRect 失败")
    ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom),
                   all_screens=True).save(path)
    print("截图：%s" % path.resolve())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    verify_definitions()
    verify_gui_and_frames()

    if args.screenshot:
        root, app = make_app(screenshot=True)
        app.version_text.set("固件：v1.0.15（仿真）")
        app.conn_text.set("显示控件 GUI 仿真")
        args.screenshot.parent.mkdir(parents=True, exist_ok=True)
        capture(app, root, args.screenshot, 0)
        detail_shot = args.screenshot.with_name(args.screenshot.stem + "_detail" + args.screenshot.suffix)
        capture(app, root, detail_shot, 1)
        setting_shot = args.screenshot.with_name(args.screenshot.stem + "_setting" + args.screenshot.suffix)
        capture(app, root, setting_shot, 2)
        app.closing = True
        root.destroy()


if __name__ == "__main__":
    main()
