# -*- coding: utf-8 -*-
"""一次性应用 v1.0.21 自动流程补丁；源码为 GB18030。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(rel):
    return (ROOT / rel).read_text(encoding="gb18030")


def save(rel, text):
    (ROOT / rel).write_text(text, encoding="gb18030", newline="")


def replace_exact(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise RuntimeError("%s 锚点数量 %d != 1" % (label, count))
    return text.replace(old, new, 1)


def replace_block(text, start, end, new, label):
    a = text.find(start)
    b = text.find(end, a + len(start)) if a >= 0 else -1
    if a < 0 or b < 0:
        raise RuntimeError("%s 找不到块边界" % label)
    return text[:a] + new + text[b:]


BOARD_H = "mbtoolcode/app_motor_control/source/HAL/board.h"
BOARD_C = "mbtoolcode/app_motor_control/source/HAL/board.c"
FLOW_C = "mbtoolcode/app_motor_control/source/app/test_flow.c"
FLOW_H = "mbtoolcode/app_motor_control/source/app/test_flow.h"
HOST_C = "mbtoolcode/app_motor_control/source/app/host_link.c"
CFG_H = "mbtoolcode/app_motor_control/source/config/app_cfg.h"
BOOT_C = "mbtoolcode/STM32F10x_IAP_combo_bigpack/src/main.c"

if "APP_VER_PATCH\t21" in load(CFG_H):
    raise SystemExit("已是 v1.0.21，不重复应用补丁")

# ---------------- board.h ----------------
s = load(BOARD_H)
s = replace_exact(s,
""" *          调试版：PC15/PD0 因 U21 方向反，固定下拉输入，不作输出。""",
""" *          最新 PCB 已确认：PC15/PD0 均为 MCU 输出，默认低电平关闭。""", "board.h 标题")
s = replace_exact(s,
"""/* ================= 上电控制及暂不可用输出（经 U20/U21 隔离） ============
 * MCU_ACT_SW     PC13 输出：被测主板供电继电器，高有效。
 * MCU_ACT_ON     PC14 输入：治具“上电”按键检测，低有效。
 * MCU_ACT_MB_ON  PC15 目标为主板开机键输出，但 U21 方向反，调试版固定下拉输入。
 * MCU_ACT_DISCHG PD0  目标为放电输出，但 U21 方向反，调试版固定下拉输入。 */""",
"""/* ================= 上电、开机及残电排放（经 U20/U21 隔离） ============
 * MCU_ACT_SW     PC13 输出：被测主板供电继电器，高有效。
 * MCU_ACT_ON     PC14 输入：治具“上电”按键检测，低有效。
 * MCU_ACT_MB_ON  PC15 输出：被测主板开机键，高有效，通讯建立后释放。
 * MCU_ACT_DISCHG PD0  输出：残电排放，高有效；仅断主供电后开启。 */""", "board.h 引脚注释")
s = replace_exact(s,
"""/* 上电控制：PC13 主供电；PC15 在调试硬件上禁止输出。 */
void act_mb_power(u8 on);   /* 1=PC13 继电器吸合给被测板通电 */
void act_powerkey(u8 press);/* 调试版空操作：PC15 保持下拉输入 */
u8   act_dut_online(void);  /* 读 PC14：1=上电键按下，兼容旧函数名 */
u8   act_dischg_state(void);/* 只读 PD0 下拉输入原始电平，不代表放电完成 */""",
"""/* 上电控制：PC13 主供电、PC15 开机键、PD0 残电排放，均高有效。 */
void act_mb_power(u8 on);   /* 1=PC13 继电器吸合给被测板通电 */
void act_powerkey(u8 press);/* 1=PC15 按住主板开机键，0=释放 */
u8   act_dut_online(void);  /* 读 PC14：1=上电键按下，兼容旧函数名 */
void act_discharge(u8 on);  /* 1=PD0 开启残电排放，0=关闭 */
u8   act_dischg_state(void);/* 读 PD0 输出寄存器，不代表放电已完成 */""", "board.h 接口")
save(BOARD_H, s)

# ---------------- board.c ----------------
s = load(BOARD_C)
s = replace_exact(s,
"""    /* 先预置输出/上下拉所需 ODR，再切换模式，避免启动毛刺。
       PC15/PD0 的 ODR=0 在随后的 IPD 配置中选择下拉。 */""",
"""    /* 先预置输出 ODR=0，再切换推挽模式，避免继电器/开机键/放电启动毛刺。 */""", "board.c ODR")
s = replace_exact(s,
"""    /* MCU_ACT_SW(PC13)：主板供电继电器输出，默认断开。
       PC15 不在输出组中配置，下面固定为下拉输入。 */
    GPIO_InitStructure.GPIO_Pin = ACT_SW_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);
    GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);""",
"""    /* PC13 主供电、PC15 开机键、PD0 放电：全部默认低电平关闭。 */
    GPIO_InitStructure.GPIO_Pin = ACT_SW_PIN | ACT_MBON_PIN;
    GPIO_Init(GPIOC, &GPIO_InitStructure);
    GPIO_ResetBits(ACT_SW_PORT, ACT_SW_PIN);
    GPIO_ResetBits(ACT_MBON_PORT, ACT_MBON_PIN);
    GPIO_InitStructure.GPIO_Pin = ACT_DISCHG_PIN;
    GPIO_Init(ACT_DISCHG_PORT, &GPIO_InitStructure);
    GPIO_ResetBits(ACT_DISCHG_PORT, ACT_DISCHG_PIN);""", "board.c 输出初始化")
s = replace_exact(s,
"""    /* U21 两个通道方向反：PC15/PD0 仅作下拉输入待用，禁止推挽输出。 */
    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_IPD;
    GPIO_InitStructure.GPIO_Pin   = ACT_MBON_PIN;
    GPIO_Init(ACT_MBON_PORT, &GPIO_InitStructure);
    GPIO_InitStructure.GPIO_Pin   = ACT_DISCHG_PIN;
    GPIO_Init(ACT_DISCHG_PORT, &GPIO_InitStructure);

""", "", "board.c 删除下拉输入")
s = replace_exact(s,
"""void act_powerkey(u8 press)
{
    /* PC15 目标为主板开机键，但当前 U21 方向反；调试版严禁输出。 */
    (void)press;
}""",
"""void act_powerkey(u8 press)
{
    /* PC15=被测主板开机键，高有效。 */
    if (press) GPIO_SetBits(ACT_MBON_PORT, ACT_MBON_PIN);
    else       GPIO_ResetBits(ACT_MBON_PORT, ACT_MBON_PIN);
}""", "board.c 开机键")
s = replace_exact(s,
"""u8 act_dischg_state(void)
{
    /* 仅供人工诊断观察 PD0 原始输入；调试版不驱动放电。 */
    return (GPIO_ReadInputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN) == Bit_SET) ? 1 : 0;
}""",
"""void act_discharge(u8 on)
{
    /* PD0=残电排放控制，高有效；只允许在主供电断开后由流程开启。 */
    if (on) GPIO_SetBits(ACT_DISCHG_PORT, ACT_DISCHG_PIN);
    else    GPIO_ResetBits(ACT_DISCHG_PORT, ACT_DISCHG_PIN);
}

u8 act_dischg_state(void)
{
    /* 回读输出状态，不把该位解释为残电已经排完。 */
    return (GPIO_ReadOutputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN) == Bit_SET) ? 1 : 0;
}""", "board.c 放电接口")
save(BOARD_C, s)

# ---------------- host_link.c ----------------
s = load(HOST_C)
s = replace_exact(s,
"""    act_mb_power(0);
    act_powerkey(0);
    test_key_led(0);""",
"""    act_mb_power(0);
    act_powerkey(0);
    act_discharge(0);
    test_key_led(0);""", "host 全停")
s = replace_exact(s,
"""    case 1: act_mb_power(on); break;           /* PC13 主板供电继电器 */
    case 2: return 0;                            /* PC15 方向反，调试版禁止输出 */
    case 3: key_led(1, on); break;
    case 4: key_led(2, on); break;
    case 5: key_led(3, on); break;
    case 6: test_key_led(on); break;             /* PC1 测试键灯 */""",
"""    case 1: act_mb_power(on); break;           /* PC13 主板供电继电器 */
    case 2: act_powerkey(on); break;             /* PC15 主板开机键 */
    case 3: key_led(1, on); break;
    case 4: key_led(2, on); break;
    case 5: key_led(3, on); break;
    case 6: test_key_led(on); break;             /* PC1 测试键灯 */
    case 7: act_discharge(on); break;            /* PD0 残电排放 */""", "host 输出 ID")
s = replace_exact(s,
"""        if (GPIO_ReadOutputDataBit(ACT_SW_PORT, ACT_SW_PIN)) out[4] |= 0x01u;
        /* bit1 保留为 0：PC15 是下拉输入，不再作为开机键输出回读。 */
        if (GPIO_ReadOutputDataBit(KEY1_LED_PORT, KEY1_LED_PIN)) out[4] |= 0x04u;""",
"""        if (GPIO_ReadOutputDataBit(ACT_SW_PORT, ACT_SW_PIN)) out[4] |= 0x01u;
        if (GPIO_ReadOutputDataBit(ACT_MBON_PORT, ACT_MBON_PIN)) out[4] |= 0x02u;
        if (GPIO_ReadOutputDataBit(KEY1_LED_PORT, KEY1_LED_PIN)) out[4] |= 0x04u;""", "host PC15 回读")
s = replace_exact(s,
"""        if (GPIO_ReadOutputDataBit(TEST_LED_PORT, TEST_LED_PIN)) out[4] |= 0x20u;
        s_manual_last_tick = OSTimeGet();""",
"""        if (GPIO_ReadOutputDataBit(TEST_LED_PORT, TEST_LED_PIN)) out[4] |= 0x20u;
        if (GPIO_ReadOutputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN)) out[4] |= 0x40u;
        s_manual_last_tick = OSTimeGet();""", "host PD0 回读")
save(HOST_C, s)

# ---------------- Boot ----------------
s = load(BOOT_C)
s = replace_block(s,
"#if defined(MODEM_ZZ_JIG)\n\t/* PC13=主供电输出保持断开；",
"#else\n    GPIO_InitTypeDef GPIO_InitStructure;",
"""#if defined(MODEM_ZZ_JIG)
	/* 最新 PCB 已确认输出方向：PC13/PC15/PD0 均默认低电平关闭。 */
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
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15 | GPIO_Pin_7;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_10MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15;
	GPIO_Init(GPIOB, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_Init(GPIOD, &GPIO_InitStructure);
	return;
""", "Boot LockInit")
save(BOOT_C, s)

# ---------------- test_flow.c ----------------
s = load(FLOW_C)
s = replace_exact(s,
"""/* 单步调试流程：PC14 上电键→PC13 送电→人工开机→PC2 测试键→
 * 原生 0x9B/0xBB 通讯诊断→第 3 路键结束并断电。
 * PC15/PD0 因硬件方向反保持下拉输入；不做电机、ADC 判定或自动放电。 */""",
"""/* 自动基础流程：PC14 上电键→PC13 送电→PC15 按住开机→
 * 原生 0x9B/0xBB 通讯建立后释放 PC15→四路模拟量展示→
 * PB12 第 3 路键→PC13 断电→PD0 残电排放→待机。
 * 不做电机测试或 ADC 合格门限判定；放电以母线安全电压/超时收尾。 */""", "flow 顶部")
s = replace_exact(s,
"""#define TMO_DEBUG_OFF_HOLD 100 /* 调试版：断电提示保持 1s 后回待机 */
""", "", "删除旧断电保持")
s = replace_exact(s,
"""    act_powerkey(0);
    act_mb_power(0);
    test_key_led(0);""",
"""    act_powerkey(0);
    act_mb_power(0);
    act_discharge(0);
    test_key_led(0);""", "flow 人工全停")
s = replace_block(s,
"const char *test_flow_state_text(void)",
"u8 test_flow_progress(void)",
"""const char *test_flow_state_text(void)
{
    switch (s_state) {
    case TF_SELF_CHECK:    return "治具自检中...";
    case TF_SELF_ERR:      return "治具自检失败！";
#if TF_BASIC_FLOW
    case TF_WAIT_BOARD:    return "请按【上电】键送电";
    case TF_PRE_CHECK:     return "上电前检查...";
    case TF_POWER_ON:      return "已送电，准备主板开机";
    case TF_BOOT_DUT:      return "正在触发主板开机键...";
    case TF_VOLTAGE_TEST:  return "模拟量展示中，按第3路键结束";
    case TF_COMM_TEST:     return "开机键保持，通讯诊断中...";
    case TF_DATA_ACQ:      return "模拟量展示中，按第3路键结束";
    case TF_MOTOR_TEST:    return "基础流程不执行电机测试";
    case TF_RESULT:        return "按第3路键结束";
    case TF_POWER_OFF:     return "已断电，残电排放中...";
#else
    case TF_WAIT_BOARD:    return "请放置主板，按【启动】";
    case TF_PRE_CHECK:     return "上电前检查...";
    case TF_POWER_ON:      return "主板通电中...";
    case TF_BOOT_DUT:      return "主板启动中...";
    case TF_VOLTAGE_TEST:  return "电压检查中...";
    case TF_COMM_TEST:     return "通信握手中...";
    case TF_DATA_ACQ:      return "读取主板数据...";
    case TF_MOTOR_TEST:    return "电机测试中，请勿触碰";
    case TF_RESULT:        return g_tf_fail.cnt ? "测试完成：不合格" : "测试完成：合格";
    case TF_POWER_OFF:     return "断电放电中...";
#endif
    default:               return "";
    }
}

""", "状态文本")
s = replace_exact(s, 'TF_JIG_VER_TEXT   "JIG-1.0.20"', 'TF_JIG_VER_TEXT   "JIG-1.0.21"', "屏版本")
s = replace_exact(s,
"""        act_mb_power(1);                         /* PC13：吸合主板供电继电器 */
        test_key_led(1);
        tf_goto(TF_POWER_ON);                    /* 等人工开机及 PC2 测试键 */""",
"""        act_mb_power(1);                         /* PC13：吸合主板供电继电器 */
        test_key_led(1);
        tf_goto(TF_POWER_ON);                    /* 电源稳定后自动触发 PC15 */""", "上电入口")
s = replace_block(s,
"static void st_power_on(void)",
"static void st_boot_dut(void)",
"""static void st_power_on(void)
{
#if TF_BASIC_FLOW
    /* PC13 已吸合，留 500ms 电源稳定时间，再自动按住 PC15 开机键。 */
    if (s_tick >= 50) { tf_goto(TF_BOOT_DUT); }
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
}

""", "POWER_ON")
s = replace_block(s,
"static void st_boot_dut(void)",
"/* 四路电压判定，返回失败项数（判定类失败：记录后继续） */",
"""static void st_boot_dut(void)
{
#if TF_BASIC_FLOW
    if (s_tick == 1) {
        act_powerkey(1);                         /* PC15 保持到通讯建立 */
        drv_rx_flush(&g_rx_mb);
        jig_proto_init();
        tf_goto(TF_COMM_TEST);
    }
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
}

""", "BOOT_DUT")
s = replace_block(s,
"static void st_voltage_test(void)",
"static void st_comm_test(void)",
"""static void st_voltage_test(void)
{
#if TF_BASIC_FLOW
    /* 通讯已建立，PC15 必须释放；每 200ms 展示四路电压，等待 PB12。 */
    if (s_tick == 1) { act_powerkey(0); }
    if (s_tick == 1 || (s_tick % 20) == 0) {
        (void)volt_check_once();                 /* 只展示，不做合格门限判定 */
    }
#else
    if (s_tick == 1) { (void)volt_check_once(); }
    if (s_tick >= 20) { tf_goto(TF_COMM_TEST); }
#endif
}

""", "VOLTAGE_TEST")
s = replace_block(s,
"static void st_comm_test(void)",
"static void st_data_acq(void)",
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
        act_powerkey(0);                               /* 通讯建立立即释放 PC15 */
        tf_goto(TF_VOLTAGE_TEST);                     /* 展示模拟量并等待 PB12 */
#else
        tf_goto(TF_DATA_ACQ);
#endif
        return;
    }
    if (s_tick >= TMO_COMM_ONCE) {
        if (++s_retry >= TMO_COMM_RETRY) {
            tf_fail_log(s_state, 0xFF, -3);
#if TF_BASIC_FLOW
            act_powerkey(0);                           /* 超时先释放开机键 */
            tf_goto(TF_POWER_OFF);                    /* 再断电、放电 */
#else
            tf_goto(TF_RESULT);
#endif
        } else {
            s_tick = 0;
#if TF_BASIC_FLOW
            jig_send_ver_req();
#else
            jig_send_handshake();
#endif
        }
    }
}

""", "COMM_TEST")
s = replace_block(s,
"static void st_power_off(void)",
"/* ================= 主入口 =================",
"""static void st_power_off(void)
{
    if (s_tick == 1) {
        act_powerkey(0);                                 /* 先释放 PC15 */
        act_mb_power(0);                                 /* 再断开 PC13 主供电 */
        act_discharge(1);                                /* 断电后开启 PD0 残电排放 */
        test_key_led(0);
        key_led(1, 0); key_led(2, 0); key_led(3, 0);
        vgus_set_page(VGUS_PAGE_MAIN);
        if (g_tf_fail.cnt) { buzz_set(10, 10, 3); }
    }
#if TF_BASIC_FLOW
    /* 每 500ms 采样；非负且低于安全电压才允许提前结束，避免负采样误判。 */
    if ((s_tick % 50) == 0) {
        if (ads131_read_mv(s_mv)) {
            vgus_write_u16(VP_BUS_VOL, (u16)(s_mv[ADS131_CH_BUS] / 10));
            vgus_write_u16(VP_V12,  (u16)s_mv[ADS131_CH_12V]);
            vgus_write_u16(VP_V5,   (u16)s_mv[ADS131_CH_5V]);
            vgus_write_u16(VP_V3V3, (u16)s_mv[ADS131_CH_3V3]);
            if (s_mv[ADS131_CH_BUS] >= 0 && s_mv[ADS131_CH_BUS] < V_SAFE_MV) {
                act_discharge(0);
                s_key1_evt = s_key2_evt = s_key3_evt = 0;
                s_test_evt = s_power_evt = 0;
                tf_goto(TF_WAIT_BOARD);
                return;
            }
        }
    }
    if (s_tick >= TMO_DISCHG) {
        /* 5s 超时也关闭放电，记录异常并回待机，不无限保持输出。 */
        act_discharge(0);
        tf_fail_log(s_state, 0xFE, (s16)(s_mv[ADS131_CH_BUS] / 10));
        buzz_set(10, 10, 5);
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
}

""", "POWER_OFF")
save(FLOW_C, s)

# ---------------- test_flow.h ----------------
s = load(FLOW_H)
s = replace_exact(s,
""" *  单步调试版状态序列（枚举值保持不变）：
 *    自检 → PC14 上电键 → PC13 继电器送电 → 外部人工开机
 *    → PC2 测试键/屏“开始测试” → 原生 0x9B/0xBB 通讯诊断
 *    → 第 3 路键结束 → PC13 断电 → 等待上电键。
 *  PC15/PD0 固定下拉输入；不做电机、ADC 判定或自动放电。""",
""" *  自动基础流程状态序列（枚举值保持不变）：
 *    自检 → PC14 上电键 → PC13 送电 → PC15 按住开机
 *    → 原生 0x9B/0xBB 通讯建立后释放 PC15 → 模拟量展示
 *    → PB12 第 3 路键 → PC13 断电 → PD0 残电排放 → 待机。
 *  不做电机测试或 ADC 合格门限判定；KEY2 中途取消也走断电放电。""", "flow.h 流程")
s = replace_exact(s, "TF_BOOT_DUT,         /* 完整流程备用；调试版由外部人工开机 */",
"TF_BOOT_DUT,         /* PC15 按住被测主板开机键 */", "flow.h BOOT 注释")
s = replace_exact(s, "TF_POWER_OFF,        /* 调试版仅断 PC13 主供电 */",
"TF_POWER_OFF,        /* 断 PC13 后控制 PD0 残电排放 */", "flow.h OFF 注释")
save(FLOW_H, s)

# ---------------- 版本 ----------------
s = load(CFG_H)
s = replace_exact(s, "#define APP_VER_PATCH\t20", "#define APP_VER_PATCH\t21", "APP 版本")
save(CFG_H, s)

print("v1.0.21 自动流程源码补丁完成")
