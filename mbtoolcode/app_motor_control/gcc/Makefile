# GCC build for the Keil APP target. Run: make -C mbtoolcode/app_motor_control/gcc
CROSS_COMPILE ?= arm-none-eabi-
CC      := $(CROSS_COMPILE)gcc
OBJCOPY := $(CROSS_COMPILE)objcopy
SIZE    := $(CROSS_COMPILE)size

TARGET   := singlewheel_spi
BUILD_DIR ?= build
LD_SCRIPT := app.ld

CPU_FLAGS := -mcpu=cortex-m3 -mthumb
OPTIMIZATION ?= -Os

DEFINES := \
    -DUSE_STDPERIPH_DRIVER \
    -DSTM32F10X_HD

INCLUDES := \
    -I../../ucos2/ports \
    -I../../ucos2/source \
    -I../../ucos2/ucos_cpu \
    -I../source/app \
    -I../source/config \
    -I../source/HAL \
    -I../source/system \
    -I../source/driver \
    -I../source \
    -I../../common \
    -I../../fw_lib/inc \
    -I../../fw_lib/CMSIS/CM3/CoreSupport

CPPFLAGS := $(DEFINES) $(INCLUDES)
CFLAGS := \
    $(CPU_FLAGS) $(OPTIMIZATION) -std=c99 -g3 \
    -Wall -Wextra -ffunction-sections -fdata-sections -fno-common \
    -MMD -MP
ASFLAGS := $(CPU_FLAGS) -g3 -ffunction-sections -fdata-sections -MMD -MP
LDFLAGS := \
    $(CPU_FLAGS) -nostartfiles -T$(LD_SCRIPT) \
    -Wl,-Map=$(BUILD_DIR)/$(TARGET).map,--cref \
    -Wl,--gc-sections -Wl,--print-memory-usage \
    -specs=nano.specs -specs=nosys.specs

C_SOURCES := \
    ../source/system/system_stm32f10x.c \
    ../../fw_lib/CMSIS/CM3/CoreSupport/core_cm3.c \
    ../../ucos2/source/ucos_ii.c \
    ../../ucos2/ports/os_cpu_c.c \
    ../../ucos2/ports/os_dbg.c \
    ../../ucos2/ucos_cpu/cpu_c.c \
    ../source/app/jig_proto.c \
    ../source/app/app_metadata.c \
    ../source/app/vgus.c \
    ../source/app/test_flow.c \
    ../source/app/iap.c \
    ../source/app/host_link.c \
    ../source/app_main.c \
    ../source/tasttimebase.c \
    ../source/HAL/bsp.c \
    ../source/HAL/board.c \
    ../source/HAL/led.c \
    ../source/driver/usart_drv.c \
    ../source/driver/ads131.c \
    ../../common/common.c \
    ../../fw_lib/src/misc.c \
    ../../fw_lib/src/stm32f10x_rcc.c \
    ../../fw_lib/src/stm32f10x_gpio.c \
    ../../fw_lib/src/stm32f10x_tim.c \
    ../../fw_lib/src/stm32f10x_usart.c \
    ../../fw_lib/src/stm32f10x_spi.c \
    ../../fw_lib/src/stm32f10x_dma.c \
    ../../fw_lib/src/stm32f10x_flash.c

ASM_SOURCES := \
    ../../gcc_common/startup_stm32f10x_hd.S \
    os_cpu_a_gcc.S \
    cpu_a_gcc.S

OBJECTS := \
    $(addprefix $(BUILD_DIR)/,$(notdir $(C_SOURCES:.c=.o))) \
    $(addprefix $(BUILD_DIR)/,$(notdir $(ASM_SOURCES:.S=.o)))
DEPS := $(OBJECTS:.o=.d)

vpath %.c $(sort $(dir $(C_SOURCES)))
vpath %.S $(sort $(dir $(ASM_SOURCES)))

.PHONY: all size clean
all: $(BUILD_DIR)/$(TARGET).elf $(BUILD_DIR)/$(TARGET).bin $(BUILD_DIR)/$(TARGET).hex size

$(BUILD_DIR):
	mkdir -p $@

$(BUILD_DIR)/%.o: %.c | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(CFLAGS) -c $< -o $@

$(BUILD_DIR)/%.o: %.S | $(BUILD_DIR)
	$(CC) $(CPPFLAGS) $(ASFLAGS) -c $< -o $@

$(BUILD_DIR)/$(TARGET).elf: $(OBJECTS) $(LD_SCRIPT)
	$(CC) $(LDFLAGS) -Wl,--start-group $(OBJECTS) -lc -lm -lgcc -Wl,--end-group -o $@

$(BUILD_DIR)/$(TARGET).bin: $(BUILD_DIR)/$(TARGET).elf
	$(OBJCOPY) -O binary --gap-fill=0xFF $< $@

$(BUILD_DIR)/$(TARGET).hex: $(BUILD_DIR)/$(TARGET).elf
	$(OBJCOPY) -O ihex $< $@

size: $(BUILD_DIR)/$(TARGET).elf
	$(SIZE) $<

clean:
	$(RM) -r $(BUILD_DIR)

-include $(DEPS)
