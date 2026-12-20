from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def replace(path, old, new):
    p = ROOT / path
    raw = p.read_bytes()
    text = raw.decode("gb18030")
    newline = "\r\n" if b"\r\n" in raw else "\n"
    old = old.replace("\n", newline)
    new = new.replace("\n", newline)
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{path}: expected one match, got {count}: {old[:80]!r}")
    p.write_bytes(text.replace(old, new, 1).encode("gb18030"))
    print(f"updated {path}")


flow = "mbtoolcode/app_motor_control/source/app/test_flow.c"
replace(flow, """#include "jig_proto.h"
#include "vgus.h"
""", """#include "jig_proto.h"
#include "vgus.h"

/* 基本标准流程：不做电机实测，不用尚未校准的模拟量门限判合格。
 * 保留完整流程代码，后续标定和放电电平确认后可通过此开关恢复。 */
#define TF_BASIC_FLOW       1
""")
replace(flow, """#define TMO_POWERKEY      50   /* 模拟开机键按下 500ms */
""", """#define TMO_POWERKEY      50   /* 模拟开机键按下 500ms */
#define TMO_POWERKEY_CONFIRM 1500 /* 基本版：15s 内确认并松开 PC14 上电键 */
#define TMO_RESULT_HOLD   200  /* 基本版：结果显示 2s 后自动断电 */
#define TMO_DISCHG_OBSERVE 200 /* 基本版：断电后观察 PD0 原始电平 2s */
""")
replace(flow, """#define TF_JIG_VER_TEXT   "JIG-1.0.0"      /* 治具固件版本（设置页 0x0168 显示） */""", """#define TF_JIG_VER_TEXT   "JIG-1.0.18"     /* 治具固件版本（设置页 0x0168 显示） */""")
replace(flow, """static void st_pre_check(void)
{
    /* 母线残压必须低于安全电压，说明放电回路正常、板上无带电 */
    if (s_tick == 1) {
        if (!ads131_read_mv(s_mv)) { tf_fail_log(s_state, 0xFF, -1); }
    }
    if (s_tick >= 20) {
        if (s_mv[ADS131_CH_BUS] < V_SAFE_MV) {
            tf_goto(TF_POWER_ON);
        } else {
            tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
            tf_goto(TF_SELF_ERR);                /* 安全类失败：停机 */
        }
    }
    if (s_tick >= TMO_PRE_CHECK) { tf_goto(TF_SELF_ERR); }
}
""", """static void st_pre_check(void)
{
    if (s_tick == 1) {
        if (!ads131_read_mv(s_mv)) { tf_fail_log(s_state, 0xFF, -1); }
    }
#if TF_BASIC_FLOW
    /* 基本版只验证 ADC 通讯并留样，不用未校准的残压门限阻止上电。 */
    if (s_tick >= 20) { tf_goto(TF_POWER_ON); }
#else
    /* 完整流程：母线残压必须低于安全电压。 */
    if (s_tick >= 20) {
        if (s_mv[ADS131_CH_BUS] < V_SAFE_MV) {
            tf_goto(TF_POWER_ON);
        } else {
            tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
            tf_goto(TF_SELF_ERR);
        }
    }
    if (s_tick >= TMO_PRE_CHECK) { tf_goto(TF_SELF_ERR); }
#endif
}
""")
replace(flow, """static void st_power_on(void)
{
    if (s_tick == 1) {
        act_mb_power(1);                         /* 继电器吸合 */
    }
    if (s_tick >= 100) {                         /* 1s 后开始判电压建立 */
        if (ads131_read_mv(s_mv) && s_mv[ADS131_CH_BUS] > V_BUS_MIN) {
            tf_goto(TF_BOOT_DUT);
            return;
        }
    }
    if (s_tick >= TMO_POWER_ON) {                /* 5s 仍未建立 → 判失败 */
        tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
        tf_goto(TF_POWER_OFF);                   /* 通电失败，安全收尾 */
    }
}
""", """static void st_power_on(void)
{
    if (s_tick == 1) {
        act_mb_power(1);                         /* PC15：继电器吸合 */
#if TF_BASIC_FLOW
        vgus_write_text(VP_STATE_TEXT, "请按【上电】键确认", 32);
#endif
    }
#if TF_BASIC_FLOW
    /* PC14 实测低有效：先看到按下，再等待松开，之后才允许模拟开机。 */
    if (act_dut_online()) {
        s_retry = 1;
        vgus_write_text(VP_STATE_TEXT, "上电键已确认，请松开", 32);
    } else if (s_retry) {
        tf_goto(TF_BOOT_DUT);
        return;
    }
    if (s_tick >= TMO_POWERKEY_CONFIRM) {
        tf_fail_log(s_state, 0xFE, -7);          /* PC14 确认超时 */
        tf_goto(TF_POWER_OFF);
    }
#else
    if (s_tick >= 100) {
        if (ads131_read_mv(s_mv) && s_mv[ADS131_CH_BUS] > V_BUS_MIN) {
            tf_goto(TF_BOOT_DUT);
            return;
        }
    }
    if (s_tick >= TMO_POWER_ON) {
        tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
        tf_goto(TF_POWER_OFF);
    }
#endif
}
""")
replace(flow, """static void st_boot_dut(void)
{
    if (s_tick == 1)            { act_powerkey(1); }    /* 按下开机键 */
    if (s_tick == TMO_POWERKEY) { act_powerkey(0); }    /* 500ms 后松开 */
    if (act_dut_online()) {                              /* 检测到已启动 */
        tf_goto(TF_VOLTAGE_TEST);
    }
    if (s_tick >= TMO_BOOT_DUT) {
        tf_fail_log(s_state, 0xFE, -2);
        tf_goto(TF_POWER_OFF);
    }
}
""", """static void st_boot_dut(void)
{
    if (s_tick == 1)            { act_powerkey(1); }    /* PC13：按下开机键 */
    if (s_tick == TMO_POWERKEY) { act_powerkey(0); }    /* 500ms 后松开 */
#if TF_BASIC_FLOW
    /* PC14 已在上一步作为人工上电键确认，此处不再把它当主板启动反馈。 */
    if (s_tick >= 100) { tf_goto(TF_VOLTAGE_TEST); }
#else
    if (act_dut_online()) {
        tf_goto(TF_VOLTAGE_TEST);
    }
    if (s_tick >= TMO_BOOT_DUT) {
        tf_fail_log(s_state, 0xFE, -2);
        tf_goto(TF_POWER_OFF);
    }
#endif
}
""")
replace(flow, """static u8 volt_check_once(void)
{
    static const s32 vmin[4] = { V_BUS_MIN, V_12_MIN, V_5_MIN, V_3V3_MIN };
    static const s32 vmax[4] = { V_BUS_MAX, V_12_MAX, V_5_MAX, V_3V3_MAX };
    u8 i, fails = 0;

    if (!ads131_read_mv(s_mv)) {
        tf_fail_log(TF_VOLTAGE_TEST, 0xFF, -1);
        return 1;
    }
    for (i = 0; i < 4; i++) {
        if (s_mv[i] < vmin[i] || s_mv[i] > vmax[i]) {
            tf_fail_log(TF_VOLTAGE_TEST, i, (s16)(s_mv[i] / 10));
            fails++;
        }
    }
""", """static u8 volt_check_once(void)
{
#if !TF_BASIC_FLOW
    static const s32 vmin[4] = { V_BUS_MIN, V_12_MIN, V_5_MIN, V_3V3_MIN };
    static const s32 vmax[4] = { V_BUS_MAX, V_12_MAX, V_5_MAX, V_3V3_MAX };
    u8 i;
#endif
    u8 fails = 0;

    if (!ads131_read_mv(s_mv)) {
        tf_fail_log(TF_VOLTAGE_TEST, 0xFF, -1);
        return 1;
    }
#if !TF_BASIC_FLOW
    for (i = 0; i < 4; i++) {
        if (s_mv[i] < vmin[i] || s_mv[i] > vmax[i]) {
            tf_fail_log(TF_VOLTAGE_TEST, i, (s16)(s_mv[i] / 10));
            fails++;
        }
    }
#endif
""")
replace(flow, """        /* 电压窗口与报警字判定 */
        if (g_jig_rt.bus_vol < DUT_VOL_MIN || g_jig_rt.bus_vol > DUT_VOL_MAX) {
            tf_fail_log(s_state, 26, (s16)g_jig_rt.bus_vol);
        }
        if (g_jig_rt.cpu_vol < DUT_CPU_MIN || g_jig_rt.cpu_vol > DUT_CPU_MAX) {
            tf_fail_log(s_state, 32, (s16)g_jig_rt.cpu_vol);
        }
        if (g_jig_rt.warn != 0) {
            tf_fail_log(s_state, 0xFD, (s16)g_jig_rt.warn);   /* 报警字置位 */
        }
""", """#if !TF_BASIC_FLOW
        /* 完整流程才判电压窗口与报警字；基本版仅回读显示。 */
        if (g_jig_rt.bus_vol < DUT_VOL_MIN || g_jig_rt.bus_vol > DUT_VOL_MAX) {
            tf_fail_log(s_state, 26, (s16)g_jig_rt.bus_vol);
        }
        if (g_jig_rt.cpu_vol < DUT_CPU_MIN || g_jig_rt.cpu_vol > DUT_CPU_MAX) {
            tf_fail_log(s_state, 32, (s16)g_jig_rt.cpu_vol);
        }
        if (g_jig_rt.warn != 0) {
            tf_fail_log(s_state, 0xFD, (s16)g_jig_rt.warn);
        }
#endif
""")
replace(flow, """        tf_goto(TF_MOTOR_TEST);
    }
    if (s_tick >= TMO_DATA_ACQ) {
        tf_fail_log(s_state, 0xFF, -4);
        tf_goto(TF_MOTOR_TEST);                          /* 判定类：继续 */
    }
""", """#if TF_BASIC_FLOW
        tf_goto(TF_RESULT);                            /* 基本版不做电机实测 */
#else
        tf_goto(TF_MOTOR_TEST);
#endif
    }
    if (s_tick >= TMO_DATA_ACQ) {
        tf_fail_log(s_state, 0xFF, -4);
#if TF_BASIC_FLOW
        tf_goto(TF_RESULT);
#else
        tf_goto(TF_MOTOR_TEST);
#endif
    }
""")
replace(flow, """    if (s_key1_evt || s_key2_evt) {                      /* 任意键结束 */
        s_key1_evt = s_key2_evt = 0;
        tf_goto(TF_POWER_OFF);
    }
""", """    if (s_key1_evt || s_key2_evt
#if TF_BASIC_FLOW
        || s_tick >= TMO_RESULT_HOLD                  /* 基本版自动安全收尾 */
#endif
       ) {
        s_key1_evt = s_key2_evt = 0;
        tf_goto(TF_POWER_OFF);
    }
""")
replace(flow, """static void st_power_off(void)
{
    if (s_tick == 1) {
        act_powerkey(0);
        act_mb_power(0);                                 /* 断继电器 */
        vgus_set_page(VGUS_PAGE_MAIN);
    }
    /* 放电确认：母线 < 安全电压（ACT_DISCHG 由硬件自动放电，MCU 回读） */
    if ((s_tick % 50) == 0) {
        (void)ads131_read_mv(s_mv);
        if (s_mv[ADS131_CH_BUS] < V_SAFE_MV) {
            tf_goto(TF_WAIT_BOARD);
            return;
        }
    }
    if (s_tick >= TMO_DISCHG) {                          /* 放电超时：提示人工 */
        tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
        buzz_set(10, 10, 5);
        tf_goto(TF_WAIT_BOARD);                          /* 提示文案由屏区分 */
    }
}
""", """static void st_power_off(void)
{
    if (s_tick == 1) {
        act_powerkey(0);
        act_mb_power(0);                                 /* PC15：立即断继电器 */
        key_led(1, 0); key_led(2, 0); key_led(3, 0);
        vgus_set_page(VGUS_PAGE_MAIN);
    }
#if TF_BASIC_FLOW
    /* PD0 完成电平尚未由人工确认，只显示原始状态，不宣称放电合格。 */
    if (s_tick == 1 || (s_tick % 50) == 0) {
        vgus_write_text(VP_DUT_WARN,
                        act_dischg_state() ? "放电=1" : "放电=0", 16);
    }
    if (s_tick >= TMO_DISCHG_OBSERVE) {
        s_key1_evt = s_key2_evt = 0;                   /* 防止断电期间按键引起自启动 */
        tf_goto(TF_WAIT_BOARD);
    }
#else
    if ((s_tick % 50) == 0) {
        (void)ads131_read_mv(s_mv);
        if (s_mv[ADS131_CH_BUS] < V_SAFE_MV) {
            tf_goto(TF_WAIT_BOARD);
            return;
        }
    }
    if (s_tick >= TMO_DISCHG) {
        tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
        buzz_set(10, 10, 5);
        tf_goto(TF_WAIT_BOARD);
    }
#endif
}
""")

replace("mbtoolcode/app_motor_control/source/app/test_flow.h", """ *  状态序列：
 *    SELF_CHECK → WAIT_BOARD → PRE_CHECK → POWER_ON → BOOT_DUT
 *    → VOLTAGE_TEST → COMM_TEST → DATA_ACQ → MOTOR_TEST
 *    → RESULT → POWER_OFF → WAIT_BOARD ...
 *  任意状态 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机
""", """ *  基本版状态序列（枚举值保持不变）：
 *    自检 → 等待启动 → 上电前 ADC 留样 → PC15 继电器供电
 *    → PC14 上电键确认并松开 → PC13 模拟开机 → 四路 ADC 留样
 *    → 串口握手与数据交互 → 结果 → 断电并观察 PD0 → 等待启动
 *  基本版不进入电机测试，不按未校准的模拟量门限判合格。
 *  测试中途 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机。
""")
replace("mbtoolcode/app_motor_control/source/HAL/board.h", """ * MCU_ACT_ON     PC14 输入：被测板已启动检测（A->B 方向）""", """ * MCU_ACT_ON     PC14 输入：治具“上电”按键检测（A->B 方向，低有效）""")
replace("mbtoolcode/app_motor_control/source/HAL/board.h", """u8   act_dut_online(void);  /* 读 ACT_ON：被测板是否已启动 */""", """u8   act_dut_online(void);  /* 读 ACT_ON：1=上电键按下（低有效），函数名暂保留 */""")
replace("mbtoolcode/app_motor_control/source/HAL/board.c", """    /* 实测：上电按键按下将 PC14 拉低，因此“已启动”为低有效。 */""", """    /* 实测：治具“上电”按键按下将 PC14 拉低；函数名为兼容现有调用暂保留。 */""")
replace("mbtoolcode/app_motor_control/source/config/app_cfg.h", """#define APP_VER_PATCH\t17""", """#define APP_VER_PATCH\t18""")
