# -*- coding: utf-8 -*-
"""治具主板 BLE 大包升级闭环调试。

复用 ref_pcsoft/ble_serial_bridge.py 中已验证的 BLE 连接、AES 和 IAP 实现，
自动执行：APP 检查 -> 固定包跳 Boot -> 大包下载 -> 回 APP 校验。

示例（在 PcTool 目录）：
    python ble_upgrade_debug.py --address D7:BE:84:86:3C:86
    python ble_upgrade_debug.py --cycles 3
    python ble_upgrade_debug.py --verify-only

默认升级 project/obj/singlewheel_spi.bin（明文，自动 AES-256-CBC 加密）。
若输入文件已经加密，使用 --encrypted；此时无法做明文元数据预检查。
"""

import argparse
import asyncio
import datetime
import importlib.util
import json
import queue
import sys
import time
from pathlib import Path

import protocols as P


APP_ADDR = 0x08002800
META_ADDR = 0x08004800
APP_SIGN = 0x14500301
END_MARK = 0x145089BD
JUMP_BOOT_PACKET = bytes([0xAA, 0x55] + [0x00] * 14 + [0x70, 0x14, 0x5A, 0x5A])
DEFAULT_ADDRESS = "D7:BE:84:86:3C:86"
DEFAULT_REF_TOOL = Path(__file__).resolve().parents[2] / "ref_pcsoft" / "ble_serial_bridge.py"
DEFAULT_FIRMWARE = (Path(__file__).resolve().parents[1] /
                    "mbtoolcode/app_motor_control/project/obj/singlewheel_spi.bin")


def load_ref_tool(path):
    """按文件路径加载参考工具，避免把参考目录侵入 sys.path。"""
    spec = importlib.util.spec_from_file_location("jig_ble_serial_bridge", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载参考蓝牙工具：%s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DebugRunner:
    def __init__(self, args, ref):
        self.args = args
        self.ref = ref
        self.bridge = ref.BleSerialBridge()
        self.host_parser = P.HostParser()
        self.log_dir = Path(__file__).resolve().parent / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = self.log_dir / ("ble_upgrade_%s.log" % stamp)
        self.log_fp = self.log_path.open("w", encoding="utf-8")
        self.report = {
            "address": args.address,
            "firmware": str(args.firmware),
            "encrypted_input": args.encrypted,
            "cycles_requested": args.cycles,
            "cycles_passed": 0,
            "started_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "status": "running",
        }

    def log(self, message, kind="INFO"):
        line = "[%s] [%s] %s" % (
            datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], kind, message)
        print(line, flush=True)
        self.log_fp.write(line + "\n")
        self.log_fp.flush()

    def drain_ref_logs(self):
        while True:
            try:
                line = self.ref.LOG_QUEUE.get_nowait()
            except queue.Empty:
                return
            print(line, flush=True)
            self.log_fp.write(line + "\n")
            self.log_fp.flush()

    async def ref_log_pump(self, stopped):
        while not stopped.is_set():
            self.drain_ref_logs()
            await asyncio.sleep(0.05)
        self.drain_ref_logs()

    async def host_request(self, cmd, data=b"", want=None, timeout=1.5, retries=3):
        """发送 HOST 请求并处理 BLE Notify 的拆包/粘包。"""
        want = P.RSP[cmd] if want is None else want
        for attempt in range(1, retries + 1):
            while True:
                try:
                    self.bridge._ble_rx_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            await self.bridge.write_ble(P.host_frame(cmd, data))
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    chunk = await asyncio.wait_for(
                        self.bridge._ble_rx_queue.get(), remaining)
                except asyncio.TimeoutError:
                    break
                for rx_cmd, payload in self.host_parser.feed(chunk):
                    self.log("HOST RX 0x%02X %s" % (rx_cmd, payload.hex(" ").upper()))
                    if rx_cmd == want:
                        return payload
            self.log("HOST 0x%02X 无应答（%d/%d）" % (cmd, attempt, retries), "WARN")
        return None

    async def boot_present(self):
        """只发 0x10 握手探测 Boot，不发送固件信息、不擦除 APP。"""
        self.bridge.enter_iap()
        try:
            frame = self.ref.IapDownloader.build_frame(self.ref.IapDownloader.CMD_ENTER)
            for _ in range(2):
                await self.bridge.write_ble(frame)
                resp = await self.bridge.wait_iap_frame(1.0)
                if resp is not None and resp["cmd"] == self.ref.IapDownloader.CMD_INFO:
                    return True
            return False
        finally:
            self.bridge.exit_iap()

    async def verify_app(self):
        ping = await self.host_request(P.CMD_PING, timeout=1.2, retries=4)
        if ping is None or len(ping) < 4:
            self.log("APP PING 检查失败", "ERROR")
            return None
        version = "v%d.%d.%d" % (ping[0], ping[1], ping[2])
        self.log("APP PING：%s，板型标记 0x%02X" % (version, ping[3]), "OK")
        if ping[3] != 0x4A:
            self.log("板型标记不是治具 0x4A", "ERROR")
            return None

        info = await self.host_request(P.CMD_INFO, timeout=1.2, retries=3)
        if info is None or len(info) < 32:
            self.log("APP INFO 检查失败", "ERROR")
            return None
        addr = int.from_bytes(info[0:4], "little")
        words = [int.from_bytes(info[4 + i * 4:8 + i * 4], "little")
                 for i in range(7)]
        self.log("元数据：ADDR=0x%08X PTR=0x%08X MARK=0x%08X SIGN=0x%08X END=0x%08X"
                 % (addr, words[0], words[1], words[5], words[6]))
        good = (addr == APP_ADDR and words[1] == 0xFFFFFFFF and
                words[5] == APP_SIGN and words[6] == END_MARK)
        if not good:
            self.log("APP 元数据校验失败", "ERROR")
            return None

        status = await self.host_request(P.CMD_STATUS, timeout=1.2, retries=2)
        if status is None or len(status) < 10 or status[0] != 0:
            self.log("APP STATUS 异常或未退出透传", "ERROR")
            return None
        self.log("APP STATUS：命令态，屏口波特率码 %d" % status[1], "OK")

        # 只读 GPIO，不进入人工模式；PC13/PC15/PD0 必须全部关闭。
        io = await self.host_request(P.CMD_MANUAL_IN, timeout=1.2, retries=3)
        if io is None or len(io) < 5:
            self.log("APP 安全输出回读失败", "ERROR")
            return None
        relay = io[4] & 0x01
        powerkey = (io[4] >> 1) & 0x01
        discharge = (io[4] >> 6) & 0x01
        unsafe = relay or powerkey or discharge
        self.log("安全输出：PC13继电器=%d，PC15开机键=%d，PD0放电=%d；PC14上电键=%d" % (
            relay, powerkey, discharge, io[2]), "OK" if not unsafe else "ERROR")
        if unsafe:
            self.log("升级后出现非安全输出，停止后续操作", "ERROR")
            return None
        return {"version": version, "metadata": [addr] + words,
                "safe_outputs": {"relay": relay, "powerkey": powerkey,
                                 "discharge": discharge, "pc14": io[2], "pd0": io[3]}}

    def prepare_firmware(self):
        raw = self.args.firmware.read_bytes()
        if not raw:
            raise RuntimeError("固件为空")
        if len(raw) > P.JIG_APP_MAX:
            raise RuntimeError("固件超过 APP 区上限：%d > %d" % (len(raw), P.JIG_APP_MAX))
        if not self.args.encrypted:
            meta_offset = META_ADDR - APP_ADDR
            meta = raw[meta_offset:meta_offset + 28]
            if len(meta) < 28:
                raise RuntimeError("固件不含治具元数据，拒绝下载")
            sign = int.from_bytes(meta[20:24], "little")
            end = int.from_bytes(meta[24:28], "little")
            if sign != APP_SIGN or end != END_MARK:
                raise RuntimeError("固件治具签名不符：SIGN=0x%08X END=0x%08X" % (sign, end))
            stream = self.ref.aes_encrypt_firmware(raw)
        else:
            stream = raw
        self.log("固件：%s" % self.args.firmware)
        self.log("输入 %d 字节，下发 %d 字节，%s" % (
            len(raw), len(stream), "已加密输入" if self.args.encrypted else "已执行 AES-256-CBC"))
        return stream

    async def run(self):
        stopped = asyncio.Event()
        pump = asyncio.create_task(self.ref_log_pump(stopped))
        try:
            self.log("日志文件：%s" % self.log_path)
            stream = None if self.args.verify_only else self.prepare_firmware()
            await self.bridge.ble_connect(self.args.address, direct=True)
            self.drain_ref_logs()

            if self.args.verify_only:
                result = await self.verify_app()
                if result is None:
                    raise RuntimeError("当前 APP 自检未通过")
                self.report["verify"] = result
                self.report["cycles_passed"] = 0
            else:
                for cycle in range(1, self.args.cycles + 1):
                    self.log("========== 升级闭环 %d/%d ==========" % (cycle, self.args.cycles))
                    initial = await self.verify_app()
                    if initial is None:
                        self.log("PING 未确认 APP，探测是否已在 Boot……", "WARN")
                        if not await self.boot_present():
                            raise RuntimeError("APP 和 Boot 均无应答，停止升级")
                        self.log("设备已在 Boot，跳过 APP 跳转包", "WARN")
                    else:
                        await self.bridge.write_ble(JUMP_BOOT_PACKET)
                        self.log("已发送固定跳 Boot 包：%s" % JUMP_BOOT_PACKET.hex(" ").upper())
                        await asyncio.sleep(2.0)

                    self.bridge.enter_iap()
                    downloader = self.ref.IapDownloader(self.bridge)
                    try:
                        ok = await downloader.run(stream)
                    finally:
                        self.bridge.exit_iap()
                    if not ok:
                        raise RuntimeError("IAP 下载返回失败")
                    self.log("Boot 校验通过，等待自动跳回 APP……", "OK")
                    await asyncio.sleep(3.0)
                    final = await self.verify_app()
                    if final is None:
                        raise RuntimeError("下载后 APP 自检未通过")
                    self.report["cycles_passed"] = cycle
                    self.report["last_result"] = final
                    self.log("升级闭环 %d 通过" % cycle, "OK")

            self.report["status"] = "passed"
            self.log("基本升级调试闭环通过", "OK")
            return 0
        except Exception as exc:
            self.report["status"] = "failed"
            self.report["error"] = "%s: %s" % (type(exc).__name__, exc)
            self.log("流程失败：%s" % self.report["error"], "ERROR")
            return 1
        finally:
            self.report["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
            try:
                await self.bridge.ble_disconnect(silent=True)
            except Exception as exc:
                self.log("断开 BLE 时异常：%s" % exc, "WARN")
            stopped.set()
            await pump
            report_path = self.log_path.with_suffix(".json")
            report_path.write_text(json.dumps(self.report, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
            self.log("结果报告：%s" % report_path)
            self.log_fp.close()


def parse_args():
    parser = argparse.ArgumentParser(description="治具主板 BLE 大包升级闭环调试")
    parser.add_argument("--address", default=DEFAULT_ADDRESS, help="BLE 地址")
    parser.add_argument("--firmware", type=Path, default=DEFAULT_FIRMWARE, help="APP bin 文件")
    parser.add_argument("--cycles", type=int, default=1, help="连续升级次数，默认 1")
    parser.add_argument("--encrypted", action="store_true", help="输入 bin 已加密，不再执行 AES")
    parser.add_argument("--verify-only", action="store_true", help="只检查当前 APP，不升级")
    parser.add_argument("--ref-tool", type=Path, default=DEFAULT_REF_TOOL,
                        help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.address = args.address.strip().upper()
    args.firmware = args.firmware.resolve()
    args.ref_tool = args.ref_tool.resolve()
    if args.cycles < 1:
        parser.error("--cycles 必须 >= 1")
    if not args.firmware.is_file():
        parser.error("固件不存在：%s" % args.firmware)
    if not args.ref_tool.is_file():
        parser.error("参考蓝牙工具不存在：%s" % args.ref_tool)
    return args


def main():
    args = parse_args()
    ref = load_ref_tool(args.ref_tool)
    runner = DebugRunner(args, ref)
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        return asyncio.run(runner.run())
    except KeyboardInterrupt:
        runner.log("用户中断", "WARN")
        return 130


if __name__ == "__main__":
    sys.exit(main())
