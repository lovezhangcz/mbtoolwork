# -*- coding: utf-8 -*-
"""v1.0.23：测试键 1 秒脉冲，KEY2 循环切屏。只运行一次。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "mbtoolcode/app_motor_control/source"
FLOW = BASE / "app/test_flow.c"
VGUS_C = BASE / "app/vgus.c"
VGUS_H = BASE / "app/vgus.h"
CFG = BASE / "config/app_cfg.h"


def load(path):
    return path.read_text(encoding="gb18030")


def save(path, text):
    path.write_text(text, encoding="gb18030", newline="")


def rep(text, old, new, label):
    n = text.count(old)
    if n != 1:
        raise RuntimeError("%s：期望 1 处，实际 %d 处" % (label, n))
    return text.replace(old, new, 1)


s = load(FLOW)
if '"JIG-1.0.23"' in s:
    raise SystemExit("已经是 v1.0.23，请勿重复运行")
s = s.replace("3 秒", "1 秒").replace("3秒", "1秒")
s = rep(s, "#define TMO_POWERKEY_STEP 300  /* 分步流程：PC2 每按一次输出 1 秒脉冲 */",
        "#define TMO_POWERKEY_STEP_MS 1000u /* 分步流程：PC2 每按一次输出 1 秒（系统毫秒时钟） */",
        "1 秒常量")
s = rep(s, "static u32        s_elapse_10ms;",
        "static u32        s_boot_start_ms;          /* PC15 脉冲起点，避免任务 tick 频率误差 */\nstatic u32        s_elapse_10ms;", "脉冲计时变量")
s = rep(s, '"JIG-1.0.22"', '"JIG-1.0.23"', "屏版本")
s = rep(s,
"""    /* PC2 每按一次进入本状态，PC15 固定输出 1 秒后回送电等待。 */
    if (s_tick == 1) { act_powerkey(1); }
    if (s_tick >= TMO_POWERKEY_STEP) {
        act_powerkey(0);
        tf_goto(TF_POWER_ON);
    }""",
"""    /* PC2 每按一次进入本状态，按系统毫秒时钟精确输出 1 秒。 */
    if (s_tick == 1) {
        s_boot_start_ms = OSTimeGet();
        act_powerkey(1);
    }
    if ((u32)(OSTimeGet() - s_boot_start_ms) >= TMO_POWERKEY_STEP_MS) {
        act_powerkey(0);
        tf_goto(TF_POWER_ON);
    }""", "1 秒脉冲实现")
s = rep(s, 'return "已送电：测试键开机，第1路键通讯";',
        'return "已送电：测试键开机，第1路键通讯";', "送电文本核对")
s = rep(s, 'return "模拟量展示：第1路重测，第3路结束";',
        'return "模拟量：1路重测/2路切页/3路结束";', "模拟量状态文本")
s = rep(s,
"""    /* 分步版只由 PB12 结束；完整流程仍保留 KEY2 全局取消。 */
#if TF_BASIC_FLOW
    (void)s_key2_evt;          /* KEY2 保留扫描但不作为结束键 */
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
"""    /* 分步版 KEY2 循环切屏：主页→测试明细→设置→主页；完整流程保留取消。 */
#if TF_BASIC_FLOW
    if (s_key2_evt) {
        u16 page;
        s_key2_evt = 0;
        if (s_state != TF_POWER_OFF) {
            page = vgus_current_page();
            if (page == VGUS_PAGE_MAIN)       { page = VGUS_PAGE_RESULT; }
            else if (page == VGUS_PAGE_RESULT) { page = VGUS_PAGE_SET; }
            else                               { page = VGUS_PAGE_MAIN; }
            vgus_set_page(page);
        }
    }
#else
    if (s_key2_evt &&
        s_state != TF_RESULT && s_state != TF_POWER_OFF &&
        s_state != TF_SELF_ERR && s_state != TF_WAIT_BOARD) {
        s_key2_evt = 0;
        jig_send_stop();
        tf_goto(TF_POWER_OFF);
        return;
    }
#endif""", "KEY2 切页")
save(FLOW, s)

s = load(VGUS_C)
s = rep(s,
"volatile u8    g_screen_busy;   /* 1=屏透传中：所有 vgus_* 静默，屏交给 PC */",
"volatile u8    g_screen_busy;   /* 1=屏透传中：所有 vgus_* 静默，屏交给 PC */\nstatic u16      s_vgus_page = VGUS_PAGE_MAIN; /* 最近一次由固件成功提交的页面 */",
"页面变量")
s = rep(s,
"""void vgus_set_page(u16 page_id)
{
    u8 d[2];
    d[0] = (u8)(page_id >> 8);
    d[1] = (u8)(page_id & 0xFFu);
    vgus_wr_reg(0x03u, d, 2);
}""",
"""void vgus_set_page(u16 page_id)
{
    u8 d[2];
    if (g_screen_busy) { return; }
    s_vgus_page = page_id;
    d[0] = (u8)(page_id >> 8);
    d[1] = (u8)(page_id & 0xFFu);
    vgus_wr_reg(0x03u, d, 2);
}

u16 vgus_current_page(void)
{
    return s_vgus_page;
}""", "页面跟踪实现")
s = rep(s,
"""void vgus_init(void)
{
    g_vgus_touch.new_flag = 0;
    g_vgus_ver = 0;
}""",
"""void vgus_init(void)
{
    g_vgus_touch.new_flag = 0;
    g_vgus_ver = 0;
    s_vgus_page = VGUS_PAGE_MAIN;
}""", "页面初始化")
save(VGUS_C, s)

s = load(VGUS_H)
s = rep(s, "void vgus_set_page(u16 page_id);      /* 切换页面 */",
        "void vgus_set_page(u16 page_id);      /* 切换页面 */\nu16  vgus_current_page(void);           /* 最近一次由固件提交的页面，供 KEY2 循环切页 */",
        "页面接口")
save(VGUS_H, s)

s = load(CFG)
s = rep(s, "#define APP_VER_PATCH\t22", "#define APP_VER_PATCH\t23", "APP 版本")
save(CFG, s)
print("v1.0.23 按键功能已写入")
