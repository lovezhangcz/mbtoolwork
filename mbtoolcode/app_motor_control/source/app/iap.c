/**
  ******************************************************************************
  * @file    iap.c
  * @brief   APP 侧 IAP 配合：写 Program_Mark 后复位，交给 boot 收固件
  *
  *  注意：只做"写单字"，不擦页。0xFFFFFFFF -> 0x55AA5A55 是 1->0 的合法编程，
  *        不会破坏同一页里的 SIGN / END_MARK，因此无需擦除（擦除反而会把
  *        元数据清成 0xFF，导致 boot 判定 APP 无效、永远停在升级模式）。
  ******************************************************************************
  */

#include "stm32f10x.h"
#include "my_type.h"
#include "iap.h"

u8 iap_is_upgrade_pending(void)
{
    return (*(volatile u32 *)IAP_MARK_ADDR == IAP_MARK_EMPTY) ? 0u : 1u;
}

void iap_read_meta(u32 *pw)
{
    volatile u32 *p = (volatile u32 *)IAP_META_ADDR;
    u8 i;
    if (pw == 0) {
        return;
    }
    for (i = 0; i < 7; i++) {
        pw[i] = p[i];
    }
}

u8 iap_set_upgrade_flag(void)
{
    FLASH_Status st;

    FLASH_Unlock();
    FLASH_ClearFlag(FLASH_FLAG_EOP | FLASH_FLAG_PGERR | FLASH_FLAG_WRPRTERR);
    st = FLASH_ProgramWord(IAP_MARK_ADDR, IAP_MARK_UPGRADE);
    FLASH_Lock();

    return (st == FLASH_COMPLETE) ? 1u : 0u;
}

void iap_reset_now(void)
{
    __disable_irq();
    NVIC_SystemReset();
    while (1) {
    }
}

u8 iap_request_upgrade(void)
{
    if (!iap_set_upgrade_flag()) {
        return 0u;      /* 写失败：不复位，让上位机看到失败而不是变砖 */
    }

    iap_reset_now();

    return 1u;          /* 不会执行到 */
}
