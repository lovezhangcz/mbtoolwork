# -*- coding: utf-8 -*-
"""观察物理触摸引起的页面变化，结束后恢复主页。"""

import sys
import time

import protocols as P
import workflow as W
from ble_screen_debug import SyncRefBle
from ble_screen_interface_test import InterfaceTest, read_register, vgus_frames, write_register
from ble_upgrade_debug import DEFAULT_ADDRESS


class TouchWatch(InterfaceTest):
    def current_page(self):
        payload = self.flow.host.req(P.CMD_VGUS_READ, read_register(0x03, 2),
                                     timeout=0.6, retry=1)
        if payload is None:
            return None
        for cmd, address, data in vgus_frames(payload):
            if cmd == 0x81 and address == 0x03 and len(data) == 2:
                return int.from_bytes(data, "big")
        return None

    def watch(self, seconds=25):
        code = 1
        try:
            self.link = SyncRefBle(self.ref, self.address, self.on_data, self.log, chunk=20)
            self.flow = W.Flow(self.link, self.log)
            self.link.open()
            page = self.current_page()
            self.log("触摸观察开始，初始页=%s；请依次点：明细→返回→设置→返回" %
                     (str(page) if page is not None else "未知"))
            changes = []
            steps = (("明细", 1), ("返回", 0), ("设置", 2), ("返回", 0))
            for name, expected in steps:
                self.log("请在 5 秒内点一次“%s”，期间不轮询屏串口" % name)
                time.sleep(seconds / 4.0)
                new_page = self.current_page()
                self.log("“%s”后的页面：%s（期望 %d）" %
                         (name, str(new_page) if new_page is not None else "无回帧", expected))
                changes.append(new_page)
                page = new_page
            expected = [1, 0, 2, 0]
            code = 0 if changes == expected else 2
            self.log("物理触摸链路测试：%s" % ("通过" if code == 0 else "未完整通过"))
        except Exception as exc:
            self.log("流程异常：%s: %s" % (type(exc).__name__, exc))
        finally:
            if self.flow is not None:
                try:
                    self.raw(write_register(0x03, (0).to_bytes(2, "big")))
                    self.log("已发送恢复主页指令")
                except Exception as exc:
                    self.log("恢复主页失败：%s" % exc)
            if self.link is not None:
                self.link.close()
            self.log("日志文件：%s" % self.log_path)
            self.log_fp.close()
        return code


if __name__ == "__main__":
    address = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ADDRESS
    sys.exit(TouchWatch(address).watch())
