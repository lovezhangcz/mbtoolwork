# -*- coding: utf-8 -*-
"""串口屏显示控件逐项人工核对页。

只生成 VGUS 页面/变量写帧，由 manual_io_tool.py 经 HOST 0x10 发送；
不控制继电器、开机键、按键灯或其他主板输出。
"""

import tkinter as tk
from tkinter import ttk

from ble_screen_interface_test import write_register, write_variable


DETAIL_ITEM_NAMES = (
    "左A相零偏", "左B相零偏", "左C相零偏",
    "左A相静态", "左B相静态", "左C相静态",
    "左A相吸附", "左B相吸附", "左C相吸附",
    "左霍尔低位", "左霍尔高位", "左霍尔速度", "左霍尔错误",
    "右A相零偏", "右B相零偏", "右C相零偏",
    "右A相静态", "右B相静态", "右C相静态",
    "右A相吸附", "右B相吸附", "右C相吸附",
    "右霍尔低位", "右霍尔高位", "右霍尔速度", "右霍尔错误",
    "母线电压", "母线电流零偏", "母线静态电流", "吸附总电流",
    "MOS温度低限", "MOS温度高限", "CPU电压", "遥控通信计数",
)

PAGE_NAMES = {0: "主页", 1: "测试明细", 2: "设置"}


def word_spec(key, name, address, values, expected, page=0, checks=None):
    if isinstance(values, int):
        values = (values,)
    if isinstance(expected, str):
        expected = (expected,)
    assert len(values) == len(expected)
    return {
        "key": key, "name": name, "address": address, "kind": "word",
        "values": tuple(values), "expected": tuple(expected), "page": page,
        "checks": checks or ((key, "已核对"),),
    }


def text_spec(key, name, address, text, max_bytes, page=0):
    return {
        "key": key, "name": name, "address": address, "kind": "text",
        "value": text, "expected": (text,), "max_bytes": max_bytes, "page": page,
        "checks": ((key, "已核对"),),
    }


MAIN_SPECS = (
    text_spec("main_status", "状态文本", 0x0100, "显示核对", 64),
    text_spec("main_model", "主板机型", 0x0160, "ZZ-TEST", 16),
    word_spec("main_progress", "进度数值和进度条", 0x0146,
              (50, 100, 0),
              ("数值 50，进度条 50%", "数值 100，进度条 100%", "数值 0，进度条 0%"),
              checks=(("main_progress_num", "数值"),
                      ("main_progress_bar", "进度条"))),
    word_spec("main_result", "总结论大图标", 0x0157, (1, 2, 0),
              ("绿色 √（PASS）", "红色 ×（FAIL）", "灰色 …（未测）")),
    word_spec("main_bus", "治具母线电压", 0x0140, 4000, "40.00"),
    word_spec("main_12v", "治具 12V", 0x0141, 12000, "12.000"),
    word_spec("main_5v", "治具 5V", 0x0142, 5000, "5.000"),
    word_spec("main_3v3", "治具 3.3V", 0x0143, 3300, "3.300"),
    word_spec("main_read_bus", "回读母线电压", 0x0150, 4321, "43.21"),
    word_spec("main_current", "总电流（有符号）", 0x0144, -123, "-1.23"),
    word_spec("main_temp", "MOS 温度", 0x0145, 4567, "45.67"),
    word_spec("main_cpu", "CPU 电压", 0x0151, 3280, "3.280"),
    word_spec("main_remote", "遥控通讯计数", 0x0152, 246, "246"),
    text_spec("main_alarm", "报警字", 0x01E0, "5AA5", 16),
    word_spec("main_done", "已测数量", 0x0154, 12, "12"),
    word_spec("main_pass", "通过数量", 0x0155, 10, "10"),
    word_spec("main_fail", "失败数量", 0x0156, 2, "2"),
    word_spec("main_elapsed", "测试耗时", 0x0158, 789, "78.9"),
)


def detail_decimals(index):
    if index in (9, 10, 22, 23, 32):
        return 3
    if index in (11, 12, 24, 25, 33):
        return 0
    return 2


def format_decimal(raw, decimals):
    if decimals == 0:
        return str(raw)
    sign = "-" if raw < 0 else ""
    digits = str(abs(raw)).rjust(decimals + 1, "0")
    return "%s%s.%s" % (sign, digits[:-decimals], digits[-decimals:])


def make_detail_specs():
    rows = []
    for index, name in enumerate(DETAIL_ITEM_NAMES):
        address = 0x0180 + index * 2
        raw = (index + 1) * 101
        decimals = detail_decimals(index)
        value = word_spec(
            "detail_%02d_value" % index, "%02d %s 数值" % (index, name), address,
            raw, format_decimal(raw, decimals), page=1)
        icon = word_spec(
            "detail_%02d_icon" % index, "%02d %s 图标" % (index, name), address + 1,
            (1, 2, 0), ("绿色 √", "红色 ×", "灰色 －"), page=1)
        rows.append((value, icon))
    return tuple(rows)


DETAIL_SPECS = make_detail_specs()

SETTING_SPECS = (
    text_spec("setting_version", "治具固件版本", 0x0168, "V9.9.9", 16, page=2),
    word_spec("setting_backlight", "背光数值回显", 0x0170, 37, "37", page=2),
    text_spec("setting_model", "主板机型（与主页同 VP）", 0x0160, "ZZ-SET", 16, page=2),
)


def encode_text(text, max_bytes):
    """短文本写入即可；FF FF 后的旧内容不影响显示，且避免 HOST 40B 上限。"""
    raw = text.encode("gbk")
    if len(raw) + 2 > max_bytes:
        raise ValueError("文本超过控件长度")
    if len(raw) % 2:
        raw += b" "
    return raw + b"\xFF\xFF"


def encode_word(value):
    return (value & 0xFFFF).to_bytes(2, "big")


def spec_data(spec, state=0):
    if spec["kind"] == "text":
        return encode_text(spec["value"], spec["max_bytes"])
    return encode_word(spec["values"][state])


class DisplayControlPanel(object):
    def __init__(self, parent, owner):
        self.owner = owner
        self.expected_vars = {}
        self.cycle = {}

        tip = tk.Label(
            parent,
            text="操作：点击测试 → 看串口屏是否显示右侧预期内容 → 人工勾选。图标和进度重复点击可切换三种状态。\n"
                 "这里只写显示变量，不动作继电器/开机键/按键灯；测试值保持到下一项操作。四路治具电压需 APP v1.0.15+ 防止周期覆盖。",
            justify="left", anchor="w", bg="#e8f4fd", fg="#17465e", padx=8, pady=6,
        )
        tip.pack(fill="x", pady=(2, 4))

        self.pages = ttk.Notebook(parent)
        self.pages.pack(fill="both", expand=True)
        main = ttk.Frame(self.pages, padding=4)
        details = ttk.Frame(self.pages, padding=4)
        settings = ttk.Frame(self.pages, padding=4)
        self.pages.add(main, text="主页 · 19 个控件")
        self.pages.add(details, text="明细 · 34 项 / 68 个控件")
        self.pages.add(settings, text="设置 · 3 个控件")

        self._build_main(main)
        self._build_details(details)
        self._build_settings(settings)
        self.owner._update_confirm()

    def _button(self, parent, text, command, row, column, width=12):
        button = ttk.Button(parent, text=text, command=command, width=width)
        button.grid(row=row, column=column, sticky="w", padx=3, pady=2)
        self.owner.io_buttons.append(button)
        return button

    def _checks(self, parent, checks, row, column):
        box = ttk.Frame(parent)
        box.grid(row=row, column=column, sticky="w", padx=2)
        for key, text in checks:
            var = tk.BooleanVar(value=False)
            self.owner.check_vars["display_" + key] = var
            ttk.Checkbutton(box, text=text, variable=var,
                            command=self.owner._update_confirm).pack(side="left", padx=2)

    def _expected(self, parent, key, row, column, width=30):
        var = tk.StringVar(value="尚未测试")
        self.expected_vars[key] = var
        ttk.Label(parent, textvariable=var, width=width, foreground="#17465e").grid(
            row=row, column=column, sticky="w", padx=3)

    def _header(self, parent, detail=False):
        labels = (("项目", "数值 VP", "操作", "数值预期", "数值确认",
                   "图标 VP", "图标操作", "图标预期", "图标确认") if detail else
                  ("显示控件", "VP", "操作", "屏上预期", "人工确认"))
        for column, text in enumerate(labels):
            ttk.Label(parent, text=text, font=("Microsoft YaHei UI", 9, "bold")).grid(
                row=0, column=column, sticky="w", padx=3, pady=3)

    def _spec_row(self, parent, spec, row):
        ttk.Label(parent, text=spec["name"]).grid(row=row, column=0, sticky="w", padx=3, pady=2)
        ttk.Label(parent, text="0x%04X" % spec["address"]).grid(row=row, column=1, sticky="w", padx=3)
        text = "下一态" if len(spec["expected"]) > 1 else "测试"
        self._button(parent, text, lambda s=spec: self.run_spec(s), row, 2, 8)
        self._expected(parent, spec["key"], row, 3)
        self._checks(parent, spec["checks"], row, 4)

    def _build_main(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 3))
        self._button(bar, "主页全部恢复待机", lambda: self.clear_specs(MAIN_SPECS, 0), 0, 0, 18)
        ttk.Label(bar, text="进度条与进度数值共用 0x0146，需分别观察并勾选。",
                  foreground="#555555").grid(row=0, column=1, sticky="w", padx=8)
        groups = ttk.Notebook(parent)
        groups.pack(fill="both", expand=True)
        halves = (("状态 / 进度 / 治具电压", MAIN_SPECS[:9]),
                  ("主板回读 / 统计", MAIN_SPECS[9:]))
        for title, specs in halves:
            page = ttk.Frame(groups, padding=5)
            groups.add(page, text=title)
            self._header(page)
            for row, spec in enumerate(specs, start=1):
                self._spec_row(page, spec, row)

    def _build_details(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 3))
        self._button(bar, "34 项全部恢复待机", self.clear_details, 0, 0, 18)
        ttk.Label(bar, text="每项先写数值，再重复点“图标下一态”核对绿√、红×、灰－；数值与图标分别勾选。",
                  foreground="#555555").grid(row=0, column=1, sticky="w", padx=8)
        groups = ttk.Notebook(parent)
        groups.pack(fill="both", expand=True)
        ranges = (("00～08", 0, 9), ("09～16", 9, 17),
                  ("17～25", 17, 26), ("26～33", 26, 34))
        for title, start, stop in ranges:
            specs = DETAIL_SPECS[start:stop]
            page = ttk.Frame(groups, padding=3)
            groups.add(page, text=title)
            self._header(page, detail=True)
            for row, (value, icon) in enumerate(specs, start=1):
                ttk.Label(page, text=value["name"].rsplit(" 数值", 1)[0]).grid(
                    row=row, column=0, sticky="w", padx=3, pady=2)
                ttk.Label(page, text="0x%04X" % value["address"]).grid(row=row, column=1, sticky="w")
                self._button(page, "写数值", lambda s=value: self.run_spec(s), row, 2, 9)
                self._expected(page, value["key"], row, 3, 11)
                self._checks(page, value["checks"], row, 4)
                ttk.Label(page, text="0x%04X" % icon["address"]).grid(row=row, column=5, sticky="w")
                self._button(page, "图标下一态", lambda s=icon: self.run_spec(s), row, 6, 11)
                self._expected(page, icon["key"], row, 7, 11)
                self._checks(page, icon["checks"], row, 8)

    def _build_settings(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 3))
        self._button(bar, "设置页全部恢复待机", lambda: self.clear_specs(SETTING_SPECS, 2), 0, 0, 18)
        ttk.Label(bar, text="背光测试仅改变数值回显 0x0170，不改变实际背光亮度。",
                  foreground="#555555").grid(row=0, column=1, sticky="w", padx=8)
        box = ttk.LabelFrame(parent, text="设置页显示控件", padding=5)
        box.pack(fill="x")
        self._header(box)
        for row, spec in enumerate(SETTING_SPECS, start=1):
            self._spec_row(box, spec, row)

    def _select_page(self, page):
        self.owner.analog_auto.set(False)
        self.owner._screen_raw(write_register(0x03, page.to_bytes(2, "big")),
                               "显示核对：切到%s" % PAGE_NAMES[page])

    def run_spec(self, spec):
        """供按钮和协议自测调用；只发切页及一个变量写帧。"""
        state = self.cycle.get(spec["key"], 0) % len(spec["expected"])
        self.cycle[spec["key"]] = (state + 1) % len(spec["expected"])
        data = spec_data(spec, state)
        self._select_page(spec["page"])
        self.owner._screen_raw(write_variable(spec["address"], data),
                               "%s → %s" % (spec["name"], spec["expected"][state]))
        self.expected_vars[spec["key"]].set("应显示：" + spec["expected"][state])

    def clear_specs(self, specs, page):
        self._select_page(page)
        for spec in specs:
            data = b"\xFF\xFF" if spec["kind"] == "text" else b"\x00\x00"
            self.owner._screen_raw(write_variable(spec["address"], data),
                                   "%s 恢复待机" % spec["name"])
            self.expected_vars[spec["key"]].set("已清零 / 待机")
            self.cycle[spec["key"]] = 0

    def clear_details(self):
        self._select_page(1)
        # 8 项×2 字=32B，VGUS 帧共 38B，满足 HOST DATA<=40B。
        for start in range(0, len(DETAIL_SPECS), 8):
            count = min(8, len(DETAIL_SPECS) - start)
            address = 0x0180 + start * 2
            self.owner._screen_raw(write_variable(address, bytes(count * 4)),
                                   "明细 %02d～%02d 恢复待机" % (start, start + count - 1))
        for value, icon in DETAIL_SPECS:
            for spec in (value, icon):
                self.expected_vars[spec["key"]].set("已清零 / 待机")
                self.cycle[spec["key"]] = 0
