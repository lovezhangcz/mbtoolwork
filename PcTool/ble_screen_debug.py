# -*- coding: utf-8 -*-
"""通过治具 APP 的 UART4<->USART3 透传调试串口屏。

默认只做安全基线：APP 自检、进透传、读 VGUS 版本、850501 握手、查容量、
退出透传并复核。只有显式给 --download 才写屏工程。

示例：
    python ble_screen_debug.py
    python ble_screen_debug.py --download path/to/VTc_ProjectXXX.bin
"""

import argparse
import asyncio
import datetime
import queue
import sys
import threading
import time
from pathlib import Path

import protocols as P
import screen as S
import workflow as W
from ble_upgrade_debug import DEFAULT_ADDRESS, DEFAULT_REF_TOOL, load_ref_tool


ESC = b"\xAA\x55\xAA\x55\x45\x58"
VGUS_READ_VERSION = b"\xA5\x5A\x03\x81\x00\x01"


class SyncRefBle:
    """把参考工具的 asyncio BLE 封装成 Flow/ScreenSession 可用的同步链路。"""

    def __init__(self, ref, address, on_data, log, chunk=244):
        self.ref = ref
        self.address = address
        self.on_data = on_data
        self.log = log
        self.chunk = chunk
        self.worker = ref.BridgeWorker()
        self.bridge = ref.BleSerialBridge()
        self.is_open = False
        self.pump = None
        self.log_stop = threading.Event()
        self.log_thread = None

    def open(self):
        self.worker.start()
        self.log_thread = threading.Thread(target=self._ref_logs, daemon=True)
        self.log_thread.start()
        fut = self.worker.submit(self.bridge.ble_connect(self.address, direct=True))
        fut.result(timeout=30)

        async def raw_pump():
            while True:
                data = await self.bridge._ble_rx_queue.get()
                self.on_data(data)

        self.pump = self.worker.submit(raw_pump())
        self.is_open = True

    def _ref_logs(self):
        while not self.log_stop.is_set():
            try:
                self.log(self.ref.LOG_QUEUE.get(timeout=0.1))
            except queue.Empty:
                pass

    def send(self, data):
        if not self.is_open:
            raise RuntimeError("BLE 未连接")

        async def write_chunks():
            for off in range(0, len(data), self.chunk):
                await self.bridge.write_ble(data[off:off + self.chunk])
                if off + self.chunk < len(data):
                    await asyncio.sleep(0.002)

        self.worker.submit(write_chunks()).result(timeout=20)

    def close(self):
        self.is_open = False
        try:
            if self.pump is not None:
                self.pump.cancel()
                self.pump = None
            if self.worker.loop is not None:
                self.worker.submit(self.bridge.ble_disconnect(silent=True)).result(timeout=10)
        except Exception as exc:
            self.log("关闭 BLE 异常：%s" % exc)
        self.log_stop.set()
        self.worker.stop()
        self.worker.join(timeout=3)
        if self.log_thread is not None:
            self.log_thread.join(timeout=2)


class ScreenDebug:
    def __init__(self, args, ref):
        self.args = args
        self.ref = ref
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_dir = Path(__file__).resolve().parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / ("ble_screen_%s.log" % stamp)
        self.log_fp = self.log_path.open("w", encoding="utf-8")
        self.rawq = queue.Queue()
        self.link = None
        self.flow = None
        self.bridged = False

    def log(self, message):
        line = str(message)
        if not line.startswith("["):
            line = "[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], line)
        print(line, flush=True)
        self.log_fp.write(line + "\n")
        self.log_fp.flush()

    def on_data(self, data):
        self.rawq.put(bytes(data))
        if self.flow is not None:
            self.flow.feed(data)

    def drain_raw(self):
        data = bytearray()
        while True:
            try:
                data.extend(self.rawq.get_nowait())
            except queue.Empty:
                return bytes(data)

    def wait_raw(self, seconds):
        data = bytearray()
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                data.extend(self.rawq.get(timeout=max(0.01, deadline - time.time())))
            except queue.Empty:
                break
        return bytes(data)

    def close_bridge(self):
        if not self.bridged:
            return True
        ok = self.flow.step_close()
        self.bridged = not ok
        return ok

    def probe(self):
        self.log("== 串口屏安全基线 ==")
        if self.flow.step_verify_app() is None:
            return False
        pl = self.flow.host.req(P.CMD_BRIDGE, bytes([2]), timeout=1.5, retry=4)
        if pl is None:
            self.log("!! 未收到 0x82，无法进入透传")
            return False
        self.bridged = True
        self.flow.screen_tx = bytearray()
        self.flow.last_status = None
        self.log("MCU 已进入透传：%s" % pl.hex(" ").upper())
        time.sleep(0.3)

        self.drain_raw()
        self.flow.send_screen(VGUS_READ_VERSION)
        raw = self.wait_raw(1.0)
        self.log("VGUS 原始回帧：%s" % (raw.hex(" ").upper() or "无"))
        ver = W.Flow._pick_ver(raw)
        if ver is None:
            self.log("!! 未读到屏版本；继续用 850501 独立探测下载握手")
        else:
            self.log("屏版本数据：%s / %s" % (
                ver.hex(" ").upper(), ver.decode("ascii", "replace")))

        self.drain_raw()
        self.flow.send_screen(b"\xA5\x5A\x03\x81\xF0\x03")
        date_raw = self.wait_raw(1.0)
        self.log("屏 F0~F2 原始回帧：%s" % (date_raw.hex(" ").upper() or "无"))

        # 与数据紧贴的 ESC 不应退出；屏会忽略这段非 VGUS 字节，随后仍应回版本。
        self.drain_raw()
        self.flow.send_screen(VGUS_READ_VERSION + ESC)
        esc_raw = self.wait_raw(1.0)
        esc_ok = W.Flow._pick_ver(esc_raw) is not None
        self.log("数据内嵌退出序列保护：%s；回帧=%s" % (
            "通过" if esc_ok else "失败", esc_raw.hex(" ").upper() or "无"))

        # 普通 VGUS 状态下分 8 组做 384B 连发、预期 448B 连收；20ms 间隔模拟正常主机节奏。
        self.drain_raw()
        for _ in range(8):
            self.flow.send_screen(VGUS_READ_VERSION * 8)
            time.sleep(0.02)
        burst_raw = self.wait_raw(4.0)
        burst_count = burst_raw.count(b"\xA5\x5A\x04\x81\x00\x01")
        self.log("连续读取压力测试：发出64帧，收到%d帧，原始字节%dB" % (
            burst_count, len(burst_raw)))
        if burst_count != 64:
            self.log("压力测试原始回帧（前256B）：%s" % burst_raw[:256].hex(" ").upper())

        sess = S.ScreenSession(self.flow.send_screen, self.log)
        self.flow.scr = sess
        ok = sess.handshake(2)
        cap = sess.query_capacity() if ok else None
        self.flow.scr = None
        return all((ver is not None, esc_ok, ok, cap is not None, burst_count == 64))

    def check_probe(self):
        """每种校验组合只发第 0 包，不发后续数据，不会进入文件保存阶段。"""
        self.log("== 第 0 包校验探测（不写完整文件）==")
        if self.flow.step_verify_app() is None:
            return False
        pl = self.flow.host.req(P.CMD_BRIDGE, bytes([2]), timeout=1.5, retry=4)
        if pl is None:
            return False
        self.bridged = True
        self.flow.screen_tx = bytearray()
        self.flow.last_status = None
        self.log("保持透传静默 3.3s，让屏退出可能残留的下载状态…")
        time.sleep(3.3)
        path = self.args.download[0]
        data = path.read_bytes()
        chunk = data[:S.PACK_DATA]
        variants = [
            ("modbus-be", 1, S.crc16(chunk), "big"),
            ("sum-le", 0, S.sum16(chunk), "little"),
            ("sum-be", 0, S.sum16(chunk), "big"),
            ("ccitt-le", 1, P.crc16(chunk), "little"),
            ("modbus0-le", 1, S.crc16(chunk, 0), "little"),
            ("modbus0-be", 1, S.crc16(chunk, 0), "big"),
        ]
        if self.args.probe_check != "all":
            variants = [v for v in variants if v[0] == self.args.probe_check]
        for index, (name, mode, value, order) in enumerate(variants):
            if index:
                self.log("等待上一轮 3s 超时重启后继续探测…")
                time.sleep(3.3)
            sess = S.ScreenSession(self.flow.send_screen, self.log)
            self.flow.scr = sess
            if not sess.handshake(2, retry=2):
                continue
            sess._drain()
            info = (len(data).to_bytes(4, "big") + bytes([mode]) +
                    path.name.encode("ascii"))
            self.flow.send_screen(S.build(S.SUB_FILE, info, False))
            rsp = sess._wait("rsp")
            if rsp != bytes([S.RSP_OK]):
                self.log("%s：文件信息应答=%s" % (name, rsp.hex() if rsp else "无"))
                continue
            tail = value.to_bytes(2, order)
            sess._drain()
            self.log("%s：发送第 0 包，校验尾=%s" % (name, tail.hex(" ").upper()))
            self.flow.send_screen(chunk + tail)
            rsp = sess._wait("rsp")
            self.log("%s：数据包应答=%s" % (name, rsp.hex(" ").upper() if rsp else "无"))
            if rsp == bytes([S.RSP_OK]):
                self.log("探测成功：%s；停止后续数据，屏将超时放弃本文件" % name)
                self.flow.scr = None
                return True
        self.flow.scr = None
        return False

    def download(self):
        self.log("== 串口屏工程下载 ==")
        if self.flow.step_verify_app() is None:
            return False
        self.bridged = True
        self.flow.screen_tx = bytearray()
        self.flow.last_status = None
        if not self.flow.step_screen_download(self.args.download, baud_code=2, crc_on=False,
                                              end_command=False):
            return False
        ver = self.flow.step_verify_screen()
        self.log("下载后屏版本：%s" % (ver.decode("ascii", "replace") if ver else "未读到"))
        return True

    def run(self):
        code = 1
        try:
            self.log("日志文件：%s" % self.log_path)
            self.link = SyncRefBle(self.ref, self.args.address, self.on_data,
                                   self.log, chunk=self.args.chunk)
            self.flow = W.Flow(self.link, self.log)
            self.link.open()
            if self.args.probe_check:
                ok = self.check_probe()
            else:
                ok = self.download() if self.args.download else self.probe()
            closed = self.close_bridge()
            if ok and closed:
                self.log("串口屏调试流程通过")
                code = 0
            else:
                self.log("流程失败：阶段结果=%s，退出透传=%s" % (ok, closed))
        except Exception as exc:
            self.log("流程异常：%s: %s" % (type(exc).__name__, exc))
            try:
                self.close_bridge()
            except Exception as close_exc:
                self.log("异常收尾失败：%s" % close_exc)
        finally:
            if self.link is not None:
                self.link.close()
            self.log_fp.close()
        return code


def main():
    parser = argparse.ArgumentParser(description="治具 BLE 透传串口屏调试")
    parser.add_argument("--address", default=DEFAULT_ADDRESS)
    parser.add_argument("--download", nargs="+", type=Path,
                        help="要写入的 VTc 文件；不指定则只读版本和握手")
    parser.add_argument("--chunk", type=int, default=244,
                        help="BLE 写入分片，默认 244 字节")
    parser.add_argument("--probe-check", nargs="?", const="all",
                        choices=["all", "modbus-be", "sum-le", "sum-be",
                                 "ccitt-le", "modbus0-le", "modbus0-be"],
                        help="只探测第 0 包校验组合，不发送完整文件")
    args = parser.parse_args()
    if not 20 <= args.chunk <= 244:
        parser.error("--chunk 必须在 20..244 之间")
    if args.probe_check and not args.download:
        parser.error("--probe-check 需要同时用 --download 指定一个工程文件")
    if args.download:
        for path in args.download:
            if not path.is_file():
                parser.error("文件不存在：%s" % path)
    ref = load_ref_tool(DEFAULT_REF_TOOL)
    return ScreenDebug(args, ref).run()


if __name__ == "__main__":
    sys.exit(main())
