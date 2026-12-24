# -*- coding: utf-8 -*-
"""将 v1.0.21 自动基础流程改为用户确认的 v1.0.22 人工分步流程。只运行一次。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "mbtoolcode/app_motor_control/source/app/test_flow.c"
CFG = ROOT / "mbtoolcode/app_motor_control/source/config/app_cfg.h"


def load(path):
    return path.read_text(encoding="gb18030")


def save(path, text):
    path.write_text(text, encoding="gb18030", newline="")


def replace_exact(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise RuntimeError("%s：期望 1 处，实际 %d 处；停止，未继续替换" % (label, count))
    return text.replace(old, new, 1)


s = load(FLOW)
if "JIG-1.0.22" in s:
    raise SystemExit("已经是 v1.0.22，请勿重复运行")

s = replace_exact(s,
"""/* 自动基础流程：PC14 上电键→PC13 送电→PC15 按住开机→
 * 原生 0x9B/0xBB 通讯建立后释放 PC15→四路模拟量展示→
 * PB12 第 3 路键→PC13 断电→PD0 残电排放→待机。
 * 不做电机测试或 ADC 合格门限判定；放电以母线安全电压/超时收尾。 */""",
"""/* 人工分步流程：PC14 上电键→PC13 送电并一直等待；
 * PC2 测试键每按一次→PC15 输出一次 3 秒开机脉冲；
 * PC6 第 1 路键→原生 0x9B/0xBB 通讯测试→四路模拟量展示；
 * 仅 PB12 第 3 路键结束→PC13 断电→PD0 残电排放→待机。
 * 通讯失败不自动断电，可按第 1 路键重试；不做电机或 ADC 门限判定。 */""",
"流程注释")

s = replace_exact(s,
"#define TMO_POWERKEY      50   /* 模拟开机键按下 500ms */",
"#define TMO_POWERKEY      50   /* 完整流程模拟开机键按下 500ms */\n#define TMO_POWERKEY_STEP 300  /* 分步流程：PC2 每按一次输出 3 秒脉冲 */",
"3 秒脉冲常量")

s = replace_exact(s,
"""    case TF_POWER_ON:      return "已送电，准备主板开机";
    case TF_BOOT_DUT:      return "正在触发主板开机键...";
    case TF_VOLTAGE_TEST:  return "模拟量展示中，按第3路键结束";
    case TF_COMM_TEST:     return "开机键保持，通讯诊断中...";""",
"""    case TF_POWER_ON:      return "已送电：测试键开机，第1路键通讯";
    case TF_BOOT_DUT:      return "主板开机键输出3秒...";
    case TF_VOLTAGE_TEST:  return "模拟量展示：第1路重测，第3路结束";
    case TF_COMM_TEST:     return "第1路键通讯诊断中...";""",
"状态文本")

s = replace_exact(s, '"JIG-1.0.21"', '"JIG-1.0.22"', "屏版本")

s = replace_exact(s,
"""        s_power_evt = 0;
        s_test_evt = 0;
        jig_proto_init();""",
"""        s_power_evt = 0;
        s_key1_evt = s_key2_evt = s_key3_evt = 0;
        s_test_evt = 0;
        jig_proto_init();""",
"送电前清理按键")

s = replace_exact(s,
"        tf_goto(TF_POWER_ON);                    /* 电源稳定后自动触发 PC15 */",
"        tf_goto(TF_POWER_ON);                    /* 只送电并等待人工分步操作 */",
"送电后等待")

s = replace_exact(s,
"""#if TF_BASIC_FLOW
    /* PC13 已吸合，留 500ms 电源稳定时间，再自动按住 PC15 开机键。 */
    if (s_tick >= 50) { tf_goto(TF_BOOT_DUT); }
#else""",
"""#if TF_BASIC_FLOW
    /* PC13 保持供电并一直等待：PC2 给 3 秒开机脉冲，PC6 启动通讯测试。 */
    if (s_test_evt) {
        s_test_evt = 0;
        tf_goto(TF_BOOT_DUT);
        return;
    }
    if (s_key1_evt) {
        s_key1_evt = 0;
        g_tf_fail.cnt = 0;
        jig_proto_init();
        drv_rx_flush(&g_rx_mb);
        tf_goto(TF_COMM_TEST);
    }
#else""",
"送电等待状态")

s = replace_exact(s,
"""#if TF_BASIC_FLOW
    if (s_tick == 1) {
        act_powerkey(1);                         /* PC15 保持到通讯建立 */
        drv_rx_flush(&g_rx_mb);
        jig_proto_init();
        tf_goto(TF_COMM_TEST);
    }
#else""",
"""#if TF_BASIC_FLOW
    /* PC2 每按一次进入本状态，PC15 固定输出 3 秒后回送电等待。 */
    if (s_tick == 1) { act_powerkey(1); }
    if (s_tick >= TMO_POWERKEY_STEP) {
        act_powerkey(0);
        tf_goto(TF_POWER_ON);
    }
#else""",
"开机脉冲状态")

s = replace_exact(s,
"""#if TF_BASIC_FLOW
    /* 通讯已建立，PC15 必须释放；每 200ms 展示四路电压，等待 PB12。 */
    if (s_tick == 1) { act_powerkey(0); }
    if (s_tick == 1 || (s_tick % 20) == 0) {
        (void)volt_check_once();                 /* 只展示，不做合格门限判定 */
    }
#else""",
"""#if TF_BASIC_FLOW
    /* 每 200ms 展示四路电压；KEY1 可重测通讯，PC2 可再给 3 秒开机脉冲。 */
    if (s_tick == 1) { act_powerkey(0); }
    if (s_test_evt) {
        s_test_evt = 0;
        tf_goto(TF_BOOT_DUT);
        return;
    }
    if (s_key1_evt) {
        s_key1_evt = 0;
        g_tf_fail.cnt = 0;
        jig_proto_init();
        drv_rx_flush(&g_rx_mb);
        tf_goto(TF_COMM_TEST);
        return;
    }
    if (s_tick == 1 || (s_tick % 20) == 0) {
        (void)volt_check_once();                 /* 只展示，不做合格门限判定 */
    }
#else""",
"模拟量与重试状态")

s = replace_exact(s,
"""#if TF_BASIC_FLOW
        act_powerkey(0);                               /* 通讯建立立即释放 PC15 */
        tf_goto(TF_VOLTAGE_TEST);                     /* 展示模拟量并等待 PB12 */
#else""",
"""#if TF_BASIC_FLOW
        act_powerkey(0);
        tf_goto(TF_VOLTAGE_TEST);                     /* 成功或失败都允许模拟量展示 */
#else""",
"通讯成功迁移")

s = replace_exact(s,
"""#if TF_BASIC_FLOW
            act_powerkey(0);                           /* 超时先释放开机键 */
            tf_goto(TF_POWER_OFF);                    /* 再断电、放电 */
#else""",
"""#if TF_BASIC_FLOW
            act_powerkey(0);
            tf_goto(TF_VOLTAGE_TEST);                 /* 失败保持供电，KEY1 可重试，PB12 才结束 */
#else""",
"通讯失败迁移")

s = replace_exact(s,
"""void test_flow_run(void)
{
#if TF_BASIC_FLOW
    (void)s_key1_evt;       /* 基础流程不使用 KEY1/PC2 启动，保留输入扫描 */
    (void)s_test_evt;
#endif
    if (s_manual) {""",
"""void test_flow_run(void)
{
    if (s_manual) {""",
"主入口旧按键注释")

s = replace_exact(s,
"""    /* 全局取消：KEY2 在测试中途按下 → 安全收尾（RESULT/POWER_OFF 除外） */
    if (s_key2_evt &&
        s_state != TF_RESULT && s_state != TF_POWER_OFF &&
        s_state != TF_SELF_ERR && s_state != TF_WAIT_BOARD) {
        s_key2_evt = 0;
#if !TF_BASIC_FLOW
        jig_send_stop();
#endif
        tf_goto(TF_POWER_OFF);
        return;
    }""",
"""    /* 分步版只由 PB12 结束；完整流程仍保留 KEY2 全局取消。 */
#if TF_BASIC_FLOW
    s_key2_evt = 0;
#else
    if (s_key2_evt &&
        s_state != TF_RESULT && s_state != TF_POWER_OFF &&
        s_state != TF_SELF_ERR && s_state != TF_WAIT_BOARD) {
        s_key2_evt = 0;
        jig_send_stop();
        tf_goto(TF_POWER_OFF);
        return;
    }
#endif""",
"仅第三路键结束")

save(FLOW, s)

cfg = load(CFG)
cfg = replace_exact(cfg, "#define APP_VER_PATCH\t21", "#define APP_VER_PATCH\t22", "APP 版本")
save(CFG, cfg)
print("v1.0.22 人工分步流程已写入")
