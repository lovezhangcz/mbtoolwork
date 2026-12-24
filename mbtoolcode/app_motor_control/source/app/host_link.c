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
#include "board.h"
#include "ads131.h"
#include "jig_proto.h"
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
#define HL_CMD_MANUAL_MODE 0x20u
#define HL_CMD_MANUAL_OUT 0x21u
#define HL_CMD_MANUAL_IN 0x22u
#define HL_CMD_ADC_DIAG 0x23u
#define HL_CMD_ADC_REG 0x24u
#define HL_CMD_ADC_TRACE 0x25u
#define HL_CMD_ADC_FRAME 0x26u
#define HL_CMD_DUT_VER_REQ 0x27u
#define HL_CMD_DUT_COMM_STATUS 0x28u

#define HL_RSP_PING     0x81u
#define HL_RSP_BRIDGE   0x82u
#define HL_RSP_UNBRIDGE 0x83u
#define HL_RSP_STATUS   0x84u
#define HL_RSP_UPGRADE  0x85u
#define HL_RSP_INFO     0x86u
#define HL_RSP_VGUS_READ 0x91u
#define HL_RSP_MANUAL_MODE 0xA0u
#define HL_RSP_MANUAL_OUT 0xA1u
#define HL_RSP_MANUAL_IN 0xA2u
#define HL_RSP_ADC_DIAG 0xA3u
#define HL_RSP_ADC_REG 0xA4u
#define HL_RSP_ADC_TRACE 0xA5u
#define HL_RSP_ADC_FRAME 0xA6u
#define HL_RSP_DUT_VER_REQ 0xA7u
#define HL_RSP_DUT_COMM_STATUS 0xA8u

/* 0x11 收屏应答的等待窗口（uCOS 时基 100Hz -> 1tick=10ms） */
#define HL_VREAD_MAX_TICK  30u
#define HL_VREAD_IDLE_TICK 2u

/* 透传空闲超时：30s（uCOS 时基 100Hz） */
#define HL_IDLE_TIMEOUT_TICK   3000u
/* 退出序列前必须有 50ms 上位机发送空闲，避免屏工程二进制误触发 */
#define HL_ESC_IDLE_TICK       5u
#define HL_ESC_BYTE_TIMEOUT_TICK 5u
/* 人工核对时上位机每 100ms 读一次输入；超过 5s 无命令则安全退出 */
#define HL_MANUAL_TIMEOUT_TICK 500u

/* 退出透传的特殊序列：AA 55 AA 55 45 58（"AA55AA55EX"），屏协议里不会出现 */
static const u8 s_esc[6] = {0xAA, 0x55, 0xAA, 0x55, 0x45, 0x58};

/* ---------------- 状态 ---------------- */
static volatile u8 s_bridge = 0;        /* 1=屏透传中 */
static volatile u8 s_baud_code = 2;     /* 与屏 8505 协议同一套码: 1=57600 2=115200 3=460800 4=576000 5=921600 */
static u32 s_last_tick = 0;
static u32 s_tx_bytes = 0;              /* PC->屏 */
static u32 s_rx_bytes = 0;              /* 屏->PC */
static u16 s_tx_sum = 0;                /* 实际转发内容的 SUM16 */
static u16 s_tx_crc_a001 = 0xFFFFu;     /* ANSI/Modbus CRC16 */
static u16 s_tx_crc_1021 = 0;           /* CCITT CRC16，初值 0 */
static u8  s_esc_idx = 0;
static u8  s_esc_buf[6];
static u32 s_last_sp_tick = 0;
static u32 s_esc_tick = 0;
static u32 s_manual_last_tick = 0;

static u8 s_rx_frame[HL_MAX_DATA + 5];
static u8 s_rx_idx = 0;

/* ble_serial_bridge.py 跳转 Boot 固定包：AA55 + 14个00 + 7014 + 5A5A */
static const u8 s_jump_boot_packet[20] = {
    0xAAu, 0x55u,
    0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u,
    0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u,
    0x70u, 0x14u, 0x5Au, 0x5Au
};
static u8 s_jump_boot_idx = 0;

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

/* ---------------- 人工核对 ---------------- */
static void hl_manual_safe_off(void)
{
    act_mb_power(0);
    act_powerkey(0);
    act_discharge(0);
    test_key_led(0);
    key_led(1, 0); key_led(2, 0); key_led(3, 0);
    buzzer_off();
}

static void hl_manual_leave(void)
{
    hl_manual_safe_off();
    if (test_flow_manual()) {
        test_flow_set_manual(0);
    }
}

static u8 hl_manual_output(u8 id, u8 on)
{
    if (!test_flow_manual()) {
        return 0;
    }
    switch (id) {
    case 0: hl_manual_safe_off(); break;       /* 全停 */
    case 1: if (on) { act_discharge(0); }        /* 主供电与放电互斥 */
            act_mb_power(on); break;             /* PC13 主板供电继电器 */
    case 2: if (on) { act_discharge(0); }
            act_powerkey(on); break;             /* PC15 主板开机键 */
    case 3: key_led(1, on); break;
    case 4: key_led(2, on); break;
    case 5: key_led(3, on); break;
    case 6: test_key_led(on); break;             /* PC1 测试键灯 */
    case 7: if (on) { act_mb_power(0); act_powerkey(0); }
            act_discharge(on); break;            /* PD0 残电排放，开前断电 */
    default: return 0;
    }
    s_manual_last_tick = OSTimeGet();
    return 1;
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

    hl_manual_leave();
    g_screen_busy = 1;                      /* 先冻结 vgus_*，再动屏串口 */
    if (code >= 1 && code <= 5) {
        s_baud_code = code;
        usart_mo_init(hl_baud(code));       /* 屏侧切波特率，屏参要对应改 */
    }
    drv_rx_flush(&g_rx_mo);                 /* 不转发上一模式遗留的半帧 */
    drv_rx_flush(&g_rx_sp);
    s_bridge = 1;
    s_esc_idx = 0;
    s_tx_bytes = 0;
    s_rx_bytes = 0;
    s_tx_sum = 0;
    s_tx_crc_a001 = 0xFFFFu;
    s_tx_crc_1021 = 0;
    s_last_tick = OSTimeGet();
    s_last_sp_tick = s_last_tick - HL_ESC_IDLE_TICK;
    s_esc_tick = s_last_tick;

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
    usart_mo_init(115200u);                 /* 恢复常规波特率 */
    drv_rx_flush(&g_rx_mo);
    drv_rx_flush(&g_rx_sp);
    s_baud_code = 2;
    g_screen_busy = 0;                      /* 串口恢复后再放开 vgus_* */
    test_flow_ui_reload();                  /* 屏可能被重刷过，全量回填一遍 */
}

/* 只统计真正交给 USART3 的字节，被识别为退出序列的数据不计入 */
static void hl_screen_send(const u8 *d, u16 n)
{
    u16 i;
    u8 bit;

    usart_mo_send(d, n);
    for (i = 0; i < n; i++) {
        s_tx_bytes++;
        s_tx_sum = (u16)(s_tx_sum + d[i]);

        s_tx_crc_a001 ^= d[i];
        for (bit = 0; bit < 8; bit++) {
            s_tx_crc_a001 = (s_tx_crc_a001 & 1u)
                ? (u16)((s_tx_crc_a001 >> 1) ^ 0xA001u)
                : (u16)(s_tx_crc_a001 >> 1);
        }

        s_tx_crc_1021 ^= (u16)((u16)d[i] << 8);
        for (bit = 0; bit < 8; bit++) {
            s_tx_crc_1021 = (s_tx_crc_1021 & 0x8000u)
                ? (u16)((s_tx_crc_1021 << 1) ^ 0x1021u)
                : (u16)(s_tx_crc_1021 << 1);
        }
    }
}

static void hl_esc_flush(void)
{
    if (s_esc_idx > 0) {
        hl_screen_send(s_esc_buf, s_esc_idx);
        s_esc_idx = 0;
    }
}

/* 逐字节判断退出序列；仅空闲后的首字节可启动匹配，后续允许跨读取片段 */
static u8 hl_esc_feed(u8 b, u8 may_start)
{
    u8 was_active = (s_esc_idx > 0);

    if (!was_active && !may_start) {
        hl_screen_send(&b, 1);
        return 0;
    }
    if (b == s_esc[s_esc_idx]) {
        s_esc_buf[s_esc_idx++] = b;
        s_esc_tick = OSTimeGet();
        if (s_esc_idx >= 6) {
            s_esc_idx = 0;
            return 1;
        }
        return 0;
    }

    hl_esc_flush();                         /* 前缀不匹配：原样补发给屏 */
    if (b == s_esc[0] && (may_start || was_active)) {
        s_esc_buf[0] = b;
        s_esc_idx = 1;
        s_esc_tick = OSTimeGet();
        return 0;
    }
    hl_screen_send(&b, 1);
    return 0;
}

static void hl_bridge_pump(void)
{
    u8  buf[64];
    u16 n, i, got_sp, got_mo;
    u32 now = OSTimeGet();

    if (s_esc_idx > 0 && (now - s_esc_tick) > HL_ESC_BYTE_TIMEOUT_TICK) {
        hl_esc_flush();                     /* 不完整序列超时就转发，不能一直扣留 */
    }

    /* 两方向按 64B 交替搬运；任一侧持续有数据时也不能饿死另一侧 */
    for (;;) {
        n = drv_rx_read(&g_rx_sp, buf, sizeof(buf));
        got_sp = n;
        if (n > 0) {
            now = OSTimeGet();
            s_last_tick = now;
            for (i = 0; i < n; i++) {
                u8 may_start = (i == 0 && s_esc_idx == 0 &&
                                (now - s_last_sp_tick) >= HL_ESC_IDLE_TICK);
                if (hl_esc_feed(buf[i], may_start)) {
                    host_link_exit_bridge();
                    return;
                }
            }
            s_last_sp_tick = now;
        }

        n = drv_rx_read(&g_rx_mo, buf, sizeof(buf));
        got_mo = n;
        if (n > 0) {
            usart_sp_send(buf, n);
            s_rx_bytes += n;
            s_last_tick = OSTimeGet();
        }
        if (got_sp == 0 && got_mo == 0) {
            break;
        }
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
        out[10] = (u8)(g_rx_mo.rx_count);
        out[11] = (u8)(g_rx_mo.rx_count >> 8);
        out[12] = (u8)(g_rx_mo.rx_count >> 16);
        out[13] = (u8)(g_rx_mo.rx_count >> 24);
        out[14] = (u8)(g_rx_mo.drop_count);
        out[15] = (u8)(g_rx_mo.drop_count >> 8);
        out[16] = (u8)(g_rx_mo.drop_count >> 16);
        out[17] = (u8)(g_rx_mo.drop_count >> 24);
        out[18] = (u8)(g_rx_mo.err_count);
        out[19] = (u8)(g_rx_mo.err_count >> 8);
        out[20] = (u8)(g_rx_mo.err_count >> 16);
        out[21] = (u8)(g_rx_mo.err_count >> 24);
        out[22] = (u8)(g_rx_sp.drop_count);
        out[23] = (u8)(g_rx_sp.drop_count >> 8);
        out[24] = (u8)(g_rx_sp.drop_count >> 16);
        out[25] = (u8)(g_rx_sp.drop_count >> 24);
        out[26] = (u8)(s_tx_sum);
        out[27] = (u8)(s_tx_sum >> 8);
        out[28] = (u8)(s_tx_crc_a001);
        out[29] = (u8)(s_tx_crc_a001 >> 8);
        out[30] = (u8)(s_tx_crc_1021);
        out[31] = (u8)(s_tx_crc_1021 >> 8);
        hl_send(HL_RSP_STATUS, out, 32);
        break;

    case HL_CMD_MANUAL_MODE:
        if (n > 0 && d[0]) {
            if (!test_flow_manual()) {
                test_flow_set_manual(1);
            }
            hl_manual_safe_off();
            s_manual_last_tick = OSTimeGet();
        } else {
            hl_manual_leave();
        }
        out[0] = test_flow_manual();
        hl_send(HL_RSP_MANUAL_MODE, out, 1);
        break;

    case HL_CMD_MANUAL_OUT:
        out[0] = n > 0 ? d[0] : 0xFFu;
        out[1] = n > 1 ? d[1] : 0;
        out[2] = (n >= 2) ? hl_manual_output(d[0], d[1] ? 1u : 0u) : 0u;
        s_manual_last_tick = OSTimeGet();
        hl_send(HL_RSP_MANUAL_OUT, out, 3);
        break;

    case HL_CMD_MANUAL_IN:
        out[0] = test_flow_manual();
        out[1] = (u8)(key_read(1) | (key_read(2) << 1) | (key_read(3) << 2) |
                      (test_key_read() << 3));
        out[2] = act_dut_online();
        out[3] = act_dischg_state();
        out[4] = 0;
        if (GPIO_ReadOutputDataBit(ACT_SW_PORT, ACT_SW_PIN)) out[4] |= 0x01u;
        if (GPIO_ReadOutputDataBit(ACT_MBON_PORT, ACT_MBON_PIN)) out[4] |= 0x02u;
        if (GPIO_ReadOutputDataBit(KEY1_LED_PORT, KEY1_LED_PIN)) out[4] |= 0x04u;
        if (GPIO_ReadOutputDataBit(KEY2_LED_PORT, KEY2_LED_PIN)) out[4] |= 0x08u;
        if (GPIO_ReadOutputDataBit(KEY3_LED_PORT, KEY3_LED_PIN)) out[4] |= 0x10u;
        if (GPIO_ReadOutputDataBit(TEST_LED_PORT, TEST_LED_PIN)) out[4] |= 0x20u;
        if (GPIO_ReadOutputDataBit(ACT_DISCHG_PORT, ACT_DISCHG_PIN)) out[4] |= 0x40u;
        s_manual_last_tick = OSTimeGet();
        hl_send(HL_RSP_MANUAL_IN, out, 5);
        break;

    case HL_CMD_ADC_DIAG:
    {
        /* 仅人工模式允许重初始化 ADC；锁定调度，避免 SensorTask 同时访问 SPI。 */
        u16 id = 0xFFFFu;
        s32 raw1[4] = {0, 0, 0, 0};
        s32 raw2[4] = {0, 0, 0, 0};
        u8 init_ok = 0;
        u8 ok1 = 0;
        u8 ok2 = 0;
        u8 k;

        if (test_flow_manual()) {
            OSSchedLock();
            init_ok = ads131_init(&id);
            /* 数据手册要求暂停采集后连续读取，以重新同步转换数据流。 */
            ok1 = ads131_read_raw(raw1);
            ok2 = ok1;
            for (k = 1; k < 16u && ok2; k++) {
                ok2 = ads131_read_raw(raw2);
            }
            ads131_save_diag_frame();
            OSSchedUnlock();
        }
        out[0] = init_ok;
        out[1] = ok1;
        out[2] = ok2;
        out[3] = (u8)id;
        out[4] = (u8)(id >> 8);
        out[5] = GPIO_ReadInputDataBit(ADC_DRDY_PORT, ADC_DRDY_PIN) ? 1u : 0u;
        for (i = 0; i < 4; i++) {
            out[6 + i * 4] = (u8)((u32)raw1[i]);
            out[7 + i * 4] = (u8)((u32)raw1[i] >> 8);
            out[8 + i * 4] = (u8)((u32)raw1[i] >> 16);
            out[9 + i * 4] = (u8)((u32)raw1[i] >> 24);
            out[22 + i * 4] = (u8)((u32)raw2[i]);
            out[23 + i * 4] = (u8)((u32)raw2[i] >> 8);
            out[24 + i * 4] = (u8)((u32)raw2[i] >> 16);
            out[25 + i * 4] = (u8)((u32)raw2[i] >> 24);
        }
        {
            u16 response = ads131_last_response();
            out[38] = (u8)response;
            out[39] = (u8)(response >> 8);
        }
        s_manual_last_tick = OSTimeGet();
        hl_send(HL_RSP_ADC_DIAG, out, 40);
        break;
    }

    case HL_CMD_ADC_REG:
    {
        u16 value = 0;
        u8 ok = 0;
        u8 addr = n > 0 ? d[0] : 0xFFu;
        if (test_flow_manual() && n > 0) {
            OSSchedLock();
            ok = ads131_read_reg(addr, &value);
            OSSchedUnlock();
        }
        out[0] = addr;
        out[1] = ok;
        out[2] = (u8)value;
        out[3] = (u8)(value >> 8);
        out[4] = GPIO_ReadInputDataBit(ADC_DRDY_PORT, ADC_DRDY_PIN) ? 1u : 0u;
        s_manual_last_tick = OSTimeGet();
        hl_send(HL_RSP_ADC_REG, out, 5);
        break;
    }

    case HL_CMD_ADC_TRACE:
    {
        u16 trace[8];
        u8 count = ads131_response_trace(trace);
        out[0] = count;
        for (i = 0; i < count; i++) {
            out[1 + i * 2] = (u8)trace[i];
            out[2 + i * 2] = (u8)(trace[i] >> 8);
        }
        hl_send(HL_RSP_ADC_TRACE, out, (u8)(1 + count * 2));
        break;
    }

    case HL_CMD_ADC_FRAME:
    {
        u32 frame[6];
        ads131_get_diag_frame(frame);
        for (i = 0; i < 6; i++) {
            out[i * 3] = (u8)(frame[i] >> 16);
            out[i * 3 + 1] = (u8)(frame[i] >> 8);
            out[i * 3 + 2] = (u8)frame[i];
        }
        hl_send(HL_RSP_ADC_FRAME, out, 18);
        break;
    }

    case HL_CMD_DUT_VER_REQ:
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
        hl_manual_leave();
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

static void hl_jump_boot_parse(u8 b)
{
    if (b != s_jump_boot_packet[s_jump_boot_idx]) {
        s_jump_boot_idx = (b == s_jump_boot_packet[0]) ? 1u : 0u;
        return;
    }

    s_jump_boot_idx++;
    if (s_jump_boot_idx >= sizeof(s_jump_boot_packet)) {
        s_jump_boot_idx = 0;
        hl_manual_leave();
        iap_request_upgrade();  /* 写标记成功则直接复位；失败保持 APP */
    }
}

/* ---------------- 任务 ---------------- */
void host_link_init(void)
{
    s_bridge = 0;
    s_baud_code = 2;
    s_rx_idx = 0;
    s_jump_boot_idx = 0;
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
                hl_jump_boot_parse(b);
                hl_parse(b);
            }
        }
        if (test_flow_manual() &&
            (OSTimeGet() - s_manual_last_tick) > HL_MANUAL_TIMEOUT_TICK) {
            hl_manual_leave();              /* 断链兜底：继电器、开机键、按键灯全关 */
        }
        OSTimeDly(2);                       /* 2ms：115200 下约 23B/次，环形缓冲够用 */
    }
}
