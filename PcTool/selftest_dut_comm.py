# -*- coding: utf-8 -*-
"""DUT 原生版本通讯测试的无硬件检查。"""

import protocols as P
from ble_dut_comm_debug import decode_status


def native_version_frame(model=b"ZZ-DW", version=b"0117"):
    """严格按 ref_code/appfun.c/send_device_model() 构造 0xBB 特例帧。"""
    data = model + b"-" + version
    data = data.ljust(14, b"\0")
    frame = bytearray(20)
    frame[0:2] = b"\xAA\x5A"
    frame[2:16] = data
    frame[16] = 0xBB
    frame[17] = (sum(frame[:17]) & 0xFF) ^ 0xFF
    text_check = (0xFFFF - sum(data)) & 0xFFFF
    frame[18] = text_check & 0xFF
    frame[19] = text_check >> 8
    return bytes(frame)


def main():
    assert P.RSP[P.CMD_DUT_VER_REQ] == 0xA7
    assert P.RSP[P.CMD_DUT_COMM_STATUS] == 0xA8

    frame = native_version_frame()
    assert len(frame) == 20 and frame[16] == 0xBB
    assert frame[18:20] != b"\x5A\x55"  # 原生版本帧必须走专用结尾校验

    payload = bytearray(28)
    payload[0:3] = b"\x01\x01\x01"
    payload[4:12] = b"ZZ-DW\0\0\0"
    payload[12:16] = b"0117"
    payload[16:20] = (12345).to_bytes(4, "little")
    payload[20:24] = (6).to_bytes(4, "little")
    payload[24:28] = (7).to_bytes(4, "little")
    status = decode_status(bytes(payload))
    assert status["version_ok"] and status["online"] and status["realtime_ok"]
    assert status["model"] == "ZZ-DW" and status["version"] == "0117"
    assert status["rx_count"] == 12345
    assert status["drop_count"] == 6 and status["err_count"] == 7

    try:
        decode_status(b"\0" * 27)
    except RuntimeError:
        pass
    else:
        raise AssertionError("错误长度未被拒绝")

    print("DUT_COMM_SELFTEST=PASS")
    print("0xBB_FRAME=" + frame.hex(" ").upper())


if __name__ == "__main__":
    main()
