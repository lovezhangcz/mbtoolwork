/*
 * GCC startup for STM32F10x high-density devices (Cortex-M3).
 * The vector names match the existing Keil startup file, including the
 * uC/OS-II PendSV and SysTick handlers used by app_motor_control.
 */

.syntax unified
.cpu cortex-m3
.thumb

.section .isr_vector,"a",%progbits
.global g_pfnVectors
.type g_pfnVectors, %object
g_pfnVectors:
    .word _estack
    .word Reset_Handler
    .word NMI_Handler
    .word HardFault_Handler
    .word MemManage_Handler
    .word BusFault_Handler
    .word UsageFault_Handler
    .word 0
    .word 0
    .word 0
    .word 0
    .word SVC_Handler
    .word DebugMon_Handler
    .word 0
    .word OS_CPU_PendSVHandler
    .word OS_CPU_SysTickHandler

    .word WWDG_IRQHandler
    .word PVD_IRQHandler
    .word TAMPER_IRQHandler
    .word RTC_IRQHandler
    .word FLASH_IRQHandler
    .word RCC_IRQHandler
    .word EXTI0_IRQHandler
    .word EXTI1_IRQHandler
    .word EXTI2_IRQHandler
    .word EXTI3_IRQHandler
    .word EXTI4_IRQHandler
    .word DMA1_Channel1_IRQHandler
    .word DMA1_Channel2_IRQHandler
    .word DMA1_Channel3_IRQHandler
    .word DMA1_Channel4_IRQHandler
    .word DMA1_Channel5_IRQHandler
    .word DMA1_Channel6_IRQHandler
    .word DMA1_Channel7_IRQHandler
    .word ADC1_2_IRQHandler
    .word USB_HP_CAN1_TX_IRQHandler
    .word USB_LP_CAN1_RX0_IRQHandler
    .word CAN1_RX1_IRQHandler
    .word CAN1_SCE_IRQHandler
    .word EXTI9_5_IRQHandler
    .word TIM1_BRK_IRQHandler
    .word TIM1_UP_IRQHandler
    .word TIM1_TRG_COM_IRQHandler
    .word TIM1_CC_IRQHandler
    .word TIM2_IRQHandler
    .word TIM3_IRQHandler
    .word TIM4_IRQHandler
    .word I2C1_EV_IRQHandler
    .word I2C1_ER_IRQHandler
    .word I2C2_EV_IRQHandler
    .word I2C2_ER_IRQHandler
    .word SPI1_IRQHandler
    .word SPI2_IRQHandler
    .word USART1_IRQHandler
    .word USART2_IRQHandler
    .word USART3_IRQHandler
    .word EXTI15_10_IRQHandler
    .word RTCAlarm_IRQHandler
    .word USBWakeUp_IRQHandler
    .word TIM8_BRK_IRQHandler
    .word TIM8_UP_IRQHandler
    .word TIM8_TRG_COM_IRQHandler
    .word TIM8_CC_IRQHandler
    .word ADC3_IRQHandler
    .word FSMC_IRQHandler
    .word SDIO_IRQHandler
    .word TIM5_IRQHandler
    .word SPI3_IRQHandler
    .word UART4_IRQHandler
    .word UART5_IRQHandler
    .word TIM6_IRQHandler
    .word TIM7_IRQHandler
    .word DMA2_Channel1_IRQHandler
    .word DMA2_Channel2_IRQHandler
    .word DMA2_Channel3_IRQHandler
    .word DMA2_Channel4_5_IRQHandler
.size g_pfnVectors, .-g_pfnVectors

.section .text.Reset_Handler,"ax",%progbits
.global Reset_Handler
.thumb_func
.type Reset_Handler, %function
Reset_Handler:
    ldr r0, =_sdata
    ldr r1, =_edata
    ldr r2, =_sidata
    subs r3, r1, r0
    ble .Lzero_bss_begin
.Lcopy_data:
    subs r3, r3, #4
    ldr r4, [r2, r3]
    str r4, [r0, r3]
    bne .Lcopy_data

.Lzero_bss_begin:
    ldr r0, =_sbss
    ldr r1, =_ebss
    movs r2, #0
.Lzero_bss:
    cmp r0, r1
    bhs .Lcall_system_init
    stm r0!, {r2}
    b .Lzero_bss

.Lcall_system_init:
    bl SystemInit
    bl main
.Lmain_returned:
    b .Lmain_returned
.size Reset_Handler, .-Reset_Handler

.section .text.Default_Handler,"ax",%progbits
.weak Default_Handler
.thumb_func
.type Default_Handler, %function
Default_Handler:
    b Default_Handler
.size Default_Handler, .-Default_Handler

.macro WEAK_DEFAULT_HANDLER name
    .weak \name
    .thumb_set \name, Default_Handler
.endm

WEAK_DEFAULT_HANDLER NMI_Handler
WEAK_DEFAULT_HANDLER HardFault_Handler
WEAK_DEFAULT_HANDLER MemManage_Handler
WEAK_DEFAULT_HANDLER BusFault_Handler
WEAK_DEFAULT_HANDLER UsageFault_Handler
WEAK_DEFAULT_HANDLER SVC_Handler
WEAK_DEFAULT_HANDLER DebugMon_Handler
WEAK_DEFAULT_HANDLER OS_CPU_PendSVHandler
WEAK_DEFAULT_HANDLER OS_CPU_SysTickHandler
WEAK_DEFAULT_HANDLER WWDG_IRQHandler
WEAK_DEFAULT_HANDLER PVD_IRQHandler
WEAK_DEFAULT_HANDLER TAMPER_IRQHandler
WEAK_DEFAULT_HANDLER RTC_IRQHandler
WEAK_DEFAULT_HANDLER FLASH_IRQHandler
WEAK_DEFAULT_HANDLER RCC_IRQHandler
WEAK_DEFAULT_HANDLER EXTI0_IRQHandler
WEAK_DEFAULT_HANDLER EXTI1_IRQHandler
WEAK_DEFAULT_HANDLER EXTI2_IRQHandler
WEAK_DEFAULT_HANDLER EXTI3_IRQHandler
WEAK_DEFAULT_HANDLER EXTI4_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel1_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel2_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel3_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel4_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel5_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel6_IRQHandler
WEAK_DEFAULT_HANDLER DMA1_Channel7_IRQHandler
WEAK_DEFAULT_HANDLER ADC1_2_IRQHandler
WEAK_DEFAULT_HANDLER USB_HP_CAN1_TX_IRQHandler
WEAK_DEFAULT_HANDLER USB_LP_CAN1_RX0_IRQHandler
WEAK_DEFAULT_HANDLER CAN1_RX1_IRQHandler
WEAK_DEFAULT_HANDLER CAN1_SCE_IRQHandler
WEAK_DEFAULT_HANDLER EXTI9_5_IRQHandler
WEAK_DEFAULT_HANDLER TIM1_BRK_IRQHandler
WEAK_DEFAULT_HANDLER TIM1_UP_IRQHandler
WEAK_DEFAULT_HANDLER TIM1_TRG_COM_IRQHandler
WEAK_DEFAULT_HANDLER TIM1_CC_IRQHandler
WEAK_DEFAULT_HANDLER TIM2_IRQHandler
WEAK_DEFAULT_HANDLER TIM3_IRQHandler
WEAK_DEFAULT_HANDLER TIM4_IRQHandler
WEAK_DEFAULT_HANDLER I2C1_EV_IRQHandler
WEAK_DEFAULT_HANDLER I2C1_ER_IRQHandler
WEAK_DEFAULT_HANDLER I2C2_EV_IRQHandler
WEAK_DEFAULT_HANDLER I2C2_ER_IRQHandler
WEAK_DEFAULT_HANDLER SPI1_IRQHandler
WEAK_DEFAULT_HANDLER SPI2_IRQHandler
WEAK_DEFAULT_HANDLER USART1_IRQHandler
WEAK_DEFAULT_HANDLER USART2_IRQHandler
WEAK_DEFAULT_HANDLER USART3_IRQHandler
WEAK_DEFAULT_HANDLER EXTI15_10_IRQHandler
WEAK_DEFAULT_HANDLER RTCAlarm_IRQHandler
WEAK_DEFAULT_HANDLER USBWakeUp_IRQHandler
WEAK_DEFAULT_HANDLER TIM8_BRK_IRQHandler
WEAK_DEFAULT_HANDLER TIM8_UP_IRQHandler
WEAK_DEFAULT_HANDLER TIM8_TRG_COM_IRQHandler
WEAK_DEFAULT_HANDLER TIM8_CC_IRQHandler
WEAK_DEFAULT_HANDLER ADC3_IRQHandler
WEAK_DEFAULT_HANDLER FSMC_IRQHandler
WEAK_DEFAULT_HANDLER SDIO_IRQHandler
WEAK_DEFAULT_HANDLER TIM5_IRQHandler
WEAK_DEFAULT_HANDLER SPI3_IRQHandler
WEAK_DEFAULT_HANDLER UART4_IRQHandler
WEAK_DEFAULT_HANDLER UART5_IRQHandler
WEAK_DEFAULT_HANDLER TIM6_IRQHandler
WEAK_DEFAULT_HANDLER TIM7_IRQHandler
WEAK_DEFAULT_HANDLER DMA2_Channel1_IRQHandler
WEAK_DEFAULT_HANDLER DMA2_Channel2_IRQHandler
WEAK_DEFAULT_HANDLER DMA2_Channel3_IRQHandler
WEAK_DEFAULT_HANDLER DMA2_Channel4_5_IRQHandler
