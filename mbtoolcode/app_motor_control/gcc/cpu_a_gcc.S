/* uC/CPU Cortex-M3 helpers translated from the existing Keil cpu_a.asm. */
.syntax unified
.cpu cortex-m3
.thumb

.macro THUMB_FUNCTION name
    .global \name
    .thumb_func
    .type \name, %function
\name:
.endm

.text

THUMB_FUNCTION CPU_IntDis
    cpsid i
    bx lr

THUMB_FUNCTION CPU_IntEn
    cpsie i
    bx lr

THUMB_FUNCTION CPU_SR_Save
    mrs r0, PRIMASK
    cpsid i
    bx lr

THUMB_FUNCTION CPU_SR_Restore
    msr PRIMASK, r0
    bx lr

THUMB_FUNCTION CPU_CntLeadZeros
    clz r0, r0
    bx lr

THUMB_FUNCTION CPU_RevBits
    rbit r0, r0
    bx lr

THUMB_FUNCTION CPU_WaitForInt
    wfi
    bx lr

THUMB_FUNCTION CPU_WaitForExcept
    wfe
    bx lr
