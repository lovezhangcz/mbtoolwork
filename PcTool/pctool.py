# -*- coding: utf-8 -*-
"""
pctool.py —— 滑板车治具上位机（BLE / 串口）
==================================================
功能：
  1) 主板固件升级（IAP）：APP 收到 0x05 后复位进 boot，再用 AA55 帧下发
  2) 在线调试：PING / INFO（元数据）/ STATUS / 屏寄存器直发
  3) 屏透传：进入后 UART4 <-> USART3 直通，可给屏做指令调试或固件下载

运行：python pctool.py
依赖：pyserial、bleak、pycryptodome（见 requirements.txt）
"""

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import protocols as P
import link as L
import screen as S
import workflow as W

DEFAULT_SVC = '0000FFE0-0000-1000-8000-00805F9B34FB'
DEFAULT_TX = '0000FFE1-0000-1000-8000-00805F9B34FB'
DEFAULT_RX = '0000FFE1-0000-1000-8000-00805F9B34FB'


class App(object):
    def __init__(self, root):
        self.root = root
        root.title('治具上位机 PcTool v1.0（BLE / 串口）')
        root.geometry('960x760')

        self.link = None
        self.rxq = queue.Queue()
        self.logq = queue.Queue()
        self.iap = None
        self.host_parser = P.HostParser()
        self.bridge_active = False
        self.mirror = None
        self.prog = 0
        self.ble_map = {}
        self.scr = None
        self.flow = None
        self.scr_files = []
        self.fw_path = tk.StringVar()
        self.encrypt_var = tk.BooleanVar(value=True)
        self.bridge_baud = tk.StringVar(value='115200')
        self.scr_baud = tk.StringVar(value='115200')
        self.scr_mode = tk.StringVar(value='CRC16')
        self.scr_crc = tk.BooleanVar(value=False)
        self.flow_do_app = tk.BooleanVar(value=True)
        self.flow_do_scr = tk.BooleanVar(value=True)
        self.flow_expect = tk.StringVar()

        self._build_ui()
        self.root.after(30, self._pump)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill='x')

        self.mode = tk.StringVar(value='串口')
        ttk.Label(top, text='链路').pack(side='left')
        cb = ttk.Combobox(top, textvariable=self.mode, values=['串口', 'BLE'],
                          width=6, state='readonly')
        cb.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self._switch_mode())

        self.port_var = tk.StringVar()
        self.port_cb = ttk.Combobox(top, textvariable=self.port_var, width=24)
        self.port_cb.pack(side='left', padx=4)
        self.btn_refresh = ttk.Button(top, text='刷新', width=6, command=self._on_refresh)
        self.btn_refresh.pack(side='left')

        self.baud_var = tk.StringVar(value='115200')
        ttk.Label(top, text='波特率').pack(side='left', padx=(10, 2))
        ttk.Combobox(top, textvariable=self.baud_var, width=8,
                     values=['115200', '460800', '921600']).pack(side='left')

        self.btn_conn = ttk.Button(top, text='连接', width=8, command=self._toggle_conn)
        self.btn_conn.pack(side='left', padx=8)
        self.state = ttk.Label(top, text='未连接', foreground='#c00000')
        self.state.pack(side='left')

        nb = ttk.Notebook(self.root)
        nb.pack(fill='both', expand=True, padx=6, pady=4)

        nb.add(self._tab_flow(nb), text='一键闭环')
        nb.add(self._tab_upgrade(nb), text='主板升级(IAP)')
        nb.add(self._tab_debug(nb), text='在线调试')
        nb.add(self._tab_screen(nb), text='屏下载(VTc)')
        nb.add(self._tab_bridge(nb), text='屏透传')

        bottom = ttk.Frame(self.root, padding=4)
        bottom.pack(fill='both', expand=False)
        bar = ttk.Frame(bottom)
        bar.pack(fill='x')
        ttk.Label(bar, text='日志').pack(side='left')
        ttk.Button(bar, text='清空', width=6, command=self._clear_log).pack(side='right')
        ttk.Button(bar, text='保存', width=6, command=self._save_log).pack(side='right', padx=4)
        self.log = tk.Text(bottom, height=12, wrap='none')
        self.log.pack(fill='both', expand=True)

        self._refresh_ports()
        self._switch_mode()

    def _tab_flow(self, parent):
        """一键闭环：主板升级 -> 自检 -> 屏下载 -> 屏自检 -> 退出透传。"""
        f = ttk.Frame(parent, padding=10)

        r1 = ttk.Frame(f); r1.pack(fill='x', pady=2)
        self.flow_do_app_cb = ttk.Checkbutton(
            r1, text='① 烧主板固件', variable=self.flow_do_app)
        self.flow_do_app_cb.pack(side='left')
        ttk.Entry(r1, textvariable=self.fw_path, width=64).pack(side='left', padx=4)
        ttk.Button(r1, text='选择…', width=8,
                   command=self._pick_fw).pack(side='left')

        r2 = ttk.Frame(f); r2.pack(fill='x', pady=2)
        self.flow_do_scr_cb = ttk.Checkbutton(
            r2, text='③ 烧屏工程', variable=self.flow_do_scr)
        self.flow_do_scr_cb.pack(side='left')
        ttk.Label(r2, text='（文件列表用「屏下载(VTc)」页签里添加的）').pack(side='left', padx=4)
        self.flow_scr_lbl = ttk.Label(r2, text='0 个文件', foreground='#666')
        self.flow_scr_lbl.pack(side='left')

        r3 = ttk.Frame(f); r3.pack(fill='x', pady=6)
        ttk.Label(r3, text='期望版本').pack(side='left')
        ttk.Entry(r3, textvariable=self.flow_expect, width=12).pack(side='left', padx=4)
        ttk.Label(r3, text='如 v1.0.1（留空=不校验）').pack(side='left', padx=(0, 14))
        ttk.Label(r3, text='AES 加密').pack(side='left')
        ttk.Checkbutton(r3, variable=self.encrypt_var,
                        text='勾').pack(side='left', padx=(2, 14))
        ttk.Label(r3, text='屏波特率').pack(side='left')
        ttk.Combobox(r3, textvariable=self.scr_baud, width=8, state='readonly',
                     values=['57600', '115200', '460800', '576000', '921600']).pack(side='left', padx=4)

        r4 = ttk.Frame(f); r4.pack(fill='x', pady=6)
        ttk.Button(r4, text='开始一键闭环', width=16,
                   command=self._flow_start).pack(side='left')
        ttk.Button(r4, text='只做主板自检', width=12,
                   command=self._flow_ping).pack(side='left', padx=6)
        ttk.Button(r4, text='中止', width=8,
                   command=self._flow_stop).pack(side='left')

        self.fpb = ttk.Progressbar(f, maximum=100)
        self.fpb.pack(fill='x', pady=8)
        self.flow_state = ttk.Label(f, text='待机', foreground='#444')
        self.flow_state.pack(anchor='w')

        ttk.Label(f, justify='left', foreground='#444',
                  text=('闭环顺序：\n'
                        '  ① HOST 0x05 让 APP 复位进 boot → AA55 帧下发固件 → 0x42 结论\n'
                        '  ② 等 2.5s 后 PING(0x81) 读真实版本 + INFO(0x86) 校 7 字元数据\n'
                        '  ③ HOST 0x02 进透传（屏侧切下载波特率）→ 850501 握手 → 逐文件下载 → 850506\n'
                        '  ④ 透传中直发 VGUS「A5 5A 03 81 00 01」读屏版本\n'
                        '  ⑤ HOST 0x03 退出透传 → STATUS 复核 → 再 PING 一次确认板子还活着\n'
                        '任一步失败即停并在日志里标明卡在哪一步。')).pack(anchor='w', pady=8)
        return f

    def _tab_upgrade(self, parent):
        f = ttk.Frame(parent, padding=10)
        r1 = ttk.Frame(f); r1.pack(fill='x', pady=4)
        ttk.Label(r1, text='固件').pack(side='left')
        ttk.Entry(r1, textvariable=self.fw_path, width=70).pack(side='left', padx=4)
        ttk.Button(r1, text='选择…', width=8, command=self._pick_fw).pack(side='left')

        r2 = ttk.Frame(f); r2.pack(fill='x', pady=4)
        ttk.Checkbutton(r2, text='AES-256-CBC 加密后下发（固件为明文时才勾）',
                        variable=self.encrypt_var).pack(side='left')

        r3 = ttk.Frame(f); r3.pack(fill='x', pady=8)
        ttk.Button(r3, text='读元数据', width=12, command=self._read_info).pack(side='left')
        ttk.Button(r3, text='进入升级并下载', width=16,
                   command=self._do_upgrade).pack(side='left', padx=8)

        self.pb = ttk.Progressbar(f, maximum=100)
        self.pb.pack(fill='x', pady=8)

        txt = ('流程：点“进入升级并下载”→ 下位机收到 0x05 后写 Program_Mark 并复位\n'
               '     → boot 在 UART4 等 AA55 帧 → 本工具按 27 块/包下发 → 校验通过后自动跳 APP\n'
               '注意：① 升级过程中不要断电；② bin 由 Keil 的 fromelf 自动生成在 project/obj/\n'
               '     ③ 若固件已由 bin2bt 加密，则取消勾选 AES')
        ttk.Label(f, text=txt, justify='left', foreground='#444').pack(anchor='w', pady=10)
        return f

    def _tab_debug(self, parent):
        f = ttk.Frame(parent, padding=10)
        r1 = ttk.Frame(f); r1.pack(fill='x', pady=4)
        for t, c in [('PING', P.CMD_PING), ('元数据', P.CMD_INFO),
                     ('透传状态', P.CMD_STATUS)]:
            ttk.Button(r1, text=t, width=10,
                       command=lambda cc=c: self._send_host(cc)).pack(side='left', padx=3)

        r2 = ttk.Frame(f); r2.pack(fill='x', pady=6)
        ttk.Label(r2, text='直发 VGUS（HEX）').pack(side='left')
        self.vgus_var = tk.StringVar(value='A5 5A 03 81 00 01')
        ttk.Entry(r2, textvariable=self.vgus_var, width=52).pack(side='left', padx=4)
        ttk.Button(r2, text='发送', width=8,
                   command=self._send_vgus).pack(side='left')
        ttk.Button(r2, text='发送并回读', width=11,
                   command=self._send_vgus_read).pack(side='left', padx=4)

        r3 = ttk.Frame(f); r3.pack(fill='x', pady=6)
        ttk.Label(r3, text='任意 HOST 帧（HEX，含帧头）').pack(side='left')
        self.raw_var = tk.StringVar()
        ttk.Entry(r3, textvariable=self.raw_var, width=52).pack(side='left', padx=4)
        ttk.Button(r3, text='发送', width=8, command=self._send_raw).pack(side='left')

        ttk.Label(f, justify='left', foreground='#444',
                  text=('常用 VGUS：\n'
                        '  读固件版本  A5 5A 03 81 00 01\n'
                        '  背光 0x40   A5 5A 03 80 01 40\n'
                        '  切页 0      A5 5A 04 80 03 00 00\n'
                        '  读变量 0x100 A5 5A 05 83 01 00 01\n'
                        '（0x81/0x83 的应答会打印在日志里）')).pack(anchor='w', pady=10)
        return f

    def _tab_screen(self, parent):
        """VTc 串口屏在线下载（850501~850506），走 MCU 透传。"""
        f = ttk.Frame(parent, padding=10)

        r1 = ttk.Frame(f); r1.pack(fill='x')
        ttk.Label(r1, text='待下载文件（VTc_ProjectXXX.bin / VTc_Firmware.bin / 数字.RIMG）').pack(side='left')
        ttk.Button(r1, text='移除', width=8, command=self._scr_del).pack(side='right')
        ttk.Button(r1, text='添加', width=8, command=self._scr_add).pack(side='right', padx=4)

        self.scr_list = tk.Listbox(f, height=5)
        self.scr_list.pack(fill='x', pady=4)

        r2 = ttk.Frame(f); r2.pack(fill='x', pady=4)
        ttk.Label(r2, text='下载波特率').pack(side='left')
        ttk.Combobox(r2, textvariable=self.scr_baud, width=8, state='readonly',
                     values=['57600', '115200', '460800', '576000', '921600']).pack(side='left', padx=4)
        ttk.Label(r2, text='单包校验').pack(side='left', padx=(10, 2))
        ttk.Combobox(r2, textvariable=self.scr_mode, width=7, state='readonly',
                     values=['CRC16', 'SUM']).pack(side='left')
        ttk.Checkbutton(r2, text='屏参启用 CRC（当前 RC=00 不勾）',
                        variable=self.scr_crc).pack(side='left', padx=10)

        r3 = ttk.Frame(f); r3.pack(fill='x', pady=6)
        ttk.Button(r3, text='开始下载', width=12,
                   command=self._scr_start).pack(side='left')
        ttk.Button(r3, text='查容量', width=10,
                   command=lambda: self._scr_cmd('cap')).pack(side='left', padx=5)
        ttk.Button(r3, text='清空追加', width=10,
                   command=lambda: self._scr_cmd('clear')).pack(side='left')
        ttk.Button(r3, text='结束并重启屏', width=14,
                   command=lambda: self._scr_cmd('end')).pack(side='left', padx=5)
        ttk.Button(r3, text='退出透传', width=10,
                   command=self._scr_stop).pack(side='left')

        self.spb = ttk.Progressbar(f, maximum=100)
        self.spb.pack(fill='x', pady=8)

        ttk.Label(f, justify='left', foreground='#444',
                  text=('流程：本工具先发 HOST 0x02 让 MCU 进入透传并把 USART3 切到下载波特率，\n'
                        '      再按 8505 协议自己做发送端（每包 2048+2 字节，逐包等 C5）。\n'
                        '文件必须放在屏工程根目录的 VT_SET_VTc 下（VTc_ProjectXXX.bin），\n'
                        '追加文件需先用位图转换工具转成数字编号的 .RIMG。\n'
                        '整工程下载会清空之前的追加文件；屏固件需 ≥20241015 才支持 850506。')).pack(anchor='w', pady=6)
        return f

    def _tab_bridge(self, parent):
        f = ttk.Frame(parent, padding=10)
        r1 = ttk.Frame(f); r1.pack(fill='x', pady=4)
        ttk.Label(r1, text='屏侧波特率').pack(side='left')
        ttk.Combobox(r1, textvariable=self.bridge_baud, width=8,
                     values=['57600', '115200', '460800', '576000', '921600'],
                     state='readonly').pack(side='left', padx=4)
        self.btn_bridge = ttk.Button(r1, text='进入透传', width=12,
                                     command=self._toggle_bridge)
        self.btn_bridge.pack(side='left', padx=8)

        r2 = ttk.Frame(f); r2.pack(fill='x', pady=6)
        ttk.Label(r2, text='发送（HEX 或 ASCII）').pack(side='left')
        self.br_var = tk.StringVar()
        ttk.Entry(r2, textvariable=self.br_var, width=56).pack(side='left', padx=4)
        self.br_hex = tk.BooleanVar(value=True)
        ttk.Checkbutton(r2, text='HEX', variable=self.br_hex).pack(side='left')
        ttk.Button(r2, text='发送', width=8, command=self._bridge_send).pack(side='left', padx=4)

        r3 = ttk.Frame(f); r3.pack(fill='x', pady=6)
        self.br_mirror = tk.BooleanVar(value=False)
        self.mirror_port = tk.StringVar()
        ttk.Checkbutton(r3, text='同时桥接到本地串口（给中显官方工具用）',
                        variable=self.br_mirror).pack(side='left')
        self.mirror_cb = ttk.Combobox(r3, textvariable=self.mirror_port, width=10)
        self.mirror_cb.pack(side='left', padx=6)
        ttk.Button(r3, text='刷新', width=6,
                   command=self._refresh_mirror).pack(side='left')

        ttk.Label(f, justify='left', foreground='#444',
                  text=('退出透传：点按钮 / 发 AA 55 AA 55 45 58 / 30s 无数据自动退出。\n'
                        '退出后 MCU 会把主页所有字段重新刷一遍。\n'
                        '做屏升级时：勾选“桥接到本地串口”，选中 com0com 的一端，\n'
                        '官方“串口调试工具2”选另一端即可，协议由厂家工具负责。')).pack(anchor='w', pady=10)
        return f

    # ------------------------------------------------------------------
    # 链路
    # ------------------------------------------------------------------
    def _switch_mode(self):
        if self.mode.get() == '串口':
            self.btn_refresh.pack(side='left')
            self.btn_refresh.config(text='刷新')
            self.port_cb.config(width=12)
            self._refresh_ports()
        else:
            self.btn_refresh.pack(side='left')
            self.btn_refresh.config(text='扫描')
            self.port_cb.config(width=30)
            self.port_var.set('')
            self.port_cb['values'] = []

    def _on_refresh(self):
        if self.mode.get() == '串口':
            self._refresh_ports()
        else:
            self._scan_ble()

    def _scan_ble(self):
        self._log('扫描 BLE（6s）…')
        try:
            devs = L.BleLink.scan(timeout=6.0)
        except Exception as e:
            messagebox.showerror('扫描失败', str(e))
            return
        self.ble_map = {}
        names = []
        for nm, addr, rssi in devs:
            disp = '%s [%s]' % (nm or '(无名)', addr)
            self.ble_map[disp] = addr
            names.append(disp)
        self.port_cb['values'] = names
        if names:
            self.port_var.set(names[0])
        self._log('发现 %d 个设备' % len(names))

    def _refresh_ports(self):
        ports = L.list_com_ports()
        self.port_cb['values'] = ports
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])

    def _refresh_mirror(self):
        self.mirror_cb['values'] = L.list_com_ports()

    def _toggle_conn(self):
        if self.link and self.link.is_open:
            self._close_link()
            return
        try:
            if self.mode.get() == '串口':
                port = self.port_var.get().strip()
                if not port:
                    messagebox.showwarning('提示', '先选串口号')
                    return
                lk = L.SerialLink(port, int(self.baud_var.get()), self._on_data)
                lk.open()
            else:
                disp = self.port_var.get().strip()
                addr = self.ble_map.get(disp, disp.split('[')[-1].rstrip(']')) if disp else ''
                if not addr:
                    messagebox.showwarning('提示', '先扫描并选中一个 BLE 设备')
                    return
                lk = L.BleLink(addr, self._on_data,
                               DEFAULT_SVC, DEFAULT_TX, DEFAULT_RX)
                lk.open()
            self.link = lk
            self.btn_conn.config(text='断开')
            self.state.config(text='已连接', foreground='#008000')
            extra = ''
            if self.mode.get() == 'BLE':
                extra = '（BLE 分片 %dB）' % getattr(lk, 'chunk', 20)
            self._log('已连接：%s%s' % (self.port_var.get(), extra))
        except Exception as e:
            messagebox.showerror('连接失败', str(e))

    def _close_link(self):
        try:
            self.link.close()
        except Exception:
            pass
        self.link = None
        self.btn_conn.config(text='连接')
        self.state.config(text='未连接', foreground='#c00000')
        self.bridge_active = False
        self.btn_bridge.config(text='进入透传')
        self._log('已断开')

    def _on_data(self, data):
        self.rxq.put(data)

    # ------------------------------------------------------------------
    # 收数据
    # ------------------------------------------------------------------
    def _pump(self):
        while True:
            try:
                data = self.rxq.get_nowait()
            except queue.Empty:
                break
            if self.flow is not None:
                self.flow.feed(data)
                continue
            if self.iap is not None:
                self.iap.feed(data)
                continue
            if self.scr is not None:
                self.scr.feed(data)
                continue
            if self.bridge_active:
                self._log('<- ' + data.hex(' ').upper())
                if self.mirror and self.mirror.is_open:
                    try:
                        self.mirror.write(data)
                    except Exception:
                        pass
                continue
            for cmd, payload in self.host_parser.feed(data):
                self._on_host_frame(cmd, payload)

        while True:
            try:
                line = self.logq.get_nowait()
            except queue.Empty:
                break
            self._log(line)

        if self.pb['value'] != self.prog:
            self.pb.config(value=self.prog)
        if self.spb['value'] != self.prog:
            self.spb.config(value=self.prog)
        if self.fpb['value'] != self.prog:
            self.fpb.config(value=self.prog)

        self.root.after(30, self._pump)

    def _on_host_frame(self, cmd, payload):
        if cmd == 0x81:
            tag = '治具板' if len(payload) > 3 and payload[3] == 0x4A else \
                  ('板型0x%02X' % payload[3] if len(payload) > 3 else '旧固件')
            self._log('[PING] 固件 v%d.%d.%d  %s'
                      % (payload[0], payload[1], payload[2], tag))
        elif cmd == 0x84:
            self.bridge_active = bool(payload[0])
            self._log('[STATUS] 透传=%d 波特率码=%d 发%dB 收%dB' %
                      (payload[0], payload[1],
                       int.from_bytes(payload[2:6], 'little'),
                       int.from_bytes(payload[6:10], 'little')))
        elif cmd == 0x85:
            self._log('[UPGRADE] 应答 ok=%d' % payload[0])
        elif cmd == 0x86:
            addr = int.from_bytes(payload[0:4], 'little')
            words = [int.from_bytes(payload[4 + i * 4:8 + i * 4], 'little') for i in range(7)]
            self._log('[INFO] APP=0x%08X 末尾指针=0x%08X Mark=0x%08X 校验=0x%08X/len=%d/%d '
                      'SIGN=0x%08X END=0x%08X'
                      % (addr, words[0], words[1], words[2], words[3], words[4],
                         words[5], words[6]))
        elif cmd == 0x82:
            self.bridge_active = True
            self.btn_bridge.config(text='退出透传')
            self._log('[BRIDGE] 已进入透传，屏侧波特率码=%d' % payload[1])
        elif cmd == 0x91:
            if not payload:
                self._log('[屏回读] 无应答（屏未接/波特率不符/帧头错）')
            else:
                txt = ''.join(chr(c) if 32 <= c < 127 else '.' for c in payload)
                self._log('[屏回读] %s   |%s|'
                          % (payload.hex(' ').upper(), txt))
        elif cmd == 0x83:
            self.bridge_active = False
            self.btn_bridge.config(text='进入透传')
            self._log('[BRIDGE] 已退出透传')
        else:
            self._log('<- %02X: %s' % (cmd, payload.hex(' ').upper()))

    # ------------------------------------------------------------------
    # 命令
    # ------------------------------------------------------------------
    def _send_bytes(self, b):
        if not (self.link and self.link.is_open):
            messagebox.showwarning('提示', '先连接链路')
            return False
        try:
            self.link.send(b)
            return True
        except Exception as e:
            self._log('!! 发送失败 %s' % e)
            return False

    def _send_host(self, cmd, data=b''):
        if self._send_bytes(P.host_frame(cmd, data)):
            self._log('-> %02X %s' % (cmd, data.hex(' ').upper()))

    def _read_info(self):
        self._send_host(P.CMD_INFO)

    def _send_vgus(self):
        try:
            self._send_host(P.CMD_VGUS_RAW, bytes.fromhex(self.vgus_var.get().replace(' ', '')))
        except ValueError:
            messagebox.showerror('格式错误', 'HEX 格式不对')

    def _send_vgus_read(self):
        """0x11：发一条 VGUS 并让 MCU 把屏的应答带回来（不用进透传）。"""
        try:
            b = bytes.fromhex(self.vgus_var.get().replace(' ', ''))
        except ValueError:
            messagebox.showerror('格式错误', 'HEX 格式不对')
            return
        if self._send_bytes(P.host_frame(P.CMD_VGUS_READ, b)):
            self._log('-> 0x11 %s（等屏应答）' % b.hex(' ').upper())

    def _send_raw(self):
        try:
            self._send_bytes(bytes.fromhex(self.raw_var.get().replace(' ', '')))
        except ValueError:
            messagebox.showerror('格式错误', 'HEX 格式不对')

    def _toggle_bridge(self):
        if self.bridge_active:
            self._bridge_exit()
            self._close_mirror()
            return
        code = {'57600': 1, '115200': 2, '460800': 3,
                '576000': 4, '921600': 5}[self.bridge_baud.get()]
        self._send_host(P.CMD_BRIDGE, bytes([code]))
        self._open_mirror()

    def _bridge_exit(self):
        """透传态下 MCU 只认 6 字节退出序列（不解析 HOST 帧）。"""
        time.sleep(0.08)  # 新固件要求退出序列前有 50ms 空闲
        self._send_bytes(b'\xAA\x55\xAA\x55\x45\x58')
        self._log('-> AA 55 AA 55 45 58（退出透传序列）')
        time.sleep(0.3)
        self._send_host(P.CMD_STATUS)

    def _bridge_send(self):
        s = self.br_var.get()
        if not s:
            return
        try:
            data = bytes.fromhex(s.replace(' ', '')) if self.br_hex.get() else s.encode('gbk')
        except ValueError:
            messagebox.showerror('格式错误', 'HEX 格式不对')
            return
        if self._send_bytes(data):
            self._log('-> ' + data.hex(' ').upper())
            if self.mirror and self.mirror.is_open:
                try:
                    self.mirror.write(data)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # 屏下载（VTc 8505 协议，走 MCU 透传）
    # ------------------------------------------------------------------
    def _scr_add(self):
        ps = filedialog.askopenfilenames(
            title='选择屏下载文件',
            filetypes=[('屏文件', '*.bin;*.RIMG'), ('所有文件', '*.*')])
        for p in ps:
            ok, kind = S.valid_filename(p)
            if not ok:
                self._log('跳过 %s：%s' % (os.path.basename(p), kind))
                continue
            if p in self.scr_files:
                continue
            self.scr_files.append(p)
            self.scr_list.insert('end', '%s   [%s]' % (os.path.basename(p), kind))
        self._scr_sync()

    def _scr_sync(self):
        try:
            self.flow_scr_lbl.config(text='%d 个文件' % len(self.scr_files))
        except Exception:
            pass

    def _scr_del(self):
        for i in reversed(list(self.scr_list.curselection())):
            self.scr_list.delete(i)
            del self.scr_files[i]
        self._scr_sync()

    def _scr_baud_code(self):
        return {'57600': 1, '115200': 2, '460800': 3,
                '576000': 4, '921600': 5}[self.scr_baud.get()]

    def _enter_bridge(self):
        """让 MCU 进透传并把 USART3 切到下载波特率，再建屏会话并握手。"""
        if not (self.link and self.link.is_open):
            self._log_q('!! 先连接链路')
            return None
        code = self._scr_baud_code()
        self.link.send(P.host_frame(P.CMD_BRIDGE, bytes([code])))
        time.sleep(0.5)
        sess = S.ScreenSession(self.link.send, self._log_q,
                               crc_on=self.scr_crc.get())
        self.scr = sess
        if not sess.handshake(code):
            self.scr = None
            return None
        return sess

    def _scr_start(self):
        if not self.scr_files:
            messagebox.showwarning('提示', '先添加要下载的文件')
            return
        if not messagebox.askokcancel('确认', '将把以下文件下载到串口屏：\n%s\n\n'
                                             '过程中不要断电，屏会自己显示下载进度。' %
                                             '\n'.join(os.path.basename(p) for p in self.scr_files)):
            return
        self.prog = 0
        threading.Thread(target=self._scr_worker, args=('dl',), daemon=True).start()

    def _scr_cmd(self, what):
        threading.Thread(target=self._scr_worker, args=(what,), daemon=True).start()

    def _scr_stop(self):
        self.scr = None
        self._bridge_exit()

    def _scr_worker(self, what):
        try:
            sess = self.scr or self._enter_bridge()
            if sess is None:
                return
            mode = 1 if self.scr_mode.get() == 'CRC16' else 0
            if what == 'cap':
                sess.query_capacity()
            elif what == 'clear':
                sess.clear_appendix()
            elif what == 'end':
                sess.finish()
            else:
                for p in list(self.scr_files):
                    if not sess.download(p, progress=self._set_prog, mode=mode):
                        self._log_q('== 下载中断 ==')
                        return
                self._log_q('== 全部文件下载完成 ==')
                sess.finish()
                # 屏收 850506 后立即重启（回 115200），MCU 若还停在 460800 会漏数据，
                # 所以下载完立刻退出透传，让 MCU 恢复默认波特率并重刷主页
                time.sleep(1.5)
                self.scr = None
                self._bridge_exit()
                self._log_q('已自动退出透传（屏重启后即恢复 115200）')
        except Exception as e:
            self._log_q('!! 屏下载异常：%s' % e)

    # ------------------------------------------------------------------
    # 一键闭环
    # ------------------------------------------------------------------
    def _flow_check_link(self):
        if not (self.link and self.link.is_open):
            messagebox.showwarning('提示', '先在顶部连接串口或 BLE')
            return False
        return True

    def _flow_start(self):
        if not self._flow_check_link():
            return
        fw = self.fw_path.get().strip()
        do_app = self.flow_do_app.get()
        do_scr = self.flow_do_scr.get()
        if do_app and not (fw and os.path.exists(fw)):
            messagebox.showwarning('提示', '勾了主板升级就必须选一个 .bin/.hex')
            return
        if do_scr and not self.scr_files:
            messagebox.showwarning('提示', '勾了屏下载就必须先到「屏下载(VTc)」页签添加文件')
            return
        msg = '即将执行：\n'
        if do_app:
            msg += '① 主板固件：%s\n' % os.path.basename(fw)
        else:
            msg += '① 主板升级：跳过\n'
        if do_scr:
            msg += '③ 屏工程：%s\n' % '、'.join(os.path.basename(p) for p in self.scr_files)
        else:
            msg += '③ 屏下载：跳过\n'
        msg += '\n过程中不要断电。继续？'
        if not messagebox.askokcancel('一键闭环', msg):
            return
        self.prog = 0
        self.flow_state.config(text='运行中…', foreground='#0a5')
        threading.Thread(target=self._flow_worker,
                         args=(fw if do_app else None,
                               list(self.scr_files) if do_scr else None),
                         daemon=True).start()

    def _flow_worker(self, fw, scr_files):
        try:
            self._log_q('===== 一键闭环开始 =====')
            fl = W.Flow(self.link, self._log_q, self._set_prog)
            self.flow = fl
            rep = fl.run(fw_path=fw, screen_files=scr_files,
                         encrypt=self.encrypt_var.get(),
                         baud_code=self._scr_baud_code(),
                         crc_on=self.scr_crc.get(),
                         expect_ver=self.flow_expect.get().strip() or None)
            if rep.get('closed'):
                self.flow_state.config(text='闭环通过  %s' % rep.get('app_ver', ''),
                                       foreground='#0a5')
            else:
                self.flow_state.config(text='未通过（看日志定位到第几步）',
                                       foreground='#c00000')
        except Exception as e:
            self._log_q('!! 闭环异常：%s' % e)
            self.flow_state.config(text='异常', foreground='#c00000')
        finally:
            self.flow = None
            self.bridge_active = False

    def _flow_ping(self):
        if not self._flow_check_link():
            return
        threading.Thread(target=self._flow_ping_worker, daemon=True).start()

    def _flow_ping_worker(self):
        try:
            fl = W.Flow(self.link, self._log_q)
            self.flow = fl
            fl.step_verify_app(self.flow_expect.get().strip() or None)
        except Exception as e:
            self._log_q('!! 自检异常：%s' % e)
        finally:
            self.flow = None

    def _flow_stop(self):
        self.flow = None
        self._log('已中止闭环（当前正在跑的一步会自然超时退出）')

    # ------------------------------------------------------------------
    # 本地串口镜像（给厂家工具用）
    # ------------------------------------------------------------------
    def _open_mirror(self):
        self.mirror = None
        if not self.br_mirror.get():
            return
        port = self.mirror_port.get().strip()
        if not port:
            return
        try:
            import serial
            self.mirror = serial.Serial(port, int(self.bridge_baud.get()), timeout=0)
            threading.Thread(target=self._mirror_reader, daemon=True).start()
            self._log('本地镜像已打开 %s' % port)
        except Exception as e:
            self._log('!! 镜像串口打不开：%s' % e)

    def _mirror_reader(self):
        while self.mirror and self.mirror.is_open:
            try:
                n = self.mirror.in_waiting
                if n:
                    d = self.mirror.read(n)
                    if self.link and self.link.is_open:
                        self.link.send(d)
                else:
                    time.sleep(0.01)
            except Exception:
                break

    def _close_mirror(self):
        try:
            if getattr(self, 'mirror', None):
                self.mirror.close()
        except Exception:
            pass
        self.mirror = None

    # ------------------------------------------------------------------
    # 升级
    # ------------------------------------------------------------------
    def _pick_fw(self):
        p = filedialog.askopenfilename(
            title='选择固件',
            filetypes=[('固件', '*.bin;*.hex'), ('所有文件', '*.*')])
        if p:
            self.fw_path.set(p)

    def _do_upgrade(self):
        path = self.fw_path.get().strip()
        if not path or not os.path.exists(path):
            messagebox.showwarning('提示', '先选一个 .bin 或 .hex')
            return
        if not (self.link and self.link.is_open):
            messagebox.showwarning('提示', '先连接链路')
            return
        if not messagebox.askokcancel('确认', '将把板子重启进 boot 并覆盖 APP 区。\n'
                                             '升级中断电会导致固件不完整。继续？'):
            return
        threading.Thread(target=self._upgrade_worker, args=(path,), daemon=True).start()

    def _upgrade_worker(self, path):
        try:
            self.prog = 0
            data, base = P.load_firmware(path)
            if len(data) > P.JIG_APP_MAX:
                self._log('!! 固件 %d 字节超过 APP 区上限 %d' % (len(data), P.JIG_APP_MAX))
                return
            stream, blocks = P.prepare_firmware(data, self.encrypt_var.get())
            self._log('固件 %d 字节 -> 对齐后 %d 字节' % (len(data), len(stream)))

            # 1) 让 APP 复位进 boot
            self._log('请求进入升级模式…')
            self._send_bytes(P.host_frame(P.CMD_UPGRADE))
            time.sleep(2.0)

            # 2) IAP
            sess = P.IapSession(self._send_bytes_raw, self._log_q, blocks=27,
                                on_progress=self._set_prog)
            self.iap = sess
            try:
                ok = sess.run(stream, blocks)
            finally:
                self.iap = None

            if ok:
                self._log('== 升级完成，板子将自动跳转到新固件 ==')
            else:
                self._log('== 升级失败 ==')
        except Exception as e:
            self._log('!! 异常：%s' % e)

    def _send_bytes_raw(self, b):
        self.link.send(b)

    def _set_prog(self, pct):
        self.prog = int(pct)

    # ------------------------------------------------------------------
    # 日志
    # ------------------------------------------------------------------
    def _log(self, s):
        self.log.insert('end', time.strftime('[%H:%M:%S] ') + str(s) + '\n')
        self.log.see('end')

    def _log_q(self, s):
        """线程安全日志（升级线程调用）。"""
        self.logq.put(s)

    def _clear_log(self):
        self.log.delete('1.0', 'end')

    def _save_log(self):
        p = filedialog.asksaveasfilename(defaultextension='.txt',
                                         filetypes=[('文本', '*.txt')])
        if p:
            open(p, 'w', encoding='utf-8').write(self.log.get('1.0', 'end'))


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()