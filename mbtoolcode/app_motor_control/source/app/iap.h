/**
  ******************************************************************************
  * @file    iap.h
  * @brief   APP 侧 IAP 配合接口：请求进入 boot 升级态
  *
  *  与 boot_jig（MODEM_KS_JIG）约定的固定布局，任何一侧改动必须同步：
  *    APP 区    : 0x08002800 起
  *    元数据块  : 0x08004800
  *      +0  末尾指针（指向自身 0x08004818，即 +24 之后）
  *      +4  Program_Mark  0xFFFFFFFF=APP 有效；其它值=请求升级
  *      +8  校验和
  *      +12 校验长度
  *      +16 校验数据
  *      +20 APP_SIGN 0x14500301
  *      +24 END_MARK 0x145089BD
  ******************************************************************************
  */

#ifndef __IAP_H
#define __IAP_H

#ifdef __cplusplus
 extern "C" {
#endif

#include "my_type.h"

#define IAP_META_ADDR       0x08004800u   /* 元数据块基址 */
#define IAP_MARK_ADDR       0x08004804u   /* Program_Mark */
#define IAP_SIGN_ADDR       0x08004814u   /* APP_SIGN */
#define IAP_END_MARK_ADDR   0x08004818u   /* END_MARK */

#define IAP_MARK_EMPTY      0xFFFFFFFFu   /* 空标记：APP 有效 */
#define IAP_MARK_UPGRADE    0x55AA5A55u   /* 请求升级标记 */

#define IAP_APP_ADDR        0x08002800u   /* APP 起址（boot 跳转目标） */
#define IAP_APP_SIGN        0x14500301u   /* 治具专用签名，与 boot 一致 */

/* 1=元数据块里已有升级请求标记；0=无 */
u8 iap_is_upgrade_pending(void);

/* 置升级标记并复位进 boot。返回 1=已复位（不会返回），0=写标记失败 */
u8 iap_request_upgrade(void);
u8   iap_set_upgrade_flag(void);
void iap_reset_now(void);

/* 读元数据块快照，pw 至少 7 个字：末尾指针/Mark/校验/校验长/校验数/SIGN/END_MARK */
void iap_read_meta(u32 *pw);

#ifdef __cplusplus
}
#endif

#endif /* __IAP_H */
