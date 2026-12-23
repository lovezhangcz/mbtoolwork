/**
  ******************************************************************************
  * @file    host_link.h
  * @brief   上位机链路（UART4 / PC10-PC11）：命令通道 + 屏串口透传
  *
  *  一帧格式（与 boot 的 AA55 升级帧不同，互不干扰）：
  *     A5 5A | LEN | CMD | DATA[0..n-1] | SUM
  *     LEN = 1(CMD) + n + 1(SUM)
  *     SUM = (LEN + CMD + 所有 DATA) & 0xFF
  *
  *  命令：
  *     0x01 PING        回 0x81：4 字节版本
  *     0x02 BRIDGE   DATA[0]=波特率码 0=不变 1=57600 2=115200 3=460800 4=576000 5=921600
  *                      回 0x82：[1]
  *     0x03 UNBRIDGE    回 0x83：[1]，并让 MCU 重刷主页
  *     0x04 STATUS      回 0x84：[active, baudcode, rxB0..3, txB0..3]
  *     0x05 UPGRADE     回 0x85：[1] 后置 Program_Mark 并复位进 boot
  *     0x06 INFO        回 0x86：APP起址(4) SIGN(4) Mark(4) 元数据7字(28)
  *     0x10 VGUS_RAW    DATA 原样转发给屏（不进透传模式，只发不收）
  *     0x11 VGUS_READ   DATA 原样转发给屏，并等 300ms 收回屏的应答（最多 40B）
  *                      回 0x91：屏回的原始字节（无数据则 n=0）
  *     0x27 DUT_VER_REQ 仅人工模式：清旧接收，向被测主板发原生 0x9B，回 0xA7：[接受]
  *     0x28 DUT_COMM_STATUS 回 0xA8：版本有效/在线/周期包、机型版本、USART2 计数(28B)
  *
  *  屏透传：PC 的字节原样送到 USART3；屏的回复原样送回 PC。
  *  退出条件：① PC 发 UNBRIDGE ② 收到退出序列 AA 55 AA 55 45 58
  *            ③ 连续 30s 无数据（自动退出，防止屏被长期占用）
  ******************************************************************************
  */

#ifndef __HOST_LINK_H
#define __HOST_LINK_H

#ifdef __cplusplus
 extern "C" {
#endif

#include "my_type.h"

void host_link_init(void);
void host_link_task(void *p_arg);       /* uCOS 任务，2ms 周期 */

u8   host_link_bridge_active(void);     /* 1=屏透传中 */
u8   host_link_baud_code(void);         /* 当前透传波特率码 */
void host_link_exit_bridge(void);       /* 主动退出透传（恢复 115200） */

#ifdef __cplusplus
}
#endif

#endif /* __HOST_LINK_H */
