# -*- coding: utf-8 -*-
"""
link.py —— 传输层：串口 / BLE 统一接口
------------------------------------------------
两种链路对上层暴露完全一样的 API：
    open() / close() / send(bytes) / is_open
收到的数据通过回调 on_data(bytes) 抛给上层（在工作线程里调用，上层自己丢队列）。
"""

import asyncio
import queue
import threading
import time

try:
    import serial
    from serial.tools import list_ports
    HAS_SERIAL = True
except Exception:
    HAS_SERIAL = False

try:
    from bleak import BleakClient, BleakScanner
    HAS_BLE = True
except Exception:
    HAS_BLE = False


def list_com_ports():
    if not HAS_SERIAL:
        return []
    return [p.device for p in list_ports.comports()]


class LinkBase(object):
    def __init__(self, on_data):
        self.on_data = on_data
        self.is_open = False

    def open(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    def send(self, data):
        raise NotImplementedError


# ----------------------------------------------------------------------
# 串口
# ----------------------------------------------------------------------
class SerialLink(LinkBase):
    def __init__(self, port, baud, on_data):
        LinkBase.__init__(self, on_data)
        self.port = port
        self.baud = baud
        self.ser = None
        self._stop = False
        self._th = None

    def open(self):
        if not HAS_SERIAL:
            raise RuntimeError('未安装 pyserial：pip install pyserial')
        self.ser = serial.Serial(self.port, self.baud, timeout=0.05,
                                 write_timeout=1.0)
        self.is_open = True
        self._stop = False
        self._th = threading.Thread(target=self._reader, daemon=True)
        self._th.start()

    def _reader(self):
        while not self._stop:
            try:
                n = self.ser.in_waiting
                data = self.ser.read(n if n else 1)
                if data:
                    self.on_data(bytes(data))
            except Exception:
                break
            time.sleep(0.002)

    def send(self, data):
        if not self.is_open:
            raise RuntimeError('串口未打开')
        self.ser.write(data)

    def close(self):
        self._stop = True
        self.is_open = False
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass


# ----------------------------------------------------------------------
# BLE（NUS / FFE0-FFE1 透传模块）
# ----------------------------------------------------------------------
class BleLink(LinkBase):
    """BLE 串口透传：设备->PC 走 TX 特征 Notify，PC->设备 走 RX 特征 Write。"""

    def __init__(self, address, on_data, svc_uuid, tx_uuid, rx_uuid,
                 mtu_payload=20, name_filter=None):
        LinkBase.__init__(self, on_data)
        self.address = address
        self.svc = svc_uuid
        self.tx = tx_uuid
        self.rx = rx_uuid
        self.chunk = mtu_payload
        self.name_filter = name_filter
        self.loop = None
        self.client = None
        self._th = None

    # ---- 扫描（同步接口，内部跑一次 loop）----
    @staticmethod
    def scan(timeout=6.0, name_filter=None):
        if not HAS_BLE:
            raise RuntimeError('未安装 bleak：pip install bleak')

        async def _scan():
            devs = await BleakScanner.discover(timeout=timeout)
            out = []
            for d in devs:
                nm = d.name or ''
                if name_filter and name_filter.upper() not in nm.upper():
                    continue
                out.append((nm, d.address, getattr(d, 'rssi', 0)))
            out.sort(key=lambda x: (x[0] == '', -x[2]))
            return out

        return asyncio.run(_scan())

    def open(self):
        if not HAS_BLE:
            raise RuntimeError('未安装 bleak：pip install bleak')
        self.loop = asyncio.new_event_loop()
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()
        fut = asyncio.run_coroutine_threadsafe(self._connect(), self.loop)
        fut.result(timeout=25)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    async def _connect(self):
        self.client = BleakClient(self.address, timeout=15.0)
        await self.client.connect()
        await self.client.start_notify(self.tx, self._on_notify)
        self._probe_chunk()
        self.is_open = True

    def _probe_chunk(self):
        """按协商后的 ATT MTU 决定写分片。

        默认 20B 时，一包 2050B 要写 103 次：连接间隔 7.5ms 尚需 0.77s，
        30ms 就超过屏端 3s 包超时。MTU 提到 247 后 9 次写完（0.07~0.27s）。
        """
        try:
            want = self.rx.lower()
            for svc in self.client.services:
                for ch in svc.characteristics:
                    if ch.uuid.lower() == want:
                        n = int(getattr(ch, 'max_write_without_response_size', 20) or 20)
                        if n > 20:
                            self.chunk = min(n, 244)
                        return
        except Exception:
            pass

    def _on_notify(self, _char, data):
        self.on_data(bytes(data))

    def send(self, data):
        if not self.is_open:
            raise RuntimeError('BLE 未连接')

        async def _w():
            for i in range(0, len(data), self.chunk):
                await self.client.write_gatt_char(self.rx, data[i:i + self.chunk],
                                                  response=False)

        asyncio.run_coroutine_threadsafe(_w(), self.loop).result(timeout=5)

    def close(self):
        self.is_open = False
        try:
            if self.client and self.loop:
                asyncio.run_coroutine_threadsafe(self.client.disconnect(), self.loop)
        except Exception:
            pass
        try:
            if self.loop:
                self.loop.call_soon_threadsafe(self.loop.stop)
        except Exception:
            pass