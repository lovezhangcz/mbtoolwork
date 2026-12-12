/**
  ******************************************************************************
  * @file    host_link.c
  * @brief   上位机链路 + 屏串口透传实现
  *
  *  资源：UART4(PC10/PC11) <-> 上位机 / BLE 串口模块
  *        USART3(PB10/PB11) <-> 串口屏
  *  互斥：透传期间 g_screen_busy=1，vgus_* 全部静默，屏完全交给 PC 控制
  ******************************************************************************
  */

#include "stm32f10x.h"
#include "ucos_ii.h"
#include "my_type.h"
#include "usart_drv.h"
#include "vgus.h"
#include "test_flow.h"
#include "iap.h"
#include "app_cfg.h"
#include "host_link.h"

/* ---------------- 帧定义 ---------------- */
#define HL_SOF0         0xA5u
#define HL_SOF1         0x5Au
#define HL_MAX_DATA     40

#define HL_CMD_PING     0x01u
#define HL_CMD_BRIDGE   0x02u
#define HL_CMD_UNBRIDGE 0x03u
#define HL_CMD_STATUS   0x04u
#define HL_CMD_UPGRADE  0x05u
#define HL_CMD_INFO     0x06u
#define HL_CMD_VGUS_RAW 0x10u
#define HL_CMD_VGUS_READ 0x11u

#define HL_RSP_PING     0x81u
#define HL_RSP_BRIDGE   0x82u
#define HL_RSP_UNBRIDGE 0x83u
#define HL_RSP_STATUS   0x84u
#define HL_RSP_UPGRADE  0x85u
#define HL_RSP_INFO     0x86u
#define HL_RSP_VGUS_READ 0x91u

/* 0x11 收屏应答的等待窗口（uCOS 时基 100Hz -> 1tick=10ms） */
#define HL_VREAD_MAX_TICK  30u
#define HL_VREAD_IDLE_TICK 2u

/* 透传空闲超时：30s（uCOS 时基 100Hz） */
#define HL_IDLE_TIMEOUT_TICK  3000u

/* 退出透传的特殊序列：AA 55 AA 55 45 58（"AA55AA55EX"），屏协议里不会出现 */
static const u8 s_esc[6] = {0xAA, 0x55, 0xAA, 0x55, 0x45, 0x58};

/* ---------------- 状态 ---------------- */
static volatile u8 s_bridge = 0;        /* 1=屏透传中 */
static volatile u8 s_baud_code = 2;     /* 与屏 8505 协议同一套码: 1=57600 2=115200 3=460800 4=576000 5=921600 */
static u32 s_last_tick = 0;
static u32 s_tx_bytes = 0;              /* PC->屏 */
static u32 s_rx_bytes = 0;              /* 屏->PC */
static u8  s_esc_idx = 0;
static u8  s_esc_buf[6];

static u8 s_rx_frame[HL_MAX_DATA + 5];
static u8 s_rx_idx = 0;

/* ---------------- 工具 ---------------- */
static u32 hl_baud(u8 code)
{
    switch (code) {
    case 1:  return 57600u;
    case 3:  return 460800u;
    case 4:  return 576000u;
    case 5:  return 921600u;
    case 2:
    default: return 115200u;
    }
}

static void hl_send(u8 cmd, const u8 *d, u8 n)
{
    u8 buf[HL_MAX_DATA + 5];
    u8 len, sum, i;

    if (n > HL_MAX_DATA) {
        n = HL_MAX_DATA;
    }
    len = (u8)(1 + n + 1);
    buf[0] = HL_SOF0;
    buf[1] = HL_SOF1;
    buf[2] = len;
    buf[3] = cmd;
    sum = (u8)(len + cmd);
    for (i = 0; i < n; i++) {
        buf[4 + i] = d[i];
        sum = (u8)(sum + d[i]);
    }
    buf[4 + n] = sum;
    usart_sp_send(buf, (u16)(5 + n));
}

static void hl_reply_ok(u8 cmd, u8 ok)
{
    hl_send(cmd, &ok, 1);
}

/* ---------------- 透传 ---------------- */
/* ---------------- 屏应答回读（不进透传） ---------------- */
/* 发一条 VGUS 帧给屏，收满应答或空闲 20ms 即返回收到的字节数 */
static u8 hl_vgus_read(const u8 *d, u8 n, u8 *out)
{
    u8  got = 0;
    u32 t0 = OSTimeGet();
    u32 tlast = t0;

    g_screen_busy = 1;                  /* 期间 vgus_poll 让路，避免抢字节 */
    usart_mo_send(d, n);

    while ((OSTimeGet() - t0) < HL_VREAD_MAX_TICK) {
        u8  tmp[16];
        u16 k = drv_rx_read(&g_rx_mo, tmp, sizeof(tmp));
        u8  i;

        if (k) {
            for (i = 0; i < k && got < HL_MAX_DATA; i++) {
                out[got++] = tmp[i];
            }
            tlast = OSTimeGet();
        } else if (got && (OSTimeGet() - tlast) >= HL_VREAD_IDLE_TICK) {
            break;                      /* 收齐后静默 20ms，认为这一帧结束 */
        }
        OSTimeDly(1);
    }
    g_screen_busy = 0;
    return got;
}

static void hl_enter_bridge(u8 code)
{
    u8 buf[8];

    if (code >= 1 && code <= 5) {
        s_baud_code = code;
        usart_mo_init(hl_baud(code));       /* 屏侧切波特率，屏参要对应改 */
    }
    s_bridge = 1;
    s_esc_idx = 0;
    s_tx_bytes = 0;
    s_rx_bytes = 0;
    s_last_tick = OSTimeGet();
    g_screen_busy = 1;                      /* vgus_* 全部静默 */

    buf[0] = 1;
    buf[1] = s_baud_code;
    hl_send(HL_RSP_BRIDGE, buf, 2);
}

void host_link_exit_bridge(void)
{
    if (!s_bridge) {
        return;
    }
    s_bridge = 0;
    s_esc_idx = 0;
    g_screen_busy = 0;                      /* 先放开，再重刷 */
    usart_mo_init(115200u);                 /* 恢复常规波特率 */
    s_baud_code = 2;
    test_flow_ui_reload();                  /* 屏可能被重刷过，全量回填一遍 */
}

/* 逐字节判断退出序列；返回 1=命中 */
static u8 hl_esc_feed(u8 b)
{
    if (b == s_esc[s_esc_idx]) {
        s_esc_buf[s_esc_idx++] = b;
        if (s_esc_idx >= 6) {
            s_esc_idx = 0;
            return 1;
        }
        return 0;
    }

    if (s_esc_idx > 0) {                    /* 前缀不匹配：把缓存的字节原样补发给屏 */
        usart_mo_send(s_esc_buf, s_esc_idx);
        s_tx_bytes += s_esc_idx;
        s_esc_idx = 0;
        if (b == s_esc[0]) {
            s_esc_buf[0] = b;
            s_esc_idx = 1;
            return 0;
        }
    }
    usart_mo_send(&b, 1);
    s_tx_bytes++;
    return 0;
}

static void hl_bridge_pump(void)
{
    u8  buf[64];
    u16 n, i;

    /* PC -> 屏 */
    while ((n = drv_rx_read(&g_rx_sp, buf, sizeof(buf))) > 0) {
        s_last_tick = OSTimeGet();
        for (i = 0; i < n; i++) {
            if (hl_esc_feed(buf[i])) {
                host_link_exit_bridge();
                return;
            }
        }
    }

    /* 屏 -> PC */
    while ((n = drv_rx_read(&g_rx_mo, buf, sizeof(buf))) > 0) {
        usart_sp_send(buf, n);
        s_rx_bytes += n;
        s_last_tick = OSTimeGet();
    }

    if ((OSTimeGet() - s_last_tick) > HL_IDLE_TIMEOUT_TICK) {
        host_link_exit_bridge();
    }
}

/* ---------------- 命令处理 ---------------- */
static void hl_handle(u8 cmd, const u8 *d, u8 n)
{
    u8  out[40];
    u32 meta[7];
    u8  i;

    switch (cmd) {
    case HL_CMD_PING:
        out[0] = (u8)APP_VER_MAJOR;
        out[1] = (u8)APP_VER_MINOR;
        out[2] = (u8)APP_VER_PATCH;
        out[3] = (u8)APP_BOARD_TAG;
        hl_send(HL_RSP_PING, out, 4);
        break;

    case HL_CMD_BRIDGE:
        hl_enter_bridge(n > 0 ? d[0] : 0);
        break;

    case HL_CMD_UNBRIDGE:
        host_link_exit_bridge();
        hl_reply_ok(HL_RSP_UNBRIDGE, 1);
        break;

    case HL_CMD_STATUS:
        out[0] = s_bridge;
        out[1] = s_baud_code;
        out[2] = (u8)(s_tx_bytes);
        out[3] = (u8)(s_tx_bytes >> 8);
        out[4] = (u8)(s_tx_bytes >> 16);
        out[5] = (u8)(s_tx_bytes >> 24);
        out[6] = (u8)(s_rx_bytes);
        out[7] = (u8)(s_rx_bytes >> 8);
        out[8] = (u8)(s_rx_bytes >> 16);
        out[9] = (u8)(s_rx_bytes >> 24);
        hl_send(HL_RSP_STATUS, out, 10);
        break;

    case HL_CMD_UPGRADE:
        /* 先写标记，写成功才回 ok，回完再复位 —— 顺序反了会让上位机拿到假应答 */
        if (!iap_set_upgrade_flag()) {
            hl_reply_ok(HL_RSP_UPGRADE, 0);
            break;
        }
        hl_reply_ok(HL_RSP_UPGRADE, 1);
        {
            volatile u32 dly = 200000u;     /* 等 UART4 把应答发完 */
            while (dly--) { }
        }
        iap_reset_now();
        break;

    case HL_CMD_INFO:
        iap_read_meta(meta);
        out[0] = (u8)(IAP_APP_ADDR);
        out[1] = (u8)(IAP_APP_ADDR >> 8);
        out[2] = (u8)(IAP_APP_ADDR >> 16);
        out[3] = (u8)(IAP_APP_ADDR >> 24);
        for (i = 0; i < 7; i++) {
            out[4 + i * 4] = (u8)(meta[i]);
            out[5 + i * 4] = (u8)(meta[i] >> 8);
            out[6 + i * 4] = (u8)(meta[i] >> 16);
            out[7 + i * 4] = (u8)(meta[i] >> 24);
        }
        hl_send(HL_RSP_INFO, out, 32);
        break;

    case HL_CMD_VGUS_RAW:                   /* 单条 VGUS 帧直发，不切模式 */
        if (n > 0 && !s_bridge) {
            usart_mo_send(d, n);
        }
        break;

    case HL_CMD_VGUS_READ:                  /* 直发 + 回读屏应答 */
        if (n > 0 && !s_bridge) {
            u8 got = hl_vgus_read(d, n, out);
            hl_send(HL_RSP_VGUS_READ, out, got);
        }
        break;

    default:
        break;
    }
}

static void hl_parse(u8 b)
{
    if (s_rx_idx == 0 && b != HL_SOF0) { return; }
    if (s_rx_idx == 1 && b != HL_SOF1) { s_rx_idx = (b == HL_SOF0) ? 1 : 0; return; }

    s_rx_frame[s_rx_idx++] = b;
    if (s_rx_idx < 3) { return; }

    /* 已有 LEN，检查整帧是否收齐 */
    {
        u8 len = s_rx_frame[2];
        u8 total;
        u8 sum, i;

        if (len < 2 || len > (HL_MAX_DATA + 2)) { s_rx_idx = 0; return; }
        total = (u8)(3 + len);              /* SOF0 SOF1 LEN + len 字节 */
        if (s_rx_idx < total) { return; }

        sum = s_rx_frame[2];
        for (i = 3; i < (u8)(total - 1); i++) {
            sum = (u8)(sum + s_rx_frame[i]);
        }
        if (sum == s_rx_frame[total - 1]) {
            hl_handle(s_rx_frame[3], &s_rx_frame[4], (u8)(len - 2));
        }
        s_rx_idx = 0;
    }
}

/* ---------------- 任务 ---------------- */
void host_link_init(void)
{
    s_bridge = 0;
    s_baud_code = 1;
    s_rx_idx = 0;
    s_tx_bytes = 0;
    s_rx_bytes = 0;
    g_screen_busy = 0;
}

void host_link_task(void *p_arg)
{
    u8 b;

    (void)p_arg;

    for (;;) {
        if (s_bridge) {
            hl_bridge_pump();
        } else {
            while (drv_rx_read(&g_rx_sp, &b, 1) == 1) {
                hl_parse(b);
            }
        }
        OSTimeDly(2);                       /* 2ms：115200 下约 23B/次，环形缓冲够用 */
    }
}
