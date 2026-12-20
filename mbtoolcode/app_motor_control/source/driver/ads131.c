/**
  ******************************************************************************
  * @file    ads131.c
  * @brief   ADS131M04 驱动实现（硬件 SPI1 Mode1，24bit 字长，突发式采样）
  *
  * 要点：
  *  - CLKIN(PC5) 无定时器通道：仅在一次采样事务内由软件循环翻转提供主时钟，
  *    等待 DRDY 的过程中也持续翻转；事务间 CLKIN 停振，ADC 暂停转换，无影响。
  *  - SPI1 模式1（CPOL=0, CPHA=2Edge），8bit 帧 x3 拼 24bit 字，MSB 先。
  *  - 帧结构（24bit 字，共 6 字）：
  *      DIN : [命令字(高16位有效)] [0] [0] [0] [0] [0]
  *      DOUT: [上帧命令响应] [CH0] [CH1] [CH2] [CH3] [CRC=0]
  *  - 默认 CRC 关闭、增益全通道 x1、OSR=1024，数据率约 fCLKIN/2048。
  ******************************************************************************
  */

#include "stm32f10x.h"
#include "ads131.h"
#include "board.h"

/* ---------------- 命令字（16bit，发送时 <<8） ---------------- */
#define ADS131_CMD_NULL     0x0000u
#define ADS131_CMD_RESET    0x0011u
#define ADS131_CMD_RREG(id) (0xA000u | ((u16)(id) << 7))   /* 读 1 个寄存器 */

/* 寄存器地址 */
#define ADS131_REG_ID       0x00u

/* ---------------- 板级分压比例表（按原理图 V2.0 核对值） ------------------
 * mv(被测) = raw_to_uv(raw) / 1000 * DIV_TOP / DIV_BOT
 *   母线: R24=200K / R29=10K  -> 21:1   42V  -> ADC 2.00V
 *   12V : R25=47K  / R30=10K  -> 5.7:1  12V  -> ADC 2.11V
 *   5V  : R26=30K  / R31=20K  -> 2.5:1  5V   -> ADC 2.00V
 *   3.3V: R27=6.2K / R32=10K  -> 1.62:1 3.3V -> ADC 2.04V
 * ★ 四路按图上值均超过 ADS131M04 ±1.2V 满量程（gain=1），会削顶！
 *   已反馈硬件，改电阻后同步修正本表。
 *   比例用 (162,100) 表示 1.62，避免浮点。
 * ------------------------------------------------------------------------ */
typedef struct { u16 top; u16 bot; } div_t;
static const div_t s_div[ADS131_CH_NUM] = {
    /* BUS */ {  21,   1 },   /* 200K/10K  */
    /* 12V */ {  57,  10 },   /* 47K/10K   */
    /* 5V  */ {  25,  10 },   /* 30K/20K   */
    /* 3V3 */ { 162, 100 },   /* 6.2K/10K  */
};

static u16 s_last_response = 0;
static u16 s_response_trace[8];
static u8  s_response_count = 0;
static u32 s_last_frame[6] = {0, 0, 0, 0, 0, 0};
static u32 s_diag_frame[6] = {0, 0, 0, 0, 0, 0};

/* ---------------- 底层操作 ---------------- */
static void cs(u8 v)    { GPIO_WriteBit(ADC_CS_PORT,   ADC_CS_PIN,   v ? Bit_SET : Bit_RESET); }
static u8   drdy(void)  { return GPIO_ReadInputDataBit(ADC_DRDY_PORT, ADC_DRDY_PIN) ? 1u : 0u; }

/* ADS131M04 正常运行要求连续 CLKIN。TIM4 update 触发 DMA1_CH7，
   交替写 PC5 的置位/复位字；TIM4=4MHz 更新，PC5=2MHz 方波，无高频中断。 */
static void clkin_start(void)
{
    static u32 dma_data[2];
    DMA_InitTypeDef dma;
    TIM_TimeBaseInitTypeDef tim;

    dma_data[0] = (u32)ADC_CLKIN_PIN;
    dma_data[1] = ((u32)ADC_CLKIN_PIN) << 16;

    RCC_AHBPeriphClockCmd(RCC_AHBPeriph_DMA1, ENABLE);
    RCC_APB1PeriphClockCmd(RCC_APB1Periph_TIM4, ENABLE);

    TIM_Cmd(TIM4, DISABLE);
    DMA_Cmd(DMA1_Channel7, DISABLE);
    DMA_DeInit(DMA1_Channel7);
    dma.DMA_PeripheralBaseAddr = (u32)&ADC_CLKIN_PORT->BSRR;
    dma.DMA_MemoryBaseAddr = (u32)dma_data;
    dma.DMA_DIR = DMA_DIR_PeripheralDST;
    dma.DMA_BufferSize = 2;
    dma.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
    dma.DMA_MemoryInc = DMA_MemoryInc_Enable;
    dma.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Word;
    dma.DMA_MemoryDataSize = DMA_MemoryDataSize_Word;
    dma.DMA_Mode = DMA_Mode_Circular;
    dma.DMA_Priority = DMA_Priority_High;
    dma.DMA_M2M = DMA_M2M_Disable;
    DMA_Init(DMA1_Channel7, &dma);
    DMA_Cmd(DMA1_Channel7, ENABLE);

    TIM_DeInit(TIM4);
    tim.TIM_Prescaler = 0;
    tim.TIM_Period = (u16)(SystemCoreClock / 4000000uL - 1u);
    tim.TIM_ClockDivision = TIM_CKD_DIV1;
    tim.TIM_CounterMode = TIM_CounterMode_Up;
    tim.TIM_RepetitionCounter = 0;
    TIM_TimeBaseInit(TIM4, &tim);
    TIM_ClearFlag(TIM4, TIM_FLAG_Update);
    TIM_DMACmd(TIM4, TIM_DMA_Update, ENABLE);
    TIM_Cmd(TIM4, ENABLE);
}

static void adc_delay(u32 loops)
{
    while (loops--) {
        __NOP(); __NOP(); __NOP(); __NOP();
    }
}

/* SPI1 收发 8bit（查询式） */
static u8 spi_xfer8(u8 tx)
{
    while (SPI_I2S_GetFlagStatus(ADC_SPI, SPI_I2S_FLAG_TXE) == RESET) {}
    SPI_I2S_SendData(ADC_SPI, tx);
    while (SPI_I2S_GetFlagStatus(ADC_SPI, SPI_I2S_FLAG_RXNE) == RESET) {}
    return (u8)SPI_I2S_ReceiveData(ADC_SPI);
}

/* 收发 24bit 字 */
static u32 spi_xfer24(u32 tx)
{
    u32 rx = 0;
    rx |= (u32)spi_xfer8((u8)(tx >> 16));
    rx = (rx << 8) | spi_xfer8((u8)(tx >> 8));
    rx = (rx << 8) | spi_xfer8((u8)tx);
    return rx;
}

/* 收发一帧（6 个 24bit 字），返回 DOUT 6 字 */
static void xfer_frame(u32 cmd16, u32 dout[6])
{
    u8 i;
    cs(0);
    adc_delay(4);               /* CS 建立及隔离器传输延时 */
    dout[0] = spi_xfer24(((u32)cmd16) << 8);
    for (i = 1; i < 6; i++) {
        dout[i] = spi_xfer24(0);
    }
    /* RXNE 在最后一个采样沿即置位，但 BSY 要到尾随 SCLK 沿后才清零。
       必须等 SPI 空闲再释放 CS，否则每帧少一个时钟，下一帧会累计左移一位。 */
    while (SPI_I2S_GetFlagStatus(ADC_SPI, SPI_I2S_FLAG_BSY) != RESET) {}
    adc_delay(4);               /* 最后一个 SCLK 下降沿到 CS 上升沿 */
    cs(1);
    adc_delay(2);               /* 保证 CS 高脉冲，复位芯片 SPI 接口 */
    for (i = 0; i < 6; i++) {
        s_last_frame[i] = dout[i] & 0x00FFFFFFuL;
    }
    if (s_response_count < 8u) {
        s_response_trace[s_response_count++] = (u16)(dout[0] >> 8);
    }
}

/* CLKIN 由 TIM4+DMA 连续提供，这里只等待 DRDY 拉低。 */
static u8 wait_drdy(u32 max_ticks)
{
    while (max_ticks--) {
        if (!drdy()) {
            return 1;
        }
    }
    return 0;
}

/* 24bit 原始字 -> s32 符号扩展 */
static s32 sext24(u32 v)
{
    v &= 0x00FFFFFFuL;
    if (v & 0x00800000uL) {
        v |= 0xFF000000uL;
    }
    return (s32)v;
}

u8 ads131_init(u16 *id)
{
    GPIO_InitTypeDef GPIO_InitStructure;
    SPI_InitTypeDef  SPI_InitStructure;
    u32 dout[6];
    u16 idv = 0xFFFFu;

    /* SPI1 引脚：SCK(PA5)/MOSI(PA7) 复用推挽，MISO(PA6) 浮空输入 */
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_SPI1, ENABLE);

    GPIO_InitStructure.GPIO_Mode  = GPIO_Mode_AF_PP;
    GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz;
    GPIO_InitStructure.GPIO_Pin   = ADC_SCLK_PIN | ADC_MOSI_PIN;
    GPIO_Init(GPIOA, &GPIO_InitStructure);

    GPIO_InitStructure.GPIO_Mode = GPIO_Mode_IN_FLOATING;
    GPIO_InitStructure.GPIO_Pin  = ADC_MISO_PIN;
    GPIO_Init(GPIOA, &GPIO_InitStructure);

    /* SPI1：主模式、模式1、8bit、MSB 先、软件 NSS、约 4.5MHz */
    SPI_InitStructure.SPI_Direction     = SPI_Direction_2Lines_FullDuplex;
    SPI_InitStructure.SPI_Mode          = SPI_Mode_Master;
    SPI_InitStructure.SPI_DataSize      = SPI_DataSize_8b;
    SPI_InitStructure.SPI_CPOL          = SPI_CPOL_Low;
    SPI_InitStructure.SPI_CPHA          = SPI_CPHA_2Edge;
    SPI_InitStructure.SPI_NSS           = SPI_NSS_Soft;
    SPI_InitStructure.SPI_BaudRatePrescaler = SPI_BaudRatePrescaler_256;
    SPI_InitStructure.SPI_FirstBit      = SPI_FirstBit_MSB;
    SPI_InitStructure.SPI_CRCPolynomial = 7;
    SPI_Init(ADC_SPI, &SPI_InitStructure);
    SPI_Cmd(ADC_SPI, ENABLE);

    cs(1);
    clkin_start();

    s_response_count = 0;

    /* 连续时钟启动后先留出上电/接口稳定时间。 */
    adc_delay(4096);

    /* RESET 使用完整帧；复位后延时覆盖 600 个 CLKIN 的初始化要求。 */
    xfer_frame(ADS131_CMD_RESET, dout);
    adc_delay(4096);

    /* 复位后的第一帧只返回 0xFF24，先取走，不能把它误当成 ID。 */
    xfer_frame(ADS131_CMD_NULL, dout);

    /* RREG 的 ID 在下一帧返回。 */
    xfer_frame(ADS131_CMD_RREG(ADS131_REG_ID), dout);
    xfer_frame(ADS131_CMD_NULL, dout);
    idv = (u16)(dout[0] >> 8);

    if (id) {
        *id = idv;
    }
    /* ID=0x24xx；0xFF24 只是复位应答，0x0000/0xFFFF 分别对应总线拉低/拉高。 */
    return ((idv & 0xFF00u) == 0x2400u) ? 1u : 0u;
}

u8 ads131_read_reg(u8 addr, u16 *value)
{
    u32 dout[6];

    if (addr > 0x3Fu || value == 0) {
        return 0;
    }
    xfer_frame(ADS131_CMD_RREG(addr), dout);
    xfer_frame(ADS131_CMD_NULL, dout);
    *value = (u16)(dout[0] >> 8);
    return 1;
}

u16 ads131_last_response(void)
{
    return s_last_response;
}

u8 ads131_response_trace(u16 trace[8])
{
    u8 i;
    for (i = 0; i < s_response_count; i++) {
        trace[i] = s_response_trace[i];
    }
    return s_response_count;
}

void ads131_save_diag_frame(void)
{
    u8 i;
    for (i = 0; i < 6; i++) {
        s_diag_frame[i] = s_last_frame[i];
    }
}

void ads131_get_diag_frame(u32 frame[6])
{
    u8 i;
    for (i = 0; i < 6; i++) {
        frame[i] = s_diag_frame[i];
    }
}

u8 ads131_read_raw(s32 raw[4])
{
    u32 dout[6];
    u8  i;

    if (!wait_drdy(400000)) {        /* 约几百毫秒量级超时 */
        return 0;
    }
    xfer_frame(ADS131_CMD_NULL, dout);
    s_last_response = (u16)(dout[0] >> 8);
    for (i = 0; i < 4; i++) {
        raw[i] = sext24(dout[i + 1]);
    }
    return 1;
}

u8 ads131_read_avg(s32 raw_avg[4], u8 n)
{
    s64 acc[4] = {0, 0, 0, 0};
    s32 raw[4];
    u8  i, k;

    if (n < 2)  { n = 2; }
    if (n > 64) { n = 64; }

    for (i = 0; i < n; i++) {
        if (!ads131_read_raw(raw)) {
            return 0;
        }
        for (k = 0; k < 4; k++) {
            acc[k] += raw[k];
        }
    }
    for (k = 0; k < 4; k++) {
        raw_avg[k] = (s32)(acc[k] / n);
    }
    return 1;
}

s32 ads131_raw_to_uv(s32 raw)
{
    /* V(uV) = raw / 2^23 * 1.2e6，增益=1 */
    return (s32)(((s64)raw * 1200000) / 8388608);
}

s32 ads131_raw_to_mv(ads131_ch_t ch, s32 raw)
{
    s32 uv = ads131_raw_to_uv(raw);
    if (ch >= ADS131_CH_NUM) {
        return 0;
    }
    return (s32)(((s64)uv * s_div[ch].top) / (s_div[ch].bot * 1000));
}

u8 ads131_read_mv(s32 mv[4])
{
    s32 raw[4];
    u8  i;

    if (!ads131_read_avg(raw, 16)) {
        return 0;
    }
    for (i = 0; i < 4; i++) {
        mv[i] = ads131_raw_to_mv((ads131_ch_t)i, raw[i]);
    }
    return 1;
}
