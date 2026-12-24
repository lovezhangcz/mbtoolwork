# -*- coding: utf-8 -*-
"""治具 IO 与串口屏人工诊断工具（BLE）。

包含继电器、按键灯、实体按键，以及屏版本、切页、触摸键值、文本变量、
背光和屏蜂鸣器核对。复用 ref_pcsoft/ble_serial_bridge.py 的已验证连接实现。
连接后自动进入
人工核对模式，冻结主板自动测试流程；断开或关闭窗口前执行全部关闭。
主板另有 5 秒无人工命令自动全停兜底。

运行：python manual_io_tool.py
"""

import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import protocols as P
from ble_screen_debug import SyncRefBle
from ble_screen_interface_test import (
    read_register, read_variable, vgus_frames, write_register, write_variable,
)
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool
from display_control_panel import DisplayControlPanel


OUTPUTS = (
    (P.MANUAL_OUT_RELAY, "主板供电继电器", "PC13", 0, "吸合", "断开"),
    (P.MANUAL_OUT_POWER_KEY, "主板开机键输出", "PC15", 1, "按下", "松开"),
    (P.MANUAL_OUT_DISCHARGE, "残电排放输出", "PD0", 6, "排放", "关闭"),
    (P.MANUAL_OUT_LED1, "KEY1 按键灯", "PC7", 2, "亮", "灭"),
    (P.MANUAL_OUT_LED2, "KEY2 按键灯", "PB15", 3, "亮", "灭"),
    (P.MANUAL_OUT_LED3, "KEY3 按键灯", "PB13", 4, "亮", "灭"),
    (P.MANUAL_OUT_TEST_LED, "测试键灯", "PC1", 5, "亮", "灭"),
)

KEYS = (
    (0, "KEY1 实体按键", "PC6（低有效）"),
    (1, "KEY2 实体按键", "PB14（低有效）"),
    (2, "KEY3 实体按键", "PB12（低有效）"),
    (3, "测试键", "PC2（低有效）"),
)


class ManualIoApp(object):
    def __init__(self, root):
        self.root = root
        self.root.title("治具硬件人工核对 · IO / 模拟量 / 串口屏 / 显示控件")
        self.root.geometry("1180x980")
        self.root.minsize(1000, 860)

        self.link = None
        self.connected = False
        self.manual_ready = False
        self.closing = False
        self.rxq = queue.Queue()
        self.logq = queue.Queue()
        self.uiq = queue.Queue()
        self.parser = P.HostParser()
        self.inflight = False
        self.last_poll = 0.0
        self.last_input = 0.0
        self.last_analog_poll = 0.0

        self.address = tk.StringVar(value=DEFAULT_ADDRESS)
        self.conn_text = tk.StringVar(value="未连接")
        self.mode_text = tk.StringVar(value="自动测试模式")
        self.version_text = tk.StringVar(value="固件：未读取")
        self.confirm_text = tk.StringVar(value="人工确认：0 / 111")
        self.screen_version_text = tk.StringVar(value="屏版本：未读取")
        self.screen_date_text = tk.StringVar(value="固件日期：未读取")
        self.screen_page_text = tk.StringVar(value="当前页：未读取")
        self.screen_bl_text = tk.StringVar(value="背光：未读取")
        self.screen_text_value = tk.StringVar(value="机型文本：未读取")
        self.screen_key_text = tk.StringVar(value="最后触摸键值：未读取")
        self.screen_coord_text = tk.StringVar(value="触摸坐标：未读取")
        self.screen_touch_enable_text = tk.StringVar(value="触摸使能：未读取")
        self.screen_selftest_text = tk.StringVar(value="系统自检：未读取")
        self.analog_state_text = tk.StringVar(value="流程状态：未读取")
        self.analog_auto = tk.BooleanVar(value=True)
        self.screen_bl = 0x40
        self.output_labels = {}
        self.input_labels = {}
        self.analog_value_labels = {}
        self.analog_word_labels = {}
        self.check_vars = {}
        self.io_buttons = []

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(30, self._pump)
        self.root.after(100, self._poll)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill="both", expand=True)

        conn = ttk.LabelFrame(outer, text="蓝牙连接", padding=8)
        conn.pack(fill="x")
        ttk.Label(conn, text="地址").pack(side="left")
        self.address_entry = ttk.Entry(conn, textvariable=self.address, width=22)
        self.address_entry.pack(side="left", padx=(4, 10))
        self.conn_button = ttk.Button(conn, text="连接并进入人工核对", command=self._toggle_conn)
        self.conn_button.pack(side="left")
        ttk.Label(conn, textvariable=self.conn_text, foreground="#b00020").pack(side="left", padx=10)
        ttk.Label(conn, textvariable=self.version_text).pack(side="right")

        warning = tk.Label(
            outer,
            text="安全提示：供电继电器、主板开机键和残电排放都会真实动作。请确认接线与负载；随时点击“全部关闭”。",
            bg="#fff2cc", fg="#7f4e00", anchor="w", padx=8, pady=7,
        )
        warning.pack(fill="x", pady=(8, 6))

        status = ttk.Frame(outer)
        status.pack(fill="x", pady=(0, 6))
        ttk.Label(status, text="当前模式：").pack(side="left")
        self.mode_label = ttk.Label(status, textvariable=self.mode_text, foreground="#555555")
        self.mode_label.pack(side="left")
        ttk.Label(status, textvariable=self.confirm_text, font=("Microsoft YaHei UI", 10, "bold")).pack(side="right")
        self.stop_button = tk.Button(
            status, text="全部关闭", command=self._all_off,
            bg="#c62828", fg="white", activebackground="#9c1c1c",
            activeforeground="white", font=("Microsoft YaHei UI", 10, "bold"),
            relief="raised", padx=16, pady=4,
        )
        self.stop_button.pack(side="right", padx=(0, 16))

        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        self.io_tab = ttk.Frame(self.tabs, padding=4)
        self.analog_tab = ttk.Frame(self.tabs, padding=4)
        self.screen_tab = ttk.Frame(self.tabs, padding=4)
        self.display_tab = ttk.Frame(self.tabs, padding=4)
        self.tabs.add(self.io_tab, text="继电器 / 指示灯 / 实体按键")
        self.tabs.add(self.analog_tab, text="模拟量采样")
        self.tabs.add(self.screen_tab, text="串口屏诊断")
        self.tabs.add(self.display_tab, text="显示控件核对 · 90 项")

        out_box = ttk.LabelFrame(self.io_tab, text="① 输出人工核对（状态来自主板 GPIO 回读）", padding=8)
        out_box.pack(fill="x", pady=4)
        for col, text in enumerate(("输出", "引脚", "实际状态", "人工操作", "确认")):
            ttk.Label(out_box, text=text, font=("Microsoft YaHei UI", 9, "bold")).grid(
                row=0, column=col, sticky="w", padx=5, pady=3)
        for row, (oid, name, pin, _bit, on_text, off_text) in enumerate(OUTPUTS, start=1):
            ttk.Label(out_box, text=name).grid(row=row, column=0, sticky="w", padx=5, pady=4)
            ttk.Label(out_box, text=pin).grid(row=row, column=1, sticky="w", padx=5)
            state = tk.Label(out_box, text="未知", width=8, bg="#e0e0e0", fg="#444444")
            state.grid(row=row, column=2, padx=5)
            self.output_labels[oid] = state
            actions = ttk.Frame(out_box)
            actions.grid(row=row, column=3, sticky="w", padx=5)
            on_button = ttk.Button(actions, text=on_text, width=8,
                                   command=lambda i=oid: self._set_output(i, 1))
            on_button.pack(side="left")
            off_button = ttk.Button(actions, text=off_text, width=8,
                                    command=lambda i=oid: self._set_output(i, 0))
            off_button.pack(side="left", padx=(5, 0))
            self.io_buttons.extend((on_button, off_button))
            var = tk.BooleanVar(value=False)
            self.check_vars["out%d" % oid] = var
            ttk.Checkbutton(out_box, text="已核对", variable=var,
                            command=self._update_confirm).grid(row=row, column=4, padx=8)

        key_box = ttk.LabelFrame(self.io_tab, text="② 实体按键输入人工核对（请逐一路按下、松开）", padding=8)
        key_box.pack(fill="x", pady=4)
        for col, text in enumerate(("输入", "引脚", "实时状态", "确认")):
            ttk.Label(key_box, text=text, font=("Microsoft YaHei UI", 9, "bold")).grid(
                row=0, column=col, sticky="w", padx=5, pady=3)
        for row, (bit, name, pin) in enumerate(KEYS, start=1):
            ttk.Label(key_box, text=name).grid(row=row, column=0, sticky="w", padx=5, pady=5)
            ttk.Label(key_box, text=pin).grid(row=row, column=1, sticky="w", padx=5)
            state = tk.Label(key_box, text="未知", width=12, bg="#e0e0e0", fg="#444444")
            state.grid(row=row, column=2, sticky="w", padx=5)
            self.input_labels[bit] = state
            var = tk.BooleanVar(value=False)
            self.check_vars["key%d" % (bit + 1)] = var
            ttk.Checkbutton(key_box, text="已核对", variable=var,
                            command=self._update_confirm).grid(row=row, column=3, padx=8)

        detect = ttk.LabelFrame(self.io_tab, text="③ 附加状态回读（不需要勾选）", padding=8)
        detect.pack(fill="x", pady=4)
        ttk.Label(detect, text="上电按键 ACT_ON（PC14）").grid(row=0, column=0, sticky="w", padx=5, pady=3)
        self.dut_label = tk.Label(detect, text="未知", width=12, bg="#e0e0e0", fg="#444444")
        self.dut_label.grid(row=0, column=1, padx=5)
        ttk.Label(detect, text="残电排放输出 ACT_DISCHG（PD0）").grid(row=0, column=2, sticky="w", padx=(25, 5))
        self.dischg_label = tk.Label(detect, text="未知", width=12, bg="#e0e0e0", fg="#444444")
        self.dischg_label.grid(row=0, column=3, padx=5)

        def screen_button(parent, text, command, row, col, width=11):
            button = ttk.Button(parent, text=text, width=width, command=command)
            button.grid(row=row, column=col, sticky="w", padx=4, pady=5)
            self.io_buttons.append(button)
            return button

        def screen_check(parent, key, row, col):
            var = tk.BooleanVar(value=False)
            self.check_vars[key] = var
            ttk.Checkbutton(parent, text="已核对", variable=var,
                            command=self._update_confirm).grid(row=row, column=col, padx=6)

        comm = ttk.LabelFrame(self.screen_tab, text="① 屏通信、页面与物理触摸", padding=8)
        comm.pack(fill="x", pady=4)
        screen_button(comm, "读取版本/日期", self._read_screen_info, 0, 0, 14)
        ttk.Label(comm, textvariable=self.screen_version_text).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(comm, textvariable=self.screen_date_text).grid(row=0, column=2, sticky="w", padx=8)
        screen_check(comm, "screen_comm", 0, 3)
        for col, (text, page) in enumerate((("主页", 0), ("测试明细", 1), ("设置", 2))):
            screen_button(comm, text, lambda p=page: self._set_screen_page(p), 1, col)
        screen_button(comm, "读取当前页", self._read_screen_page, 1, 3)
        ttk.Label(comm, textvariable=self.screen_page_text).grid(row=1, column=4, sticky="w", padx=8)
        screen_check(comm, "screen_page", 1, 5)
        ttk.Label(comm, text="触摸核对：手点屏上的“明细/设置/返回”，再点上方“读取当前页”，页号应分别为 1/2/0。",
                  foreground="#555555").grid(row=2, column=0, columnspan=4, sticky="w", padx=5, pady=6)
        screen_check(comm, "screen_touch", 2, 4)
        screen_button(comm, "读取触摸状态", self._read_touch_key, 3, 0, 14)
        ttk.Label(comm, textvariable=self.screen_key_text).grid(row=3, column=1, columnspan=3, sticky="w", padx=8)
        screen_button(comm, "启用触摸", self._enable_touch, 3, 4, 12)
        ttk.Label(comm, textvariable=self.screen_coord_text).grid(row=4, column=0, columnspan=6, sticky="w", padx=8)
        ttk.Label(comm, textvariable=self.screen_touch_enable_text).grid(row=5, column=0, columnspan=3, sticky="w", padx=8)
        ttk.Label(comm, textvariable=self.screen_selftest_text).grid(row=5, column=3, columnspan=3, sticky="w", padx=8)
        ttk.Label(comm, text="请先点击屏幕，再读取完整状态；不要在校准原因未明时执行触摸校准。",
                  foreground="#555555").grid(row=6, column=0, columnspan=6, sticky="w", padx=5, pady=4)

        display = ttk.LabelFrame(self.screen_tab, text="② 文本变量、背光与屏蜂鸣器", padding=8)
        display.pack(fill="x", pady=4)
        screen_button(display, "写入 IF-OK", self._write_screen_test_text, 0, 0)
        screen_button(display, "读取文本", self._read_screen_text, 0, 1)
        screen_button(display, "文本清零", self._clear_screen_test_text, 0, 2)
        ttk.Label(display, textvariable=self.screen_text_value).grid(row=0, column=3, sticky="w", padx=8)
        screen_check(display, "screen_text", 0, 4)
        screen_button(display, "背光 -", lambda: self._adjust_backlight(-8), 1, 0)
        screen_button(display, "背光 +", lambda: self._adjust_backlight(8), 1, 1)
        screen_button(display, "读取背光", self._read_backlight, 1, 2)
        screen_button(display, "恢复最亮", lambda: self._set_backlight(0x40), 1, 3)
        ttk.Label(display, textvariable=self.screen_bl_text).grid(row=1, column=4, sticky="w", padx=8)
        screen_check(display, "screen_backlight", 1, 5)
        screen_button(display, "屏蜂鸣 0.2 秒", self._screen_buzzer, 2, 0, 14)
        ttk.Label(display, text="点击后请听串口屏是否短响；此操作不涉及被测板。").grid(
            row=2, column=1, columnspan=3, sticky="w", padx=8)
        screen_check(display, "screen_buzzer", 2, 4)

        analog = ttk.LabelFrame(self.analog_tab, text="ADS131M04 四路电压（周期采样回读）", padding=8)
        analog.pack(fill="x", pady=4)
        screen_button(analog, "读取模拟量", self._read_analog, 0, 0, 14)
        ttk.Label(analog, textvariable=self.analog_state_text).grid(
            row=0, column=1, columnspan=2, sticky="w", padx=8)
        auto = ttk.Checkbutton(analog, text="每秒自动刷新", variable=self.analog_auto)
        auto.grid(row=0, column=3, sticky="w", padx=8)
        self.io_buttons.append(auto)
        for col, text in enumerate(("通道", "换算电压", "屏变量字", "人工确认")):
            ttk.Label(analog, text=text, font=("Microsoft YaHei UI", 9, "bold")).grid(
                row=1, column=col, sticky="w", padx=6, pady=4)
        channels = (("AIN0", "母线电压"), ("AIN1", "12 V 通道"),
                    ("AIN2", "5 V 通道"), ("AIN3", "3.3 V 通道"))
        for row, (channel, name) in enumerate(channels, start=2):
            index = row - 2
            ttk.Label(analog, text="%s  %s" % (channel, name)).grid(
                row=row, column=0, sticky="w", padx=6, pady=6)
            value = tk.Label(analog, text="未读取", width=18, bg="#e0e0e0", fg="#444444",
                             font=("Microsoft YaHei UI", 12, "bold"))
            value.grid(row=row, column=1, sticky="w", padx=6)
            self.analog_value_labels[index] = value
            word = ttk.Label(analog, text="字：--")
            word.grid(row=row, column=2, sticky="w", padx=8)
            self.analog_word_labels[index] = word
            screen_check(analog, "analog%d" % index, row, 3)
        ttk.Label(analog, text="读数来自主板写入的屏变量 VP 0x0140～0x0143，不是直接 ADC 原始码。",
                  foreground="#555555").grid(row=6, column=0, columnspan=4, sticky="w", padx=6, pady=(8, 2))
        ttk.Label(analog, text="请外加已知电压比对；若接近 25.20 / 6.84 / 3.00 / 1.944 V 后不再上升，可能已削顶。",
                  foreground="#b00020").grid(row=7, column=0, columnspan=4, sticky="w", padx=6, pady=2)

        self.display_panel = DisplayControlPanel(self.display_tab, self)

        log_head = ttk.Frame(outer)
        log_head.pack(fill="x", pady=(6, 0))
        ttk.Label(log_head, text="操作日志").pack(side="left")
        ttk.Button(log_head, text="清空", width=6, command=lambda: self.log.delete("1.0", "end")).pack(side="right")
        self.log = tk.Text(outer, height=9, wrap="none", state="normal")
        self.log.pack(fill="both", expand=True, pady=(3, 0))
        self._set_io_enabled(False)

    def _set_io_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for button in self.io_buttons:
            button.config(state=state)
        self.stop_button.config(state=state)

    def _update_confirm(self):
        count = sum(1 for var in self.check_vars.values() if var.get())
        self.confirm_text.set("人工确认：%d / %d" % (count, len(self.check_vars)))

    # -------------------------------------------------------------- 连接
    def _toggle_conn(self):
        if self.connected:
            self._disconnect()
            return
        address = self.address.get().strip().upper()
        if len(address) != 17:
            messagebox.showwarning("地址错误", "请输入完整蓝牙地址，例如 D7:BE:84:86:3C:86")
            return
        self.address.set(address)
        self.conn_button.config(state="disabled", text="连接中…")
        self.conn_text.set("正在连接…")
        threading.Thread(target=self._connect_worker, args=(address,), daemon=True).start()

    def _connect_worker(self, address):
        try:
            ref = load_ref_tool(DEFAULT_REF_TOOL)
            link = SyncRefBle(ref, address, self.rxq.put, self.logq.put, chunk=244)
            self.link = link
            link.open()
            self.uiq.put(("connected", None))
        except Exception as exc:
            self.uiq.put(("connect_error", "%s: %s" % (type(exc).__name__, exc)))

    def _disconnect(self):
        if self.link is not None:
            try:
                if self.connected:
                    self._send_host(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0]))
                    self._send_host(P.CMD_MANUAL_MODE, b"\x00")
                    time.sleep(0.12)
                self.link.close()
            except Exception as exc:
                self._log("断开时异常：%s" % exc)
        self.link = None
        self._set_disconnected_ui("已断开")

    def _set_disconnected_ui(self, text):
        self.connected = False
        self.manual_ready = False
        self.inflight = False
        self.conn_text.set(text)
        self.mode_text.set("自动测试模式")
        self.mode_label.config(foreground="#555555")
        self.conn_button.config(state="normal", text="连接并进入人工核对")
        self.address_entry.config(state="normal")
        self._set_io_enabled(False)
        for label in list(self.output_labels.values()) + list(self.input_labels.values()):
            label.config(text="未知", bg="#e0e0e0", fg="#444444")
        self.dut_label.config(text="未知", bg="#e0e0e0", fg="#444444")
        self.dischg_label.config(text="未知", bg="#e0e0e0", fg="#444444")
        self.screen_version_text.set("屏版本：未读取")
        self.screen_date_text.set("固件日期：未读取")
        self.screen_page_text.set("当前页：未读取")
        self.screen_bl_text.set("背光：未读取")
        self.screen_text_value.set("机型文本：未读取")
        self.screen_key_text.set("最后触摸键值：未读取")
        self.screen_coord_text.set("触摸坐标：未读取")
        self.screen_touch_enable_text.set("触摸使能：未读取")
        self.screen_selftest_text.set("系统自检：未读取")
        self.analog_state_text.set("流程状态：未读取")
        for label in self.analog_value_labels.values():
            label.config(text="未读取", bg="#e0e0e0", fg="#444444")
        for label in self.analog_word_labels.values():
            label.config(text="字：--")

    def _on_close(self):
        if self.closing:
            return
        self.closing = True
        self._disconnect()
        self.root.destroy()

    # -------------------------------------------------------------- 命令
    def _send_host(self, cmd, data=b""):
        if not (self.connected and self.link is not None):
            return False
        try:
            self.link.send(P.host_frame(cmd, data))
            return True
        except Exception as exc:
            self.logq.put("发送失败：%s" % exc)
            self.uiq.put(("link_error", str(exc)))
            return False

    def _set_output(self, oid, on):
        if not self.manual_ready:
            messagebox.showwarning("尚未就绪", "请先连接并确认已进入人工核对模式")
            return
        confirmations = {
            P.MANUAL_OUT_RELAY: ("确认继电器吸合", "将真实接通被测板主电源，并先关闭残电排放。"),
            P.MANUAL_OUT_POWER_KEY: ("确认按下主板开机键", "将真实动作 PC15 开机输出，并先关闭残电排放。"),
            P.MANUAL_OUT_DISCHARGE: ("确认开启残电排放", "将真实开启 PD0 放电输出，并先断开主供电和开机键。"),
        }
        if on and oid in confirmations:
            title, action = confirmations[oid]
            if not messagebox.askokcancel(title, action + "\n确认接线和负载安全后继续？"):
                return
        self._send_host(P.CMD_MANUAL_OUT, bytes([oid, 1 if on else 0]))
        self._poll_now()

    def _all_off(self):
        if self._send_host(P.CMD_MANUAL_OUT, bytes([P.MANUAL_OUT_ALL_OFF, 0])):
            self._log("已发送：全部关闭")
            self._poll_now()

    # -------------------------------------------------------------- 串口屏
    def _screen_raw(self, frame, description):
        if self._send_host(P.CMD_VGUS_RAW, frame):
            self._log("屏写入：%s" % description)

    def _screen_read(self, frame, description):
        if self._send_host(P.CMD_VGUS_READ, frame):
            self._log("屏读取：%s" % description)

    def _read_screen_info(self):
        self._screen_read(read_register(0x00, 1), "版本")
        self._screen_read(read_register(0xF0, 3), "固件日期")

    def _set_screen_page(self, page):
        self._screen_raw(write_register(0x03, page.to_bytes(2, "big")), "切换到第 %d 页" % page)
        self.root.after(450, self._read_screen_page)

    def _read_screen_page(self):
        self._screen_read(read_register(0x03, 2), "当前页面")

    def _write_screen_test_text(self):
        data = b"IF-OK".ljust(14, b" ") + b"\xFF\xFF"
        self._screen_raw(write_variable(0x0160, data), "机型文本写入 IF-OK")
        self.root.after(250, self._read_screen_text)

    def _read_screen_text(self):
        self._screen_read(read_variable(0x0160, 8), "机型文本")

    def _clear_screen_test_text(self):
        self._screen_raw(write_variable(0x0160, bytes(16)), "机型文本清零")
        self.root.after(250, self._read_screen_text)

    def _read_touch_key(self):
        self._screen_read(read_variable(0x0200, 1), "最后触摸键值")
        self._screen_read(read_register(0x05, 6), "触摸标志、状态和坐标")
        self._screen_read(read_register(0x0B, 1), "触摸使能")
        self._screen_read(read_register(0xF3, 4), "系统自检")

    def _enable_touch(self):
        self._screen_raw(write_register(0x0B, b"\xFF"), "启用触摸")
        self.root.after(300, lambda: self._screen_read(read_register(0x0B, 1), "触摸使能回读"))

    def _set_backlight(self, value):
        value = max(8, min(0x40, value))
        self._screen_raw(write_register(0x01, bytes([value])), "背光=%d" % value)
        self.root.after(250, self._read_backlight)

    def _adjust_backlight(self, delta):
        self._set_backlight(self.screen_bl + delta)

    def _read_backlight(self):
        self._screen_read(read_register(0x01, 1), "背光")

    def _screen_buzzer(self):
        self._screen_raw(write_register(0x02, b"\x14"), "屏蜂鸣 0.2 秒")

    def _read_analog(self):
        self.last_analog_poll = time.monotonic()
        self._screen_read(read_variable(0x0100, 16), "流程状态")
        self._screen_read(read_variable(0x0140, 4), "ADS131 四路电压")

    def _poll_now(self):
        self.inflight = False
        self._poll()

    def _poll(self):
        if self.closing:
            return
        now = time.monotonic()
        if self.connected and self.manual_ready:
            if not self.inflight or now - self.last_poll > 1.0:
                if self._send_host(P.CMD_MANUAL_IN):
                    self.inflight = True
                    self.last_poll = now
            if self.last_input and now - self.last_input > 2.0:
                self.conn_text.set("输入回读超时")
            if self.analog_auto.get() and now - self.last_analog_poll >= 1.0:
                self._read_analog()
        self.root.after(100, self._poll)

    # -------------------------------------------------------------- 接收
    def _pump(self):
        while True:
            try:
                data = self.rxq.get_nowait()
            except queue.Empty:
                break
            for cmd, payload in self.parser.feed(data):
                self._on_host(cmd, payload)
        while True:
            try:
                line = self.logq.get_nowait()
            except queue.Empty:
                break
            self._log(line)
        while True:
            try:
                event, value = self.uiq.get_nowait()
            except queue.Empty:
                break
            self._on_ui_event(event, value)
        if not self.closing:
            self.root.after(30, self._pump)

    def _on_ui_event(self, event, value):
        if event == "connected":
            self.connected = True
            self.conn_text.set("BLE 已连接，正在进入人工核对…")
            self.conn_button.config(state="normal", text="断开并全停")
            self.address_entry.config(state="disabled")
            self._log("BLE 已连接：%s" % self.address.get())
            self._send_host(P.CMD_PING)
            self._send_host(P.CMD_MANUAL_MODE, b"\x01")
        elif event == "connect_error":
            if self.link is not None:
                try:
                    self.link.close()
                except Exception:
                    pass
            self.link = None
            self._set_disconnected_ui("连接失败")
            self._log(value)
            messagebox.showerror("连接失败", value)
        elif event == "link_error":
            self.conn_text.set("链路异常：%s" % value)
            self._log("链路异常，主板将在 5 秒无命令后自动全部关闭")

    def _on_host(self, cmd, payload):
        if cmd == P.RSP[P.CMD_PING] and len(payload) >= 4:
            version = "v%d.%d.%d" % (payload[0], payload[1], payload[2])
            self.version_text.set("固件：%s" % version)
            self._log("主板 %s，板型 0x%02X" % (version, payload[3]))
        elif cmd == P.RSP[P.CMD_MANUAL_MODE] and payload:
            self.manual_ready = bool(payload[0])
            self._set_io_enabled(self.manual_ready)
            if self.manual_ready:
                self.mode_text.set("人工核对模式（自动流程已冻结）")
                self.mode_label.config(foreground="#087f23")
                self.conn_text.set("人工核对已就绪")
                self._log("已进入人工核对；初始输出全部关闭")
                self._poll_now()
            else:
                self.mode_text.set("自动测试模式")
                self.mode_label.config(foreground="#555555")
                self._log("已退出人工核对")
        elif cmd == P.RSP[P.CMD_MANUAL_OUT] and len(payload) >= 3:
            if not payload[2]:
                self._log("输出命令被拒绝：ID=%d（可能尚未进入人工核对）" % payload[0])
        elif cmd == P.RSP[P.CMD_MANUAL_IN] and len(payload) >= 5:
            self.inflight = False
            self.last_input = time.monotonic()
            self.conn_text.set("人工核对已就绪")
            self.manual_ready = bool(payload[0])
            self._update_inputs(payload[1], payload[2], payload[3])
            self._update_outputs(payload[4])
            if not self.manual_ready:
                self.mode_text.set("人工模式已退出（可能断链超时）")
                self.mode_label.config(foreground="#b00020")
                self._set_io_enabled(False)
        elif cmd == P.RSP[P.CMD_VGUS_READ]:
            self._on_screen_read(payload)

    def _on_screen_read(self, payload):
        if not payload:
            self._log("屏读取无回帧")
            return
        matched = False
        for cmd, address, data in vgus_frames(payload):
            if cmd == 0x81 and address == 0x00 and data:
                self.screen_version_text.set("屏版本：V%X.%X" % (data[0] >> 4, data[0] & 0x0F))
                matched = True
            elif cmd == 0x81 and address == 0xF0 and len(data) == 3:
                self.screen_date_text.set("固件日期：20%02X-%02X-%02X" % tuple(data))
                matched = True
            elif cmd == 0x81 and address == 0x03 and len(data) == 2:
                page = int.from_bytes(data, "big")
                name = {0: "主页", 1: "测试明细", 2: "设置"}.get(page, "未知页")
                self.screen_page_text.set("当前页：%d（%s）" % (page, name))
                matched = True
            elif cmd == 0x81 and address == 0x05 and len(data) == 6:
                x = int.from_bytes(data[2:4], "big")
                y = int.from_bytes(data[4:6], "big")
                self.screen_coord_text.set(
                    "触摸坐标：标志=0x%02X 状态=0x%02X X=%d Y=%d" %
                    (data[0], data[1], x, y))
                matched = True
            elif cmd == 0x81 and address == 0x0B and len(data) == 1:
                enabled = data[0] != 0
                self.screen_touch_enable_text.set(
                    "触摸使能：0x%02X（%s）" % (data[0], "已启用" if enabled else "已关闭"))
                matched = True
            elif cmd == 0x81 and address == 0xF3 and len(data) == 4:
                file_id = int.from_bytes(data[:2], "big")
                error_code = int.from_bytes(data[2:], "big")
                errors = {
                    0x0001: "SPI 初始化异常", 0x0002: "系统参数异常",
                    0x0003: "Config 异常", 0x0004: "用户数据文件异常",
                    0x0005: "Wav 文件异常", 0x0006: "Mp3 文件异常",
                    0x0007: "AVI 文件异常", 0x0008: "0 号字库异常",
                    0x0009: "变量初始化文件异常", 0x000A: "UNICODE 字库异常",
                    0x000B: "ASCII 字库异常", 0x000C: "全角字库异常",
                    0x000D: "图标文件异常", 0x000E: "图片文件异常",
                    0x0010: "工程校验错误", 0x0011: "串口接收到异常指令",
                }
                if error_code == 0:
                    result = "未发现错误"
                else:
                    result = errors.get(error_code, "未定义错误")
                    if file_id:
                        result += "，文件/页面 ID=0x%04X" % file_id
                self.screen_selftest_text.set(
                    "系统自检：%s（%s）" % (data.hex(" ").upper(), result))
                matched = True
            elif cmd == 0x81 and address == 0x01 and data:
                self.screen_bl = data[0]
                self.screen_bl_text.set("背光：%d / 64" % data[0])
                matched = True
            elif cmd == 0x83 and address == 0x0100:
                raw = data.split(b"\xFF\xFF", 1)[0].rstrip(b"\x00 ")
                text = raw.decode("gbk", "replace") if raw else "（空）"
                self.analog_state_text.set("流程状态：%s" % text)
                matched = True
            elif cmd == 0x83 and address == 0x0140 and len(data) == 8:
                words = [int.from_bytes(data[i:i + 2], "big") for i in range(0, 8, 2)]
                for index, word in enumerate(words):
                    value = word / (100.0 if index == 0 else 1000.0)
                    self.analog_value_labels[index].config(
                        text=("%.2f V" if index == 0 else "%.3f V") % value,
                        bg="#e3f2fd", fg="#0d47a1")
                    self.analog_word_labels[index].config(text="字：%d" % word)
                matched = True
            elif cmd == 0x83 and address == 0x0160:
                raw = data.split(b"\xFF\xFF", 1)[0].rstrip(b"\x00 ")
                text = raw.decode("gbk", "replace") if raw else "（空）"
                self.screen_text_value.set("机型文本：%s" % text)
                matched = True
            elif cmd == 0x83 and address == 0x0200 and len(data) == 2:
                key = int.from_bytes(data, "big")
                name = {1: "启动", 2: "重测", 3: "停止", 4: "明细", 5: "返回",
                        0x10: "设置", 0x11: "背光+", 0x12: "背光-",
                        0x13: "屏蜂鸣", 0x14: "被测板蜂鸣"}.get(key, "未定义")
                self.screen_key_text.set("最后触摸键值：0x%04X（%s）" % (key, name))
                matched = True
        if matched:
            self._log("屏回读：%s" % payload.hex(" ").upper())
        else:
            self._log("未识别的屏回帧：%s" % payload.hex(" ").upper())

    def _update_outputs(self, bits):
        for oid, _name, _pin, bit, on_text, off_text in OUTPUTS:
            on = bool(bits & (1 << bit))
            self.output_labels[oid].config(
                text=on_text if on else off_text,
                bg="#c8e6c9" if on else "#e0e0e0",
                fg="#175c20" if on else "#444444",
            )

    def _update_inputs(self, key_bits, dut, dischg):
        for bit, _name, _pin in KEYS:
            pressed = bool(key_bits & (1 << bit))
            self.input_labels[bit].config(
                text="按下" if pressed else "松开",
                bg="#c8e6c9" if pressed else "#e0e0e0",
                fg="#175c20" if pressed else "#444444",
            )
        self._set_detect_label(self.dut_label, dut, "按下", "松开")
        self._set_detect_label(self.dischg_label, dischg, "排放", "关闭")

    @staticmethod
    def _set_detect_label(label, value, on_text, off_text):
        label.config(text=on_text if value else off_text,
                     bg="#c8e6c9" if value else "#e0e0e0",
                     fg="#175c20" if value else "#444444")

    def _log(self, message):
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + str(message) + "\n")
        self.log.see("end")


def main():
    root = tk.Tk()
    ManualIoApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
