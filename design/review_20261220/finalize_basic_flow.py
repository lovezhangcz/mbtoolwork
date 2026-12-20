from pathlib import Path


def repl(name, old, new):
    p = Path(name)
    raw = p.read_bytes()
    text = raw.decode("gb18030")
    nl = "\r\n" if b"\r\n" in raw else "\n"
    old = old.replace("\n", nl)
    new = new.replace("\n", nl)
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{name}: expected one match, got {count}")
    p.write_bytes(text.replace(old, new, 1).encode("gb18030"))
    print("updated", name)


repl(
    r"mbtoolcode/app_motor_control/source/app/test_flow.c",
    '''    if (act_dut_online()) {
        s_retry = 1;
        vgus_write_text(VP_STATE_TEXT, "上电键已确认，请松开", 32);
    } else if (s_retry) {''',
    '''    if (act_dut_online()) {
        if (!s_retry) {
            s_retry = 1;
            vgus_write_text(VP_STATE_TEXT, "上电键已确认，请松开", 32);
        }
    } else if (s_retry) {''',
)
repl(
    r"mbtoolcode/app_motor_control/source/app/test_flow.h",
    '''  *  状态序列：
  *    SELF_CHECK → WAIT_BOARD → PRE_CHECK → POWER_ON → BOOT_DUT
  *    → VOLTAGE_TEST → COMM_TEST → DATA_ACQ → MOTOR_TEST
  *    → RESULT → POWER_OFF → WAIT_BOARD ...
  *  任意状态 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机''',
    '''  *  基本版状态序列（枚举值保持不变）：
  *    自检 → 等待启动 → 上电前 ADC 留样 → PC15 继电器供电
  *    → PC14 上电键确认并松开 → PC13 模拟开机 → 四路 ADC 留样
  *    → 串口握手与数据交互 → 结果 → 断电并观察 PD0 → 等待启动
  *  基本版不进入电机测试，不按未校准的模拟量门限判合格。
  *  测试中途 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机。''',
)
repl(
    r"mbtoolcode/app_motor_control/source/HAL/board.h",
    " * MCU_ACT_ON     PC14 输入：被测板已启动检测（A->B 方向）",
    " * MCU_ACT_ON     PC14 输入：治具“上电”按键检测（A->B 方向，低有效）",
)
repl(
    r"mbtoolcode/app_motor_control/source/HAL/board.h",
    "u8   act_dut_online(void);  /* 读 ACT_ON：被测板是否已启动 */",
    "u8   act_dut_online(void);  /* 读 ACT_ON：1=上电键按下（低有效），函数名暂保留 */",
)
repl(
    r"mbtoolcode/app_motor_control/source/HAL/board.c",
    "    /* 实测：上电按键按下将 PC14 拉低，因此“已启动”为低有效。 */",
    "    /* 实测：治具“上电”按键按下将 PC14 拉低；函数名为兼容现有调用暂保留。 */",
)
repl(
    r"mbtoolcode/app_motor_control/source/config/app_cfg.h",
    "#define APP_VER_PATCH\t17",
    "#define APP_VER_PATCH\t18",
)
