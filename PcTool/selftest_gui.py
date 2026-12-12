# -*- coding: utf-8 -*-
"""GUI 冒烟测试：建窗口、切页、销毁，不进入 mainloop。"""
import tkinter as tk
import pctool

r = tk.Tk()
a = pctool.App(r)
r.update()
for mode in ('串口', 'BLE'):
    a.mode.set(mode)
    a._switch_mode()
    r.update()
a.mode.set('串口')
a._switch_mode()
a._log('冒烟测试日志')
a._send_host(pctool.P.CMD_PING) if (a.link and a.link.is_open) else None
r.update()
r.destroy()
print('GUI SMOKE OK')