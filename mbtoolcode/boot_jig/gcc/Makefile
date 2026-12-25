# GCC build for the Keil boot_jig target. Run: make -C mbtoolcode/boot_jig/gcc
CROSS_COMPILE ?= arm-none-eabi-
CC      := $(CROSS_COMPILE)gcc
OBJCOPY := $(CROSS_COMPILE)objcopy
SIZE    := $(CROSS_COMPILE)size

TARGET   := boot_jig
BUILD_DIR ?= build
LD_SCRIPT := boot.ld

CPU_FLAGS := -mcpu=cortex-m3 -mthumb
OPTIMIZATION ?= -Os

DEFINES := \
    -DUSE_STDPERIPH_DRIVER \
    -DSTM32F10X_HD \
    -DMODEM_KS_JIG

INCLUDES := \
    -I../src \
    -I../inc \
    -I../system \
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
    ../system/system_stm32f10x.c \
    ../../fw_lib/CMSIS/CM3/CoreSupport/core_cm3.c \
    ../src/main.c \
    ../src/dis_update.c \
    ../src/aes.c \
    ../src/flash_port.c \
    ../src/GD32_ADD.c \
    ../src/stm32f10x_bkp.c \
    ../src/stm32f10x_pwr.c \
    ../src/usartset_u4.c \
    ../../fw_lib/src/misc.c \
    ../../fw_lib/src/stm32f10x_rcc.c \
    ../../fw_lib/src/stm32f10x_gpio.c \
    ../../fw_lib/src/stm32f10x_tim.c \
    ../../fw_lib/src/stm32f10x_usart.c \
    ../../fw_lib/src/stm32f10x_dma.c \
    ../../fw_lib/src/stm32f10x_flash.c \
    ../../fw_lib/src/stm32f10x_iwdg.c

ASM_SOURCES := \
    ../../gcc_common/startup_stm32f10x_hd.S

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
