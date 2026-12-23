from pathlib import Path


def replace(path, old, new):
    p = Path(path)
    raw = p.read_bytes()
    text = raw.decode("gb18030")
    nl = "\r\n" if b"\r\n" in raw else "\n"
    old = old.replace("\n", nl)
    new = new.replace("\n", nl)
    if text.count(old) != 1:
        raise RuntimeError(f"match failed: {path}: {old!r}")
    p.write_bytes(text.replace(old, new, 1).encode("gb18030"))
    print("updated", path)


replace(
    "mbtoolcode/app_motor_control/source/app/host_link.h",
    "  *                      回 0x91：屏回的原始字节（无数据则 n=0）",
    """  *                      回 0x91：屏回的原始字节（无数据则 n=0）
  *     0x27 DUT_VER_REQ 仅人工模式：清旧接收，向被测主板发原生 0x9B，回 0xA7：[接受]
  *     0x28 DUT_COMM_STATUS 回 0xA8：版本有效/在线/周期包、机型版本、USART2 计数(28B)""",
)
replace("mbtoolcode/app_motor_control/source/config/app_cfg.h",
        "#define APP_VER_PATCH\t18", "#define APP_VER_PATCH\t19")
replace("mbtoolcode/app_motor_control/source/app/test_flow.c",
        '#define TF_JIG_VER_TEXT   "JIG-1.0.18"',
        '#define TF_JIG_VER_TEXT   "JIG-1.0.19"')
