/* uC/OS-II Cortex-M3 port translated from the existing Keil os_cpu_a.asm. */
.syntax unified
.cpu cortex-m3
.thumb

.text

.global OS_CPU_SR_Save
.thumb_func
.type OS_CPU_SR_Save, %function
OS_CPU_SR_Save:
    mrs r0, PRIMASK
    cpsid i
    bx lr

.global OS_CPU_SR_Restore
.thumb_func
.type OS_CPU_SR_Restore, %function
OS_CPU_SR_Restore:
    msr PRIMASK, r0
    bx lr

.global OSStartHighRdy
.thumb_func
.type OSStartHighRdy, %function
OSStartHighRdy:
    ldr r0, =0xE000ED22
    movs r1, #0xFF
    strb r1, [r0]

    movs r0, #0
    msr PSP, r0

    ldr r0, =OSRunning
    movs r1, #1
    strb r1, [r0]

    ldr r0, =0xE000ED04
    ldr r1, =0x10000000
    str r1, [r0]
    cpsie i
.Los_start_hang:
    b .Los_start_hang

.global OSCtxSw
.thumb_func
.type OSCtxSw, %function
OSCtxSw:
    ldr r0, =0xE000ED04
    ldr r1, =0x10000000
    str r1, [r0]
    bx lr

.global OSIntCtxSw
.thumb_func
.type OSIntCtxSw, %function
OSIntCtxSw:
    ldr r0, =0xE000ED04
    ldr r1, =0x10000000
    str r1, [r0]
    bx lr

.global OS_CPU_PendSVHandler
.thumb_func
.type OS_CPU_PendSVHandler, %function
OS_CPU_PendSVHandler:
    cpsid i
    mrs r0, PSP
    cbz r0, .Lpend_sv_nosave

    subs r0, r0, #0x20
    stm r0, {r4-r11}

    ldr r1, =OSTCBCur
    ldr r1, [r1]
    str r0, [r1]

.Lpend_sv_nosave:
    push {lr}
    bl OSTaskSwHook
    pop {lr}

    ldr r0, =OSPrioCur
    ldr r1, =OSPrioHighRdy
    ldrb r2, [r1]
    strb r2, [r0]

    ldr r0, =OSTCBCur
    ldr r1, =OSTCBHighRdy
    ldr r2, [r1]
    str r2, [r0]

    ldr r0, [r2]
    ldm r0, {r4-r11}
    adds r0, r0, #0x20
    msr PSP, r0
    orr lr, lr, #0x04
    cpsie i
    bx lr
.size OS_CPU_PendSVHandler, .-OS_CPU_PendSVHandler
