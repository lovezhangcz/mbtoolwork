from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def replace(path, old, new):
    p = ROOT / path
    raw = p.read_bytes()
    text = raw.decode("gb18030")
    nl = "\r\n" if b"\r\n" in raw else "\n"
    old = old.replace("\n", nl)
    new = new.replace("\n", nl)
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{path}: expected one match, got {count}: {old[:100]!r}")
    p.write_bytes(text.replace(old, new, 1).encode("gb18030"))
    print("updated", path)


proto_h = "mbtoolcode/app_motor_control/source/app/jig_proto.h"
replace(proto_h, """#define JIG_CMD_VER_REQ    0x9Bu   /* 读机型版本（回 0xBB 并开启周期上传） */
#define JIG_CMD_BEEP       0x88u   /* 被测板蜂鸣 */""", """#define JIG_CMD_VER_REQ    0x9Bu   /* 读机型版本（回 0xBB 并开启周期上传） */
#define JIG_CMD_VER_RSP    0xBBu   /* 主板原生版本应答（结尾为文本校验，不是 5A55） */
#define JIG_CMD_BEEP       0x88u   /* 被测板蜂鸣 */""")

proto_c = "mbtoolcode/app_motor_control/source/app/jig_proto.c"
replace(proto_c, """    switch (cmd) {
    case 0xA9u:    /* 周期包：电压/速度/电流/温度，按对接笔记 §3 布局 */""", """    switch (cmd) {
    case JIG_CMD_VER_RSP: {          /* 主板原生版本应答：DATA="机型-版本" */
        u8 i;
        u8 split = 14;
        for (i = 0; i < 9; i++) { g_jig_hs.model[i] = 0; }
        for (i = 0; i < 5; i++) { g_jig_hs.version[i] = 0; }
        for (i = 0; i < 14; i++) {       /* 最后一个 '-' 分隔机型和 4 字节版本 */
            if (p[13 - i] == (u8)'-') { split = (u8)(13 - i); break; }
        }
        for (i = 0; i < split && i < 8 && p[i]; i++) {
            g_jig_hs.model[i] = p[i];
        }
        if (split < 14) {
            for (i = 0; i < 4 && (split + 1 + i) < 14 && p[split + 1 + i]; i++) {
                g_jig_hs.version[i] = p[split + 1 + i];
            }
        }
        g_jig_hs.ok = 1;
        break;
    }
    case 0xA9u:    /* 周期包：电压/速度/电流/温度，按对接笔记 §3 布局 */""")
replace(proto_c, """    static u8  idx = 0;
    u8  b;
""", """    static u8  idx = 0;
    u8  b;
    u8  i;
    u16 text_sum;
    u16 text_check;
""")
replace(proto_c, """        /* 完整一帧：帧尾 + 校验 */
        if (frame[18] != 0x5Au || frame[19] != 0x55u) { continue; }
        if (frame[17] != chk_sum(frame))              { continue; }
""", """        /* 完整一帧校验。ref_code/send_device_model() 的 0xBB 是特例：
         * [18..19]=0xFFFF-sum(DATA非零ASCII)，低字节在前，并非通常的 5A55。 */
        if (frame[16] == JIG_CMD_VER_RSP) {
            text_sum = 0;
            for (i = 2; i < 16; i++) { text_sum = (u16)(text_sum + frame[i]); }
            text_check = (u16)(0xFFFFu - text_sum);
            if (frame[18] != (u8)text_check || frame[19] != (u8)(text_check >> 8)) {
                continue;
            }
        } else if (frame[18] != 0x5Au || frame[19] != 0x55u) {
            continue;
        }
        if (frame[17] != chk_sum(frame)) { continue; }
""")

host_c = "mbtoolcode/app_motor_control/source/app/host_link.c"
replace(host_c, '''#include "ads131.h"
#include "iap.h"''', '''#include "ads131.h"
#include "jig_proto.h"
#include "iap.h"''')
replace(host_c, """#define HL_CMD_ADC_FRAME 0x26u
""", """#define HL_CMD_ADC_FRAME 0x26u
#define HL_CMD_DUT_VER_REQ 0x27u
#define HL_CMD_DUT_COMM_STATUS 0x28u
""")
replace(host_c, """#define HL_RSP_ADC_FRAME 0xA6u
""", """#define HL_RSP_ADC_FRAME 0xA6u
#define HL_RSP_DUT_VER_REQ 0xA7u
#define HL_RSP_DUT_COMM_STATUS 0xA8u
""")
replace(host_c, """    case HL_CMD_UPGRADE:
""", """    case HL_CMD_DUT_VER_REQ:
        /* 仅人工模式可用：清本轮旧帧，发主板原生 0x9B，不启动电机或继电器。 */
        out[0] = 0;
        if (test_flow_manual()) {
            drv_rx_flush(&g_rx_mb);
            jig_proto_init();
            jig_send_ver_req();
            out[0] = 1;
        }
        hl_send(HL_RSP_DUT_VER_REQ, out, 1);
        break;

    case HL_CMD_DUT_COMM_STATUS:
        out[0] = g_jig_hs.ok;
        out[1] = g_jig_online;
        out[2] = g_jig_rt.valid;
        out[3] = 0;
        for (i = 0; i < 8; i++) { out[4 + i] = g_jig_hs.model[i]; }
        for (i = 0; i < 4; i++) { out[12 + i] = g_jig_hs.version[i]; }
        out[16] = (u8)(g_rx_mb.rx_count);
        out[17] = (u8)(g_rx_mb.rx_count >> 8);
        out[18] = (u8)(g_rx_mb.rx_count >> 16);
        out[19] = (u8)(g_rx_mb.rx_count >> 24);
        out[20] = (u8)(g_rx_mb.drop_count);
        out[21] = (u8)(g_rx_mb.drop_count >> 8);
        out[22] = (u8)(g_rx_mb.drop_count >> 16);
        out[23] = (u8)(g_rx_mb.drop_count >> 24);
        out[24] = (u8)(g_rx_mb.err_count);
        out[25] = (u8)(g_rx_mb.err_count >> 8);
        out[26] = (u8)(g_rx_mb.err_count >> 16);
        out[27] = (u8)(g_rx_mb.err_count >> 24);
        hl_send(HL_RSP_DUT_COMM_STATUS, out, 28);
        break;

    case HL_CMD_UPGRADE:
""")

host_h = "mbtoolcode/app_motor_control/source/app/host_link.h"
replace(host_h, """ *     0x11 VGUS_READ   DATA 原样转发给屏，并等 300ms 收回屏的应答（最多 40B）
 *                      回 0x91：屏回的原始字节（无数据则 n=0）
""", """ *     0x11 VGUS_READ   DATA 原样转发给屏，并等 300ms 收回屏的应答（最多 40B）
 *                      回 0x91：屏回的原始字节（无数据则 n=0）
 *     0x27 DUT_VER_REQ 仅人工模式：清旧接收，向被测主板发原生 0x9B，回 0xA7：[接受]
 *     0x28 DUT_COMM_STATUS 回 0xA8：版本有效/在线/周期包、机型版本、USART2 计数(28B)
""")

replace("mbtoolcode/app_motor_control/source/config/app_cfg.h", """#define APP_VER_PATCH\t18""", """#define APP_VER_PATCH\t19""")
replace("mbtoolcode/app_motor_control/source/app/test_flow.c", '#define TF_JIG_VER_TEXT   "JIG-1.0.18"', '#define TF_JIG_VER_TEXT   "JIG-1.0.19"')
