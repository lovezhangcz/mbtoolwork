# -*- coding: utf-8 -*-
"""本机模拟 VTc 下载接收端，仅抓取厂家工具数据，不连接真实串口屏。"""
import datetime
import time
from pathlib import Path

import serial

import protocols as P
import screen as S


BAUD = {1: 57600, 2: 115200, 3: 460800, 4: 576000, 5: 921600}


class Emulator:
    def __init__(self):
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        base = Path(__file__).resolve().parent / 'logs' / ('official_emulator_' + stamp)
        self.base = base
        self.log_fp = base.with_suffix('.log').open('w', encoding='utf-8')
        self.packets_fp = base.with_suffix('.packets.bin').open('wb')
        self.ser = serial.Serial('COM8', 115200, timeout=0.05)
        self.buf = bytearray()
        self.in_data = False
        self.remaining = 0
        self.packet_index = 0
        self.done_at = None

    def log(self, text):
        line = '[%s] %s' % (datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3], text)
        print(line, flush=True)
        self.log_fp.write(line + '\n')
        self.log_fp.flush()

    def tx(self, sub, payload=b''):
        frame = S.build(sub, payload, False)
        self.ser.write(frame)
        self.ser.flush()
        self.log('TX ' + frame.hex(' ').upper())

    def command(self, frame):
        self.log('RX CMD ' + frame.hex(' ').upper())
        if len(frame) < 6 or frame[3:5] != S.CMD:
            return
        sub = frame[5]
        body = frame[6:]
        if sub == S.SUB_HS and body:
            time.sleep(0.22)
            self.ser.write(frame)
            self.ser.flush()
            self.log('TX 握手回声 ' + frame.hex(' ').upper())
            code = body[0]
            if code in BAUD and BAUD[code] != self.ser.baudrate:
                time.sleep(0.05)
                self.ser.baudrate = BAUD[code]
                self.log('模拟屏切换波特率 %d' % BAUD[code])
        elif sub == S.SUB_FILE and len(body) >= 6:
            self.remaining = int.from_bytes(body[:4], 'big')
            mode = body[4]
            name = body[5:].decode('ascii', 'replace')
            self.packet_index = 0
            self.in_data = True
            self.log('文件=%s 大小=%d 校验模式=%d' % (name, self.remaining, mode))
            self.tx(S.SUB_RSP, bytes([S.RSP_OK]))
        elif sub == S.SUB_CAP and body:
            self.tx(S.SUB_CAP_RSP, (1331200).to_bytes(4, 'big'))
        elif sub == S.SUB_END:
            self.log('收到 850506，模拟下载流程结束')
            self.done_at = time.time() - 3

    def data_packet(self, packet):
        data, tail = packet[:-2], packet[-2:]
        self.packets_fp.write(packet)
        self.packets_fp.flush()
        if self.packet_index == 0:
            first = self.base.with_suffix('.first_packet.bin')
            first.write_bytes(packet)
            values = {
                'sum': S.sum16(data),
                'modbus_ffff': S.crc16(data),
                'modbus_0000': S.crc16(data, 0),
                'ccitt_0000': P.crc16(data),
            }
            self.log('首包文件=%s' % first)
            self.log('首包长度=%d 数据=%d 校验尾=%s' % (
                len(packet), len(data), tail.hex(' ').upper()))
            for name, value in values.items():
                le = bytes([value & 0xFF, value >> 8])
                be = bytes([value >> 8, value & 0xFF])
                self.log('%s=%04X LE=%s BE=%s%s' % (
                    name, value, le.hex(' ').upper(), be.hex(' ').upper(),
                    '  <== 匹配' if tail in (le, be) else ''))
        else:
            self.log('数据包 %d 长度=%d 校验尾=%s' % (
                self.packet_index, len(packet), tail.hex(' ').upper()))
        self.packet_index += 1
        self.remaining -= len(data)
        self.tx(S.SUB_RSP, bytes([S.RSP_OK]))
        if self.remaining <= 0:
            self.in_data = False
            self.tx(S.SUB_RSP, bytes([S.RSP_BUSY]))
            time.sleep(0.2)
            self.tx(S.SUB_RSP, bytes([S.RSP_SAVED]))
            self.log('模拟屏已回复 CC（未写真实屏）')
            self.done_at = time.time()

    def run(self):
        self.log('仅本机模拟屏：COM8/115200，等待厂家工具 COM9；不连接 BLE/真实屏')
        deadline = time.time() + 600
        try:
            while time.time() < deadline:
                if self.done_at is not None and time.time() - self.done_at > 2:
                    break
                self.buf.extend(self.ser.read(4096))
                while True:
                    if self.in_data:
                        n = min(S.PACK_DATA, self.remaining) + 2
                        if len(self.buf) < n:
                            break
                        packet = bytes(self.buf[:n])
                        del self.buf[:n]
                        self.data_packet(packet)
                        continue
                    i = self.buf.find(S.SOF)
                    if i < 0:
                        if len(self.buf) > 4096:
                            self.buf.clear()
                        break
                    if i:
                        del self.buf[:i]
                    if len(self.buf) < 4:
                        break
                    total = 3 + self.buf[2]
                    if total < 6 or total > 300:
                        del self.buf[0]
                        continue
                    if len(self.buf) < total:
                        break
                    frame = bytes(self.buf[:total])
                    del self.buf[:total]
                    self.command(frame)
            self.log('模拟抓取结束，共 %d 个数据包' % self.packet_index)
        finally:
            self.ser.close()
            self.packets_fp.close()
            self.log_fp.close()


if __name__ == '__main__':
    Emulator().run()
