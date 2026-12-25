/* STM32F103RC Boot layout, matching the Keil boot_jig target. */
ENTRY(Reset_Handler)

MEMORY
{
    FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 0x00002800
    RAM   (xrw) : ORIGIN = 0x20000000, LENGTH = 0x0000C000
}

_estack = ORIGIN(RAM) + LENGTH(RAM);
_Min_Heap_Size  = 0x800;
_Min_Stack_Size = 0xC00;

SECTIONS
{
    .isr_vector ORIGIN(FLASH) :
    {
        . = ALIGN(4);
        KEEP(*(.isr_vector))
        . = ALIGN(4);
    } > FLASH

    /* Small early objects use the space before the fixed Boot information. */
    .early_text :
    {
        . = ALIGN(4);
        *(.text.Reset_Handler)
        *(.text.Default_Handler)
        *system_stm32f10x.o(.text .text.* .rodata .rodata.*)
        *stm32f10x_iwdg.o(.text .text.* .rodata .rodata.*)
        *misc.o(.text .text.* .rodata .rodata.*)
        *main.o(.text .text.* .rodata .rodata.*)
        *dis_update.o(.text .text.* .rodata .rodata.*)
        *flash_port.o(.text .text.* .rodata .rodata.*)
        *GD32_ADD.o(.text .text.* .rodata .rodata.*)
        *stm32f10x_bkp.o(.text .text.* .rodata .rodata.*)
        *stm32f10x_pwr.o(.text .text.* .rodata .rodata.*)
        . = ALIGN(4);
    } > FLASH

    .boot_version 0x08001300 :
    {
        . = ALIGN(4);
        KEEP(*(.boot_version))
        . = ALIGN(4);
    } > FLASH
    ASSERT(SIZEOF(.boot_version) <= 64, "Boot version exceeds its 64-byte slot")

    .boot_cpu_flags 0x08001340 :
    {
        . = ALIGN(4);
        KEEP(*(.boot_cpu_flags))
        . = ALIGN(4);
    } > FLASH
    ASSERT(SIZEOF(.boot_cpu_flags) == 20, "Boot CPU flags must remain 20 bytes")

    .text 0x08001380 :
    {
        . = ALIGN(4);
        *(.text)
        *(.text*)
        *(.rodata)
        *(.rodata*)
        *(.glue_7)
        *(.glue_7t)
        KEEP(*(.init))
        KEEP(*(.fini))

        . = ALIGN(4);
        KEEP(*(.preinit_array*))
        . = ALIGN(4);
        PROVIDE_HIDDEN(__preinit_array_start = .);
        KEEP(*(.preinit_array))
        PROVIDE_HIDDEN(__preinit_array_end = .);
        . = ALIGN(4);
        PROVIDE_HIDDEN(__init_array_start = .);
        KEEP(*(SORT(.init_array.*)))
        KEEP(*(.init_array))
        PROVIDE_HIDDEN(__init_array_end = .);
        . = ALIGN(4);
        PROVIDE_HIDDEN(__fini_array_start = .);
        KEEP(*(SORT(.fini_array.*)))
        KEEP(*(.fini_array))
        PROVIDE_HIDDEN(__fini_array_end = .);
        . = ALIGN(4);
    } > FLASH

    .ARM.extab :
    {
        *(.ARM.extab* .gnu.linkonce.armextab.*)
    } > FLASH

    .ARM.exidx :
    {
        PROVIDE_HIDDEN(__exidx_start = .);
        *(.ARM.exidx* .gnu.linkonce.armexidx.*)
        PROVIDE_HIDDEN(__exidx_end = .);
    } > FLASH

    _sidata = LOADADDR(.data);
    .data :
    {
        . = ALIGN(4);
        _sdata = .;
        *(.data)
        *(.data*)
        . = ALIGN(4);
        _edata = .;
    } > RAM AT > FLASH

    .bss (NOLOAD) :
    {
        . = ALIGN(4);
        _sbss = .;
        __bss_start__ = _sbss;
        *(.bss)
        *(.bss*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
        __bss_end__ = _ebss;
    } > RAM

    ._user_heap_stack (NOLOAD) :
    {
        . = ALIGN(8);
        PROVIDE(end = .);
        PROVIDE(_end = .);
        . = . + _Min_Heap_Size;
        . = . + _Min_Stack_Size;
        . = ALIGN(8);
    } > RAM
}
