# -*- coding: utf-8 -*-
"""Apply the 2026-12-23 single-step debug-flow edits to GB18030 C sources."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "mbtoolcode" / "app_motor_control" / "source"
BOOT_MAIN = ROOT / "mbtoolcode" / "STM32F10x_IAP_combo_bigpack" / "src" / "main.c"


def edit(path, replacements):
    data = path.read_bytes()
    text = data.decode("gb18030")
    nl = "\r\n" if "\r\n" in text else "\n"
    for index, (old, new) in enumerate(replacements, 1):
        old = old.replace("\n", nl)
        new = new.replace("\n", nl)
        count = text.count(old)
        if count == 0 and text.count(new) == 1:
            print(f"already applied {path.name} replacement {index}")
            continue
        if count != 1:
            raise RuntimeError(f"{path} replacement {index}: expected 1 match, got {count}")
        text = text.replace(old, new, 1)
    path.write_bytes(text.encode("gb18030"))
    print(f"updated {path.relative_to(ROOT)} ({len(replacements)} replacements)")


edit(APP / "HAL" / "board.h", [
    ("""  * @brief   治具主板引脚定义与板级接口（依据 SCH_Schematic1_2024-09-01，
  *          已按"网络名在引脚线上方"规则逐坐标核对 V2.0）
  *          MCU: GD32F103RCT6 (LQFP64)""",
     """  * @brief   治具主板引脚定义与板级接口（依据 2026-12-23 最新网表及功能确认）
  *          调试版：PC15/PD0 因 U21 方向反，固定下拉输入，不作输出。
  *          MCU: GD32F103RCT6 (LQFP64)"""),
    (""" * CLKIN=PC5（无定时器通道，采样突发期内软件翻转）""",
     """ * CLKIN=PC5（TIM4 update + DMA1_CH7 连续产生约 2MHz 时钟）"""),
    ("""/* ================= 上电/放电控制与检测（经 U20/U21 隔离） ===============
 * MCU_ACT_SW     PC13 输出：模拟被测板开机键（B->A 方向）
 * MCU_ACT_ON     PC14 输入：治具“上电”按键检测（A->B 方向，低有效）
 * MCU_ACT_MB_ON  PC15 输出：被测板通电控制（B->A 方向）
 * MCU_ACT_DISCHG PD0  输入：放电状态回读（A->B 方向，需 PD0 重映射）      */""",
     """/* ================= 上电控制及暂不可用输出（经 U20/U21 隔离） ============
 * MCU_ACT_SW     PC13 输出：被测主板供电继电器，高有效。
 * MCU_ACT_ON     PC14 输入：治具“上电”按键检测，低有效。
 * MCU_ACT_MB_ON  PC15 目标为主板开机键输出，但 U21 方向反，调试版固定下拉输入。
 * MCU_ACT_DISCHG PD0  目标为放电输出，但 U21 方向反，调试版固定下拉输入。 */"""),
    ("""#define KEY3_LED_PIN    GPIO_Pin_13

/* ================= 板级接口函数 ================= */""",
     """#define KEY3_LED_PIN    GPIO_Pin_13

/* ================= 专用测试键灯组合（经 U26 隔离） ===================== */
#define TEST_KEY_PORT     GPIOC
#define TEST_KEY_PIN      GPIO_Pin_2
#define TEST_LED_PORT     GPIOC
#define TEST_LED_PIN      GPIO_Pin_1

/* ================= 板级接口函数 ================= */"""),
    ("""/* 上电控制 */
void act_mb_power(u8 on);   /* 1=继电器吸合给被测板通电 */
void act_powerkey(u8 press);/* 1=模拟按下被测板开机键 */
u8   act_dut_online(void);  /* 读 ACT_ON：1=上电键按下（低有效），函数名暂保留 */
u8   act_dischg_state(void);/* 读 ACT_DISCHG 放电状态 */

/* 面板按键（低有效，返回 1=按下）与按键灯 */""",
     """/* 上电控制：PC13 主供电；PC15 在调试硬件上禁止输出。 */
void act_mb_power(u8 on);   /* 1=PC13 继电器吸合给被测板通电 */
void act_powerkey(u8 press);/* 调试版空操作：PC15 保持下拉输入 */
u8   act_dut_online(void);  /* 读 PC14：1=上电键按下，兼容旧函数名 */
u8   act_dischg_state(void);/* 只读 PD0 下拉输入原始电平，不代表放电完成 */

/* 专用测试键（低有效）与测试键灯 */
u8   test_key_read(void);
void test_key_led(u8 on);

/* 面板按键（低有效，返回 1=按下）与按键灯 */"""),
])

edit(APP / "HAL" / "board.c", [
    ("""    /* 先预置全部危险输出和按键灯为低，再切换输出模式，避免启动毛刺。 */
    GPIO_ResetBits(GPIOC, ACT_SW_PIN | ACT_MBON_PIN | KEY1_LED_PIN);
    GPIO_ResetBits(GPIOB, KEY2_LED_PIN | KEY3_LED_PIN);""",
     """    /* 先预置输出/上下拉所需 ODR，再切换模式，避免启动毛刺。
       PC15/PD0 的 ODR=0 在随后的 IPD 配置中选择下拉。 */
    GPIO_ResetBits(GPIOC, ACT_SW_PIN | ACT_MBON_PIN | KEY1_LED_PIN | TEST_LED_PIN);
    GPIO_ResetBits(GPIOB, KEY2_LED_PIN | KEY3_LED_PIN);
    GPIO_ResetBits(ACT_DISCHG_PORT, ACT_DISCHG_PIN);"""),
    ("""    /* MCU_ACT_SW(PC13)、MCU_ACT_MB_ON(PC15)：输出，默认无效（低） */
    GPIO_InitStructure.GPIO_Pin = ACT_SW_PIN | ACT_MBON_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);
    GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);
    GPIO_ResetBits(ACT_MBON_PORT, ACT_MBON_PIN);""",
     """    /* MCU_ACT_SW(PC13)：主板供电继电器输出，默认断开。
       PC15 不在输出组中配置，下面固定为下拉输入。 */
    GPIO_InitStructure.GPIO_Pin = ACT_SW_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);
    GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);"""),
    ("""    /* 按键指示灯：PC7、PB15、PB13，默认灭 */
    GPIO_InitStructure.GPIO_Pin = KEY1_LED_PIN;
    GPIO_Init(KEY1_LED_PORT, &GPIO_InitStructure);""",
     """    /* 三组按键灯及专用测试键灯，默认灭 */
    GPIO_InitStructure.GPIO_Pin = KEY1_LED_PIN | TEST_LED_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);"""),
    ("""    GPIO_ResetBits(KEY1_LED_PORT, KEY1_LED_PIN);
    GPIO_ResetBits(KEY2_LED_PORT, KEY2_LED_PIN);""",
     """    GPIO_ResetBits(KEY1_LED_PORT, KEY1_LED_PIN);
    GPIO_ResetBits(TEST_LED_PORT, TEST_LED_PIN);
    GPIO_ResetBits(KEY2_LED_PORT, KEY2_LED_PIN);"""),
    ("""    /* ---- 输入 ---- */
    /* ACT_ON(PC14)、ACT_DISCHG(PD0)：上拉输入 */
    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_IPU;
    GPIO_InitStructure.GPIO_Pin   = ACT_ON_PIN;
    GPIO_Init(ACT_ON_PORT, &GPIO_InitStructure);
    GPIO_InitStructure.GPIO_Pin   = ACT_DISCHG_PIN;
    GPIO_Init(ACT_DISCHG_PORT, &GPIO_InitStructure);

    /* 按键 KEY1(PC6)、KEY2(PB14)、KEY3(PB12)：上拉输入，低有效 */
    GPIO_InitStructure.GPIO_Pin = KEY1_PIN;
    GPIO_Init(KEY1_PORT, &GPIO_InitStructure);""",
     """    /* ---- 输入 ---- */
    /* ACT_ON(PC14)、测试键(PC2)：上拉输入，低有效。 */
    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_IPU;
    GPIO_InitStructure.GPIO_Pin   = ACT_ON_PIN | TEST_KEY_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);

    /* U21 两个通道方向反：PC15/PD0 仅作下拉输入待用，禁止推挽输出。 */
    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_IPD;
    GPIO_InitStructure.GPIO_Pin   = ACT_MBON_PIN;
    GPIO_Init(ACT_MBON_PORT, &GPIO_InitStructure);
    GPIO_InitStructure.GPIO_Pin   = ACT_DISCHG_PIN;
    GPIO_Init(ACT_DISCHG_PORT, &GPIO_InitStructure);

    /* 按键 KEY1(PC6)、KEY2(PB14)、KEY3(PB12)：上拉输入，低有效 */
    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_IPU;
    GPIO_InitStructure.GPIO_Pin = KEY1_PIN;
    GPIO_Init(KEY1_PORT, &GPIO_InitStructure);"""),
    ("""/* ================= 上电控制 ================= */
void act_mb_power(u8 on)
{
    if (on) GPIO_SetBits(ACT_MBON_PORT, ACT_MBON_PIN);
    else    GPIO_ResetBits(ACT_MBON_PORT, ACT_MBON_PIN);
}
void act_powerkey(u8 press)
{
    if (press) GPIO_SetBits(ACT_SW_PORT, ACT_SW_PIN);
    else       GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);
}""",
     """/* ================= 上电控制 ================= */
void act_mb_power(u8 on)
{
    /* 最新功能定义：PC13=主板供电继电器。 */
    if (on) GPIO_SetBits(ACT_SW_PORT, ACT_SW_PIN);
    else    GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);
}
void act_powerkey(u8 press)
{
    /* PC15 目标为主板开机键，但当前 U21 方向反；调试版严禁输出。 */
    (void)press;
}"""),
    ("""u8 act_dischg_state(void)
{
    return (GPIO_ReadInputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN) == Bit_SET) ? 1 : 0;
}

/* ================= 面板按键与按键灯 ================= */""",
     """u8 act_dischg_state(void)
{
    /* 仅供人工诊断观察 PD0 原始输入；调试版不驱动放电。 */
    return (GPIO_ReadInputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN) == Bit_SET) ? 1 : 0;
}

u8 test_key_read(void)
{
    return (GPIO_ReadInputDataBit(TEST_KEY_PORT, TEST_KEY_PIN) == Bit_RESET) ? 1u : 0u;
}

void test_key_led(u8 on)
{
    if (on) GPIO_SetBits(TEST_LED_PORT, TEST_LED_PIN);
    else    GPIO_ResetBits(TEST_LED_PORT, TEST_LED_PIN);
}

/* ================= 面板按键与按键灯 ================= */"""),
])

edit(APP / "app" / "test_flow.c", [
    ("""#include "jig_proto.h"
#include "vgus.h"

/* 基本标准流程：不做电机实测，不用尚未校准的模拟量门限判合格。
 * 保留完整流程代码，后续标定和放电电平确认后可通过此开关恢复。 */
#define TF_BASIC_FLOW       1""",
     """#include "jig_proto.h"
#include "vgus.h"
#include "usart_drv.h"

/* 单步调试流程：PC14 上电键→PC13 送电→人工开机→PC2 测试键→
 * 原生 0x9B/0xBB 通讯诊断→第 3 路键结束并断电。
 * PC15/PD0 因硬件方向反保持下拉输入；不做电机、ADC 判定或自动放电。 */
#define TF_BASIC_FLOW       1"""),
    ("""#define TMO_RESULT_HOLD   200  /* 基本版：结果显示 2s 后自动断电 */
#define TMO_DISCHG_OBSERVE 200 /* 基本版：断电后观察 PD0 原始电平 2s */""",
     """#define TMO_RESULT_HOLD   200  /* 完整流程备用；调试版结果不自动结束 */
#define TMO_DEBUG_OFF_HOLD 100 /* 调试版：断电提示保持 1s 后回待机 */"""),
    ("""static u8         s_key1_evt, s_key2_evt;  /* 按键事件（消抖后） */""",
     """static u8         s_key1_evt, s_key2_evt, s_key3_evt;
static u8         s_test_evt, s_power_evt;  /* 测试键、上电键按下沿（消抖后） */"""),
    ("""/* ---------------- 按键扫描（10ms，低有效，20ms 消抖） ---------------- */
static void key_scan(void)
{
    static u8 cnt[3], stable[3] = {0, 0, 0};
    u8 i, raw;

    for (i = 0; i < 3; i++) {
        raw = key_read((u8)(i + 1));
        if (raw != stable[i]) {
            if (++cnt[i] >= 2) {
                stable[i] = raw;
                cnt[i] = 0;
                if (raw) {                 /* 按下沿 */
                    if (i == 0) { s_key1_evt = 1; }
                    if (i == 1) { s_key2_evt = 1; }
                }
            }
        } else {
            cnt[i] = 0;
        }
    }
}""",
     """/* ---------------- 按键扫描（10ms，低有效，20ms 消抖） ---------------- */
static void key_scan(void)
{
    static u8 cnt[5], stable[5] = {0, 0, 0, 0, 0};
    u8 i, raw;

    for (i = 0; i < 5; i++) {
        if (i < 3)       { raw = key_read((u8)(i + 1)); }
        else if (i == 3) { raw = test_key_read(); }
        else             { raw = act_dut_online(); }
        if (raw != stable[i]) {
            if (++cnt[i] >= 2) {
                stable[i] = raw;
                cnt[i] = 0;
                if (raw) {                 /* 只产生按下沿，松开不会重复触发 */
                    if (i == 0) { s_key1_evt = 1; }
                    if (i == 1) { s_key2_evt = 1; }
                    if (i == 2) { s_key3_evt = 1; }
                    if (i == 3) { s_test_evt = 1; }
                    if (i == 4) { s_power_evt = 1; }
                }
            }
        } else {
            cnt[i] = 0;
        }
    }
}"""),
    ("""    act_powerkey(0);
    act_mb_power(0);
    key_led(1, 0); key_led(2, 0); key_led(3, 0);""",
     """    act_powerkey(0);
    act_mb_power(0);
    test_key_led(0);
    key_led(1, 0); key_led(2, 0); key_led(3, 0);"""),
    ("""    s_key1_evt = s_key2_evt = 0;

    s_manual = on ? 1u : 0u;""",
     """    s_key1_evt = s_key2_evt = s_key3_evt = 0;
    s_test_evt = s_power_evt = 0;

    s_manual = on ? 1u : 0u;"""),
    ("""    case TF_WAIT_BOARD:    return "请放置主板，按【启动】";
    case TF_PRE_CHECK:     return "上电前检查...";
    case TF_POWER_ON:      return "主板通电中...";
    case TF_BOOT_DUT:      return "主板启动中...";""",
     """#if TF_BASIC_FLOW
    case TF_WAIT_BOARD:    return "请按【上电】键送电";
    case TF_POWER_ON:      return "已送电，人工开机后按【测试】";
    case TF_COMM_TEST:     return "通讯诊断中...";
    case TF_RESULT:        return g_tf_fail.cnt ? "通讯失败，按第3路键断电" : "通讯成功，按第3路键结束";
    case TF_POWER_OFF:     return "正在断开主板供电...";
#endif
    case TF_WAIT_BOARD:    return "请放置主板，按【启动】";
    case TF_PRE_CHECK:     return "上电前检查...";
    case TF_POWER_ON:      return "主板通电中...";
    case TF_BOOT_DUT:      return "主板启动中...";"""),
    ("""#define TF_JIG_VER_TEXT   "JIG-1.0.19"     /* 治具固件版本（设置页 0x0168 显示） */""",
     """#define TF_JIG_VER_TEXT   "JIG-1.0.20"     /* 治具单步调试版（设置页 0x0168 显示） */"""),
    ("""        key_led(1, 1); key_led(2, 1); key_led(3, 1);
        if (!ok_adc)""",
     """        key_led(1, 1); key_led(2, 1); key_led(3, 1); test_key_led(1);
        if (!ok_adc)"""),
    ("""        key_led(1, 0); key_led(2, 0); key_led(3, 0);
        if (s_retry && g_vgus_ver)""",
     """        key_led(1, 0); key_led(2, 0); key_led(3, 0); test_key_led(0);
        if (s_retry && g_vgus_ver)"""),
    ("""static void st_wait_board(void)
{
    if ((s_tick % 50) == 0) { key_led(1, (s_tick / 50) & 1); }   /* KEY1 灯慢闪 */
    if (s_key1_evt) {
        s_key1_evt = 0;
        key_led(1, 1);
        jig_proto_init();                        /* 清上一轮缓存 */
        g_tf_fail.cnt = 0;
        ui_board_reset();                        /* 清屏上本轮数据区 */
        tf_goto(TF_PRE_CHECK);
    }
}""",
     """static void st_wait_board(void)
{
#if TF_BASIC_FLOW
    if (s_power_evt) {
        s_power_evt = 0;
        s_test_evt = 0;
        jig_proto_init();
        g_tf_fail.cnt = 0;
        ui_board_reset();
        act_mb_power(1);                         /* PC13：吸合主板供电继电器 */
        test_key_led(1);
        tf_goto(TF_POWER_ON);                    /* 等人工开机及 PC2 测试键 */
    }
#else
    if ((s_tick % 50) == 0) { key_led(1, (s_tick / 50) & 1); }
    if (s_key1_evt) {
        s_key1_evt = 0;
        key_led(1, 1);
        jig_proto_init();
        g_tf_fail.cnt = 0;
        ui_board_reset();
        tf_goto(TF_PRE_CHECK);
    }
#endif
}"""),
    ("""static void st_power_on(void)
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
        if (!s_retry) {
            s_retry = 1;
            vgus_write_text(VP_STATE_TEXT, "上电键已确认，请松开", 32);
        }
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
}""",
     """static void st_power_on(void)
{
#if TF_BASIC_FLOW
    /* PC13 已在 WAIT_BOARD 吸合；这里只等人工开机后的测试键，不操作 PC15。 */
    if (s_test_evt) {
        s_test_evt = 0;
        drv_rx_flush(&g_rx_mb);
        jig_proto_init();
        g_tf_fail.cnt = 0;
        tf_goto(TF_COMM_TEST);
    }
#else
    if (s_tick == 1) { act_mb_power(1); }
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
}"""),
    ("""static void st_boot_dut(void)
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
}""",
     """static void st_boot_dut(void)
{
#if TF_BASIC_FLOW
    /* 调试版由外部人工开机，不进入模拟开机输出流程。 */
    tf_goto(TF_COMM_TEST);
#else
    if (s_tick == 1)            { act_powerkey(1); }
    if (s_tick == TMO_POWERKEY) { act_powerkey(0); }
    if (act_dut_online()) {
        tf_goto(TF_VOLTAGE_TEST);
    }
    if (s_tick >= TMO_BOOT_DUT) {
        tf_fail_log(s_state, 0xFE, -2);
        tf_goto(TF_POWER_OFF);
    }
#endif
}"""),
    ("""static void st_comm_test(void)
{
    if (s_tick == 1) { jig_send_handshake(); }
    if (g_jig_hs.ok) {
        char mt[18];
        tf_model_text(mt);
        vgus_write_text(VP_DUT_MODEL, mt, 16);           /* 主页+设置页 机型 */
        tf_goto(TF_DATA_ACQ);
        return;
    }
    if (s_tick >= TMO_COMM_ONCE) {                       /* 1s 无应答重发 */
        if (++s_retry >= TMO_COMM_RETRY) {
            tf_fail_log(s_state, 0xFF, -3);              /* 通信失败：后续依赖项未测 */
            tf_goto(TF_RESULT);                          /* 跳 RESULT，见方案 §3.2 */
        } else {
            s_tick = 0;
            jig_send_handshake();
        }
    }
}""",
     """static void st_comm_test(void)
{
    if (s_tick == 1) {
#if TF_BASIC_FLOW
        jig_send_ver_req();                              /* 主板原生 0x9B */
#else
        jig_send_handshake();
#endif
    }
    if (g_jig_hs.ok) {
        char mt[18];
        tf_model_text(mt);
        vgus_write_text(VP_DUT_MODEL, mt, 16);
#if TF_BASIC_FLOW
        tf_goto(TF_RESULT);                              /* 仅通讯诊断，等待第 3 路键 */
#else
        tf_goto(TF_DATA_ACQ);
#endif
        return;
    }
    if (s_tick >= TMO_COMM_ONCE) {
        if (++s_retry >= TMO_COMM_RETRY) {
            tf_fail_log(s_state, 0xFF, -3);
            tf_goto(TF_RESULT);
        } else {
            s_tick = 0;
#if TF_BASIC_FLOW
            jig_send_ver_req();
#else
            jig_send_handshake();
#endif
        }
    }
}"""),
    ("""    if (s_key1_evt || s_key2_evt
#if TF_BASIC_FLOW
        || s_tick >= TMO_RESULT_HOLD                  /* 基本版自动安全收尾 */
#endif
       ) {
        s_key1_evt = s_key2_evt = 0;
        tf_goto(TF_POWER_OFF);
    }""",
     """#if !TF_BASIC_FLOW
    if (s_key1_evt || s_key2_evt) {
        s_key1_evt = s_key2_evt = 0;
        tf_goto(TF_POWER_OFF);
    }
#endif
    /* 调试版：结果保持，只能由第 3 路键结束，不自动断电。 */"""),
    ("""static void st_power_off(void)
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
}""",
     """static void st_power_off(void)
{
    if (s_tick == 1) {
        act_powerkey(0);                                 /* 调试版空操作 */
        act_mb_power(0);                                 /* PC13：立即断开主板供电 */
        test_key_led(0);
        key_led(1, 0); key_led(2, 0); key_led(3, 0);
        vgus_set_page(VGUS_PAGE_MAIN);
    }
#if TF_BASIC_FLOW
    /* PD0 保持下拉输入；本调试版不放电、不显示虚假放电状态。 */
    if (s_tick >= TMO_DEBUG_OFF_HOLD) {
        s_key1_evt = s_key2_evt = s_key3_evt = 0;
        s_test_evt = s_power_evt = 0;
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
}"""),
    ("""void test_flow_key(u8 idx)
{
    if (idx == 1)      { s_key1_evt = 1; }
    else if (idx == 2) { s_key2_evt = 1; }
}""",
     """void test_flow_key(u8 idx)
{
    if (idx == 1)      { s_test_evt = 1; }   /* 屏“开始测试”复用 PC2 测试键 */
    else if (idx == 2) { s_key2_evt = 1; }
    else if (idx == 3) { s_key3_evt = 1; }
}"""),
    ("""    s_key1_evt = s_key2_evt = 0;
    g_tf_fail.cnt = 0;""",
     """    s_key1_evt = s_key2_evt = s_key3_evt = 0;
    s_test_evt = s_power_evt = 0;
    g_tf_fail.cnt = 0;"""),
    ("""    /* 全局取消：KEY2 在测试中途按下 → 安全收尾（RESULT/POWER_OFF 除外） */
    if (s_key2_evt &&""",
     """    /* 第 3 路键：结束当前调试/测试并立即进入断电收尾。 */
    if (s_key3_evt &&
        s_state != TF_SELF_CHECK && s_state != TF_SELF_ERR &&
        s_state != TF_WAIT_BOARD && s_state != TF_POWER_OFF) {
        s_key3_evt = 0;
#if !TF_BASIC_FLOW
        jig_send_stop();
#endif
        tf_goto(TF_POWER_OFF);
        return;
    }

    /* 全局取消：KEY2 在测试中途按下 → 安全收尾（RESULT/POWER_OFF 除外） */
    if (s_key2_evt &&"""),
    ("""        s_key2_evt = 0;
        jig_send_stop();                                 /* 电机急停 */
        tf_goto(TF_POWER_OFF);""",
     """        s_key2_evt = 0;
#if !TF_BASIC_FLOW
        jig_send_stop();
#endif
        tf_goto(TF_POWER_OFF);"""),
])

edit(APP / "app" / "test_flow.h", [
    ("""  *  基本版状态序列（枚举值保持不变）：
  *    自检 → 等待启动 → 上电前 ADC 留样 → PC15 继电器供电
  *    → PC14 上电键确认并松开 → PC13 模拟开机 → 四路 ADC 留样
  *    → 串口握手与数据交互 → 结果 → 断电并观察 PD0 → 等待启动
  *  基本版不进入电机测试，不按未校准的模拟量门限判合格。
  *  测试中途 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机。""",
     """  *  单步调试版状态序列（枚举值保持不变）：
  *    自检 → PC14 上电键 → PC13 继电器送电 → 外部人工开机
  *    → PC2 测试键/屏“开始测试” → 原生 0x9B/0xBB 通讯诊断
  *    → 第 3 路键结束 → PC13 断电 → 等待上电键。
  *  PC15/PD0 固定下拉输入；不做电机、ADC 判定或自动放电。
  *  测试中途 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机。"""),
    ("""    TF_WAIT_BOARD,       /* 等待放板，KEY1 启动 */""",
     """    TF_WAIT_BOARD,       /* 调试版等待 PC14 上电键 */"""),
    ("""    TF_BOOT_DUT,         /* 模拟开机键，启动被测板 */""",
     """    TF_BOOT_DUT,         /* 完整流程备用；调试版由外部人工开机 */"""),
    ("""    TF_POWER_OFF,        /* 断电+放电 */""",
     """    TF_POWER_OFF,        /* 调试版仅断 PC13 主供电 */"""),
    ("""void        test_flow_ui_reload(void);        /* 注入按键事件：1=KEY1 2=KEY2（触摸键复用实体键语义） */""",
     """void        test_flow_ui_reload(void);        /* 1=测试键 2=KEY2 3=KEY3 */"""),
])

edit(APP / "app" / "host_link.c", [
    ("""    act_powerkey(0);
    key_led(1, 0); key_led(2, 0); key_led(3, 0);""",
     """    act_powerkey(0);
    test_key_led(0);
    key_led(1, 0); key_led(2, 0); key_led(3, 0);"""),
    ("""    case 1: act_mb_power(on); break;           /* 主电源继电器 */
    case 2: act_powerkey(on); break;           /* 被测板开机键 */
    case 3: key_led(1, on); break;
    case 4: key_led(2, on); break;
    case 5: key_led(3, on); break;""",
     """    case 1: act_mb_power(on); break;           /* PC13 主板供电继电器 */
    case 2: return 0;                            /* PC15 方向反，调试版禁止输出 */
    case 3: key_led(1, on); break;
    case 4: key_led(2, on); break;
    case 5: key_led(3, on); break;
    case 6: test_key_led(on); break;             /* PC1 测试键灯 */"""),
    ("""        out[1] = (u8)(key_read(1) | (key_read(2) << 1) | (key_read(3) << 2));""",
     """        out[1] = (u8)(key_read(1) | (key_read(2) << 1) | (key_read(3) << 2) |
                      (test_key_read() << 3));"""),
    ("""        if (GPIO_ReadOutputDataBit(ACT_MBON_PORT, ACT_MBON_PIN)) out[4] |= 0x01u;
        if (GPIO_ReadOutputDataBit(ACT_SW_PORT, ACT_SW_PIN)) out[4] |= 0x02u;
        if (GPIO_ReadOutputDataBit(KEY1_LED_PORT, KEY1_LED_PIN)) out[4] |= 0x04u;
        if (GPIO_ReadOutputDataBit(KEY2_LED_PORT, KEY2_LED_PIN)) out[4] |= 0x08u;
        if (GPIO_ReadOutputDataBit(KEY3_LED_PORT, KEY3_LED_PIN)) out[4] |= 0x10u;""",
     """        if (GPIO_ReadOutputDataBit(ACT_SW_PORT, ACT_SW_PIN)) out[4] |= 0x01u;
        /* bit1 保留为 0：PC15 是下拉输入，不再作为开机键输出回读。 */
        if (GPIO_ReadOutputDataBit(KEY1_LED_PORT, KEY1_LED_PIN)) out[4] |= 0x04u;
        if (GPIO_ReadOutputDataBit(KEY2_LED_PORT, KEY2_LED_PIN)) out[4] |= 0x08u;
        if (GPIO_ReadOutputDataBit(KEY3_LED_PORT, KEY3_LED_PIN)) out[4] |= 0x10u;
        if (GPIO_ReadOutputDataBit(TEST_LED_PORT, TEST_LED_PIN)) out[4] |= 0x20u;"""),
])

edit(APP / "config" / "app_cfg.h", [
    ("#define APP_VER_PATCH\t19", "#define APP_VER_PATCH\t20"),
])

edit(BOOT_MAIN, [
    ("""	/* 治具没有电源自锁；仅固定必要的安全输出，PC14 等其他 IO 保持复位态。 */
	GPIO_InitTypeDef GPIO_InitStructure;
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB | RCC_APB2Periph_GPIOC, ENABLE);

	/* 先写低 ODR 再切换推挽输出：PC13 开机键、PC15 继电器、三路灯全部无效。 */
	GPIO_ResetBits(GPIOC, GPIO_Pin_13 | GPIO_Pin_15 | GPIO_Pin_7);
	GPIO_ResetBits(GPIOB, GPIO_Pin_13 | GPIO_Pin_15);
	GPIO_StructInit(&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_Out_PP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_2MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15 | GPIO_Pin_7;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_10MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15;
	GPIO_Init(GPIOB, &GPIO_InitStructure);
	return;""",
     """	/* PC13=主供电输出保持断开；PC15/PD0 因 U21 方向反固定下拉输入。 */
	GPIO_InitTypeDef GPIO_InitStructure;
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB | RCC_APB2Periph_GPIOC |
	                       RCC_APB2Periph_GPIOD | RCC_APB2Periph_AFIO, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_PD01, ENABLE);

	GPIO_ResetBits(GPIOC, GPIO_Pin_13 | GPIO_Pin_15 | GPIO_Pin_7);
	GPIO_ResetBits(GPIOB, GPIO_Pin_13 | GPIO_Pin_15);
	GPIO_ResetBits(GPIOD, GPIO_Pin_0);
	GPIO_StructInit(&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_Out_PP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_2MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_7;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_10MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15;
	GPIO_Init(GPIOB, &GPIO_InitStructure);

	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IPD;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_15;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_Init(GPIOD, &GPIO_InitStructure);
	return;"""),
])

print("single-step debug source patch complete")
