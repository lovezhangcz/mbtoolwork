# Boot 工程交接说明：大包 IAP（单驱 / 双驱）

> 交付对象：接手方（豆包）。本文自包含，所有路径、地址、引脚、命令均以本文为准。
> 目标：在 `boot/STM32F10x_IAP_combo_bigpack/` 下产出一个 Keil 工程，**恰好 2 个 target**：
> `IAP_ZZ_SW`（单驱）与 `IAP_ZZ_DW`（双驱），两个 target 均 **0 Error 编译通过**，并各自输出 bin。

---

## 1. 素材来源与取用规则

| 用途 | 参考工程 | 只取它什么 |
|---|---|---|
| 大包协议 / 升级主流程 | `ref/boot/STM32F10x_IAP_KS-B1u1_GD2big_m8` | 整个代码基线（已拷贝为当前工程） |
| 单驱硬件 / 跳转地址 / 标记地址 | `ref/boot/STM32F10x_IAP_combo_Sw` | 引脚、APP 地址、Program_Mark 地址、启动判定 |
| 双驱硬件 / 跳转地址 / 标记地址 | `ref/boot/STM32F10x_IAP_combo_GYewdb` | 同上 |
| 上位机 | `ref/boot/ble_serial_bridge.py` | **不改**，它已支持 AA55+CRC16 大包协议 |

**原则**：大包特征（512 字节 `bigpackbuf`、`crcexpack` 扩展长度）来自 KS；硬件与地址来自两个 combo。不要混用 combo 的 ymodem 老协议。

---

## 2. 已核实的硬事实（以此为准）

### 2.1 两个 target 的差异表

| 项 | 单驱 `IAP_ZZ_SW` | 双驱 `IAP_ZZ_DW` |
|---|---|---|
| Device | `STM32F103C8` | `STM32F103RC` |
| Define | `STM32F10X_MD,MODEM_ZZ_SW` | `STM32F10X_HD,MODEM_ZZ_DW` |
| PAGE_SIZE（由 MD/HD 决定） | 1024 | 2048 |
| **ApplicationAddress（APP 起始/跳转）** | `0x08002800`（=10×1024） | `0x08004000`（=8×2048） |
| **Program_Mark_ADDR（升级标记）** | `0x0800F000` | `0x0803D000` |
| Program_Mark_VALUE | `0x55AA5A55` | `0x55AA5A55` |
| UART | USART3 全双工 | UART4 全双工 |
| UART TX / RX 引脚 | PB10 / PB11 | PC10 / PC11 |
| DMA RX / TX | DMA1 Ch3 / Ch2 | DMA2 Ch3 / Ch5 |
| SPEAKER | `GPIOA` Pin6 | `GPIOC` Pin9 |
| READ_SWITCH（按键） | `GPIOB` Pin0 | `GPIOD` Pin1 |
| POWER_LOCK | `GPIOB` Pin9 | `GPIOC` Pin13 |
| LIGHT_BK / LIGHT_HD | `PAout(11)` / `PAout(12)` | 同左 |
| IROM1 | `0x08000000, 0x10000` | `0x08000000, 0x40000` |
| IRAM1 | `0x20000000, 0x5000` | `0x20000000, 0xC000` |
| OutputName | `iap_ZZ_SW` | `iap_ZZ_DW` |

> APP 地址已用应用工程反证：单驱 `app_main.c` 中 `NVIC_SetVectorTable(NVIC_VectTab_FLASH, 0x2800)`；双驱为 `0x4000`。**不要**用 0x5000。

### 2.2 大包协议（`src/bbcpro_bb.c`，勿改）

- 帧格式：`55 AA` + 字段 + 数据 + 2 字节 CRC16（硬件 CRC 外设）。
- 大包长度：`crcexpack()` 中 `if(ibuf[2]==0xdb) tlen |= ibuf[10]<<8;` → 单包最大 512 字节（`u8 bigpackbuf[512]`）。
- **收包链路必须完整**：
  `UART IDLE 中断 → USART_USER_IRQ_BBIN(buf,len) → crcexpack() → USART_USER_IRQ_BBAPP(bigpackbuf,tlen)`
  若把 IDLE 直接接到 `BBAPP`（跳过 `BBIN`/`crcexpack`）会解析失败——KS 的 `usartset_u3.c` 全双工分支原本就是这么接的，新工程必须改成接 `BBIN`（已改，见 §4.2）。

### 2.3 combo 的启动判定与跳转（来自 `combo_Sw/main.c`）

```c
// 进入升级态
if((STMFLASH_ReadWord(Program_Mark_ADDR) == Program_Mark_VALUE) || appcompletcheck()==0)
    bootload = 1;
else if(Hall_ReadState()==0x07) hall_boot_waitflg = 1;

// 无升级则跳 APP（宽松校验：只查栈顶是否在 RAM 区间）
if(((*(__IO uint32_t*)ApplicationAddress) & 0x2FFE0000) == 0x20000000){
    JumpAddress = *(__IO uint32_t*)(ApplicationAddress + 4);
    pFunction Jump_To_Application = (pFunction)JumpAddress;
    __set_MSP(*(__IO uint32_t*)ApplicationAddress);
    Jump_To_Application();
}
```
combo 里 `appcompletcheck()` 恒返回 `1`，`Hall_ReadState()` 恒返回 `1`（见 `combo_Sw/src/HallBoot.c`、`main.c`），即：**combo 是纯标记位驱动进入升级，无霍尔/加速度手势**。新工程要照此替换 KS 的 `checkcputypefit()` / `DFU_CheckUserApp()`。

---

## 3. 当前工程位置与进度

工程目录：`d:\keilwork\sourrun\20261128\boot\STM32F10x_IAP_combo_bigpack\`

### 已完成
1. 已从 KS 拷贝 `src/ inc/ MDK-ARM/{iap.uvprojx,iap.uvoptx,clean.bat,flash.lib,RTE/}`（已排除 Objects/Listings）。
   `MDK-ARM/RTE/Device/` 下同时存在 `STM32F103C8` 与 `STM32F103RC`，两个 target 启动文件/conf 都齐。
2. `inc/ymodem.h`：`ApplicationAddress` 已按 target 条件化（DW→8×PAGE，其它→10×PAGE）。
3. `src/dis_update.h`：`DIS_FWDATA_ADDR_START/ERA_START` 已按 target 条件化（DW=0x8004000，其它=0x8002800）。
4. `src/usartset_u3.c`：已加 `#if !defined(MODEM_ZZ_DW)` 整文件守卫；`MODEM_ZZ_SW` 走全双工硬件且 `USART_USER_IRQ_U3 → USART_USER_IRQ_BBIN`（正确的收包链路）。
5. 已新建 `src/usartset_u4.c`：`#if defined(MODEM_ZZ_DW)`，UART4 全双工、PC10/PC11、DMA2 Ch3(RX)/Ch5(TX)、IDLE→`USART_USER_IRQ_BBIN`，并把 `USART_Initial_u4/BufferTxTrig_u4/UsartClose_u4` 别名到 `_bb`。

### 未完成（TODO）
- **`src/main.c` 仍是 KS 原版**，未做任何 ZZ 适配（这是主要工作量）。
- `MDK-ARM/iap.uvprojx` 仍是 KS 的 64 个 target 原文件，需重建为仅 2 个 target。
- 尚未编译验证。

> 附：`src/main.c.bak` 是拷贝时带入的备份，未被工程引用，可删。

---

## 4. 剩余 TODO（按顺序执行）

### 4.1 改造 `src/main.c`（基于 KS 现文件，保留大包主循环）

#### 4.1.1 补 target 专属 `soft_mode` / `BootSoftVersion`（**否则编译不过**）
KS 里这两个符号只在 `#if defined(MODEM_KS_xxx)` 分支中定义，ZZ 两个宏没有对应分支。在 `soft_mode` 那一串 `#if` 之后（约 L327 附近）追加：

```c
#if defined(MODEM_ZZ_DW)
	char soft_mode[]={'Z','Z','-','D','W',0};
	__attribute__((at(0x8001300))) const char BootSoftVersion[]="BootSoftVersion-Date-20261129--Model-ZZ-DW____CH32F103CP";
#elif defined(MODEM_ZZ_SW)
	char soft_mode[]={'Z','Z','-','S','W',0};
	__attribute__((at(0x8001300))) const char BootSoftVersion[]="BootSoftVersion-Date-20261129--Model-ZZ-SW____CH32F103CP";
#endif
```
（`soft_version` 在 L89 已无条件定义，不用动。）

#### 4.1.2 硬件宏（替换 L501–654 那一大串 `#if defined(MODEM_KS_...)` 的最终 `#else`）
在最前面加两个分支（放在整条链的最上方即可，确保 ZZ 命中）：

```c
#if defined(MODEM_ZZ_DW)
	#define SPEAKERPORT_RCC   RCC_APB2Periph_GPIOC
	#define SPEAKERPORT       GPIOC
	#define SPEAKERPIN        GPIO_Pin_9
	#define READ_SWITCHIO_RCC RCC_APB2Periph_GPIOD
	#define READ_SWITCHIO_PORT GPIOD
	#define READ_SWITCHIO_PIN GPIO_Pin_1
	#define READ_SWITCH       GPIO_ReadInputDataBit(GPIOD, GPIO_Pin_1)
	#define POWER_LOCK_RCC    RCC_APB2Periph_GPIOC
	#define POWER_LOCK_PORT   GPIOC
	#define POWER_LOCK_PIN    GPIO_Pin_13
	#define SET_POWER_LOCK    GPIO_SetBits(GPIOC, GPIO_Pin_13)
	#define SET_POWER_UNLOCK  GPIO_ResetBits(GPIOC, GPIO_Pin_13)
#elif defined(MODEM_ZZ_SW)
	#define SPEAKERPORT_RCC   RCC_APB2Periph_GPIOA
	#define SPEAKERPORT       GPIOA
	#define SPEAKERPIN        GPIO_Pin_6
	#define READ_SWITCHIO_RCC RCC_APB2Periph_GPIOB
	#define READ_SWITCHIO_PORT GPIOB
	#define READ_SWITCHIO_PIN GPIO_Pin_0
	#define READ_SWITCH       GPIO_ReadInputDataBit(GPIOB, GPIO_Pin_0)
	#define POWER_LOCK_RCC    RCC_APB2Periph_GPIOB
	#define POWER_LOCK_PORT   GPIOB
	#define POWER_LOCK_PIN    GPIO_Pin_9
	#define SET_POWER_LOCK    GPIO_SetBits(GPIOB, GPIO_Pin_9)
	#define SET_POWER_UNLOCK  GPIO_ResetBits(GPIOB, GPIO_Pin_9)
#endif
```
> HALL 引脚宏：ZZ 不用（见 4.1.4 把 `Hall_ReadState` 改成恒返回 1，`hall_ini` 只关 JTAG）。若原 `hall_ini` 仍引用 `HALL_A_PIN` 等宏，按 4.1.4 一并改写。

#### 4.1.3 升级标记地址（替换 L656–662 附近的注释定义）
```c
#if defined(MODEM_ZZ_DW)
	#define Program_Mark_ADDR  0x0803D000
#else
	#define Program_Mark_ADDR  0x0800F000
#endif
#define Program_Mark_VALUE 0x55AA5A55
```

#### 4.1.4 用 combo 风格替换 Hall / 完成度 / CPU 校验
- 删除或 `#if 0` 掉：`checkcputypefit()`（L422）、`DFU_CheckUserApp()`（L456）、`BootCpuTypeFlg[]`（L420）、`APP_END_INDX_ADDRESS` 一组（L431–437，若别处不再引用）。
- 新增/改写：
```c
u8 Hall_ReadState(void){ return 1; }        // combo 行为：无手势，纯标记位
u8 appcompletcheck(void){ return 1; }       // combo 行为
void hall_ini(void){                        // 只做 JTAG 禁用
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_AFIO, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_SWJ_JTAGDisable, ENABLE);
}
```

#### 4.1.5 改写 `main()` 的启动判定（KS `main` 在 L820–951）
把 KS 的：
```c
cputypechedkflgrev=1;//checkcputypefit();
bootchedkflgrev=DFU_CheckUserApp();
if(cputypechedkflgrev==0 || bootchedkflgrev==0 ||(Hall_ReadState()==0x07)){ ...初始化... }
if(cputypechedkflgrev==0 || bootchedkflgrev==0 ){ bootload=1; }
if(cputypechedkflgrev==0){ cputype_boot_waitflg=1; }
```
改为 combo 语义：
```c
if((STMFLASH_ReadWord(Program_Mark_ADDR) == Program_Mark_VALUE) || (Hall_ReadState()==0x07)){
	speakerInit(); LockInit(); USART_Initial_bb(115200);
	RCC_AHBPeriphClockCmd(RCC_AHBPeriph_CRC, ENABLE);
	Time3Init();
}
if((STMFLASH_ReadWord(Program_Mark_ADDR) == Program_Mark_VALUE) || appcompletcheck()==0){
	bootload=1;
}else{
	if(Hall_ReadState()==0x07) hall_boot_waitflg=1;
}
```
升级完成分支（原 L888–909）里 `updatacheck()` 成功后，把
```c
cputypechedkflgrev=checkcputypefit();
bootchedkflgrev=DFU_CheckUserApp();
if(cputypechedkflgrev==1 && bootchedkflgrev==1){ ... bootload=0; }
else{ cputype_boot_waitflg=1; }
```
改为（保持"校验通过即允许跳转"）：
```c
if(updatacheck()){
	DisDataPool.checkokflg=1;
	DisDataPool.jumpdelay=999999;
	bootload=0;
}
DisDataPool.finishflg=2;
```

#### 4.1.6 必须保留（大包主循环主体，勿动）
- 500Hz 时基与 `g_tick500hz / g_tick500hz_main / thisstaticcnt` 逻辑。
- 定时发 `DIS_makesendpackpp()` → `BufferTxTrig_bb(sendbuff, 20+10+4)`。
- `DisDataPool.finishflg==1` → `updatacheck()` 流程。
- 跳转前 `UsartClose_bb(); Time3Close(); IWDG_Init(4,2777);`。
- 时基函数 `Time3Init/Time3Close/TIM3_IRQHandler` 保持 TIM3（KS 已验证，非板级强绑定；如坚持对齐 combo 的 TIM4/TIM2，需同步改 IRQ 名与 NVIC 通道）。

#### 4.1.7 保留的全局定义（在 main.c 底部）
`u8 spk_req=0;`（L1101）、`u8 displaybybte[2]={0,0};`（L1173）、`DISPLAYPRO()` 空桩（L1213）——其他文件 extern 引用，不能删。

### 4.2 串口驱动取舍（关键）
`usartset_u1.c`、`usartset_u3.c`、`usartset_u4.c` **都是 `_bb` API 的互斥实现**
（各自用 `#define USART_Initial_uX USART_Initial_bb` 把函数"定义成" `_bb`）：
- ZZ_SW：由 `usartset_u3.c` 提供 `_bb`（已改好）。
- ZZ_DW：由 `usartset_u4.c` 提供 `_bb`（已建好）。
- `usartset_u1.c`：**两个新 target 都不要加进工程**（否则重复定义 `USART_Initial_bb/BufferTxTrig_bb/UsartClose_bb`）。
> `M8` 原工程是靠 `usartset_u3.c` 的 `IncludeInBuild=0` + `usartset_u1.c` 参与编译；新工程反过来：`u1.c` 不加入文件列表，`u3.c`/`u4.c` 都加入、靠 `#if` 各取所需。

### 4.3 重建 `MDK-ARM/iap.uvprojx`（只留 2 个 target）

做法：以现有文件的 `IAP_KS_M8` 节点为模板，复制出 2 份，改字段，删除其余 63 个 target。逐字段取值：

**公共**
- `PackID`：`Keil.STM32F1xx_DFP.10.0.3`（本机已验证可编译；RC 也用 10.0.3 的 RTE）
- `OutputDirectory`：`.\Objects\`；`ListingPath`：`.\Listings\`
- `CreateHexFile`：`0`（只要 bin）
- `AfterMake/RunUserProg1`：`1`
- `UserProg1Name`：SW=`fromelf.exe --bin -o ./iap_ZZ_SW.bin ./Objects/iap_ZZ_SW.axf`；DW=`fromelf.exe --bin -o ./iap_ZZ_DW.bin ./Objects/iap_ZZ_DW.axf`
- 文件组（Source Group 1）：
  `aes.c, bbcpro_bb.c, dis_update.c, flash_port.c, GD32_ADD.c, main.c, stm32f10x_bkp.c, stm32f10x_pwr.c, usartset_u3.c, usartset_u4.c` + `bbcpro.h`(FileType=5)
  **不加**：`usartset_u1.c、uart.c、ymodem.c、flash.c、flash_env.c、rgb_pwm.c`

**`IAP_ZZ_SW`**
| 元素 | 值 |
|---|---|
| Device / Vendor | `STM32F103C8` / `STMicroelectronics` |
| Cpu | `IROM(0x08000000,0x10000) IRAM(0x20000000,0x5000) CPUTYPE("Cortex-M3") CLOCK(12000000) ELITTLE` |
| DeviceId | `4235` |
| RegisterFile | `$$Device:STM32F103C8$Device\Include\stm32f10x.h` |
| SFDFile | `$$Device:STM32F103C8$SVD\STM32F103xx.svd` |
| FlashDriverDll | `UL2CM3(-S0 -C0 -P0 -FD20000000 -FC1000 -FN1 -FF0STM32F10x_128 -FS08000000 -FL020000 -FP0($$Device:STM32F103C8$Flash\STM32F10x_128.FLM))` |
| Define | `STM32F10X_MD,MODEM_ZZ_SW` |
| IncludePath | `..\inc;.\RTE\Device\STM32F103C8` |
| OutputName | `iap_ZZ_SW` |
| OnChipMemories | IROM 0x8000000/0x10000；IRAM 0x20000000/0x5000；OCR_RVCT4 0x8000000/0x2800(或 0x10000)；OCR_RVCT9 0x20000000/0x5000 |

**`IAP_ZZ_DW`**
| 元素 | 值 |
|---|---|
| Device / Vendor | `STM32F103RC` / `STMicroelectronics` |
| Cpu | `IRAM(0x20000000,0xC000) IROM(0x08000000,0x40000) CPUTYPE("Cortex-M3") CLOCK(12000000) ELITTLE` |
| DeviceId | `0` |
| RegisterFile | `$$Device:STM32F103RC$Device\Include\stm32f10x.h` |
| SFDFile | `$$Device:STM32F103RC$SVD\STM32F103xx.svd` |
| FlashDriverDll | `UL2CM3(-S0 -C0 -P0 -FD20000000 -FC1000 -FN1 -FF0STM32F10x_512 -FS08000000 -FL080000 -FP0($$Device:STM32F103RC$Flash\STM32F10x_512.FLM))` |
| Define | `STM32F10X_HD,MODEM_ZZ_DW` |
| IncludePath | `..\inc;.\RTE\Device\STM32F103RC` |
| OutputName | `iap_ZZ_DW` |
| OnChipMemories | IROM 0x8000000/0x40000；IRAM 0x20000000/0xC000；OCR_RVCT4 0x8000000/0x40000；OCR_RVCT9 0x20000000/0xC000 |

> `iap.uvoptx` 里还是 64 个 target 的旧配置，可整份删除（Keil 会重建）或不再理会。
> RTE 不需要手写：`MDK-ARM/RTE/Device/STM32F103C8` 与 `.../STM32F103RC` 已存在，`::CMSIS`/`::Device` 组会自动解析 StdPeriph 源与启动文件。

### 4.4 编译验证
```powershell
$UV = "C:\Keil_v5\UV4\UV4.exe"
$proj = "d:\keilwork\sourrun\20261128\boot\STM32F10x_IAP_combo_bigpack\MDK-ARM\iap.uvprojx"
foreach($t in @('IAP_ZZ_SW','IAP_ZZ_DW')){
  $log = "d:\keilwork\sourrun\20261128\boot\STM32F10x_IAP_combo_bigpack\MDK-ARM\$t.build.log"
  $p = Start-Process -FilePath $UV -ArgumentList '-r',$proj,'-t',$t,'-j0','-o',$log -Wait -PassThru -NoNewWindow
  "TARGET=$t ExitCode=$($p.ExitCode)"
}
```
- 退出码：`0`=无错无警；`1`=仅警告（视为成功）；`2`=有错误；`3`=致命。
- 通过标准：两个 target 均 `0 Error(s)`，且 `MDK-ARM/iap_ZZ_SW.bin`、`MDK-ARM/iap_ZZ_DW.bin` 生成。

---

## 5. 符号契约（`main.c` 必须提供，其他文件会引用）

| 符号 | 被谁引用 |
|---|---|
| `void USART_USER_IRQ_BBAPP(u8 *pdata,u16 dlen)` | `bbcpro_bb.c`（`BBIN` 解码后回调） |
| `void DISPLAYPRO(u8 *dbuf)` | `bbcpro_bb.c` |
| `u8 displaybybte[2]` | `dis_update.c`（extern） |
| `u8 spk_req` | `main.c` 内 / `send_device_model` |
| `u8 soft_mode[]`、`char soft_version[5]` | `send_device_model()` |
| `USART_Initial_bb / BufferTxTrig_bb / UsartClose_bb` | 由 `u3.c`(SW) 或 `u4.c`(DW) 提供 |
| `u8 USART_USER_IRQ_BBIN(u8*,u16)` | 定义在 `bbcpro_bb.c`，由串口 IDLE 中断调用 |

`bbcpro.h` 中 `DISPLAYPRO` / `USART_USER_IRQ_BBAPP` 的声明保持不动。

---

## 6. 构建/环境已知踩坑

1. **Pack 依赖**：`Keil.STM32F1xx_DFP` 提供 StdPeriph 源与启动文件（仓库里没有 `stm32f10x_gpio.c` 等）。本机 `10.0.3` 已验证 M8 目标 0 Error（9 warning）。
2. **UV4 退出码拿不到**：直接 `& UV4.exe` 返回空；必须 `Start-Process -Wait -PassThru`。
3. **重复定义 `_bb`**：`u1/u3/u4` 只能有一个参与编译（见 §4.2）。
4. **大包解析失败**：IDLE 必须接 `USART_USER_IRQ_BBIN`，不能接 `BBAPP`。
5. **设备宏与库开关**：C8 用 `STM32F10X_MD`，RC 用 `STM32F10X_HD`；配 `stm32f10x_conf.h`（RTE 内已给）。宏错会导致库符号/中断定义不匹配。
6. **`inc\.DS_Store`**：macOS 垃圾文件，可忽略/删除。

---

## 7. 参考文件索引

| 内容 | 路径 |
|---|---|
| 大包基线（整工程） | `ref/boot/STM32F10x_IAP_KS-B1u1_GD2big_m8/` |
| 大包协议实现 | `boot/STM32F10x_IAP_combo_bigpack/src/bbcpro_bb.c`（`crcexpack`/`USART_USER_IRQ_BBIN`/`bigpackbuf`） |
| 升级写 Flash / 校验 | `boot/STM32F10x_IAP_combo_bigpack/src/dis_update.c`（`dis_update_pro`/`updatacheck`） |
| 单驱硬件/判定/跳转 | `ref/boot/STM32F10x_IAP_combo_Sw/src/main.c`（L94–124 硬件、L248–380 主流程、L180 `appcompletcheck`）、`src/HallBoot.c` |
| 双驱硬件/判定/跳转 | `ref/boot/STM32F10x_IAP_combo_GYewdb/src/main.c`（L90–119 硬件、L253–370 主流程） |
| 单驱/双驱串口参考 | `ref/boot/STM32F10x_IAP_combo_Sw/src/uart.c`（`MODEM_ZZ_DW` 分支即 UART4/DMA2） |
| 应用侧地址佐证 | `ref/single_motor_new_close/app_motor_control/source/app_main.c:63`（0x2800）、`ref/Dua_motor_pp_newstb2/app_motor_control/source/app_main.c:67`（0x4000） |
| 上位机 | `ref/boot/ble_serial_bridge.py`（无需改） |

---

## 8. 验收清单

- [x] `main.c` 已加 ZZ 的 `soft_mode`/`BootSoftVersion`/硬件宏/`Program_Mark`，并删除 KS 的 CPU 校验。
- [x] `Hall_ReadState()==1`、`appcompletcheck()==1`、`hall_ini()` 仅关 JTAG。
- [x] 启动判定与跳转改为 combo 语义（标记位 + 栈顶检查）。
- [x] `IAP_ZZ_SW`、`IAP_ZZ_DW` 两个 target 字段与 §4.3 一致；文件列表含 `u3.c`+`u4.c`、不含 `u1.c`。
- [x] 两个 target 均 `0 Error(s)`；`iap_ZZ_SW.bin`、`iap_ZZ_DW.bin` 已生成。

---

## 9. 本轮完成记录（2026-11-29）

### 9.1 做了什么

1. **`src/main.c`（编码 GBK，已保持）**
   - 新增 ZZ 块：`MODEM_ZZ_DW` / `MODEM_ZZ_SW` 两个 `soft_mode`、`BootSoftVersion`（`at(0x8001300)`）。
   - 新增 ZZ 硬件宏块（接在 KS 宏链最前面，后面 KS 分支原样保留）：扬声器、升级开关、电源锁三组。
   - 删除 KS 的 `BOOT_CPU_CHECK_ADDRESS`/`BootCpuTypeFlg`/`checkcputypefit`/`APP_END_*`/`APP_SIGN_CHECK_VALUE`/`DFU_CheckUserApp`（`SPK_MUTE` 块保留）。
   - 新增 `appcompletcheck()`（return 1）、`Hall_ReadState()`（return 1）。
   - `hall_ini()`：去掉霍尔 GPIO 初始化；**保留** 关 JTAG + `BKP` 时钟 + `PD01` remap + 关 LSE + 关 tamper。
   - `Program_Mark_ADDR`：DW=0x0803D000，SW=0x0800F000；`Program_Mark_VALUE=0x55AA5A55`。
   - `main()` 启动判定 + `finishflg==1` 分支改为 combo 语义（`updatacheck()` 通过即 `checkokflg=1/jumpdelay=999999/bootload=0`）。

2. **`MDK-ARM/iap.uvprojx`**
   - 64 个 target → 2 个：`IAP_ZZ_SW`（STM32F103C8 / `STM32F10X_MD,MODEM_ZZ_SW`）、`IAP_ZZ_DW`（STM32F103RC / `STM32F10X_HD,MODEM_ZZ_DW`）。
   - 文件组 10 个 `.c` + `bbcpro.h`（`aes/bbcpro_bb/dis_update/flash_port/GD32_ADD/main/stm32f10x_bkp/stm32f10x_pwr/usartset_u3/usartset_u4`）。
   - RTE 组件：CMSIS CORE 4.3.0、Device Startup 1.0.0、StdPeriph `CRC/DMA/Flash/Framework/GPIO/IWDG/RCC/TIM/USART`（DFP 2.0.0、CMSIS 4.5.0），C8 用 `startup_stm32f10x_md.s`、RC 用 `_hd.s`，`stm32f10x_conf.h` 取 `RTE\Device\...` 内现成文件。

3. **编译结果（AC5 V5.06 update1）**

   | target | Error | Warning | ROM 合计 | bin | 上限 | BootSoftVersion |
   |---|---|---|---|---|---|---|
   | IAP_ZZ_SW | 0 | 9 | 8972 B（0x230C） | `iap_ZZ_SW.bin` 8972 B | 0x2800 | 0x08001300，含 `ZZ-SW` |
   | IAP_ZZ_DW | 0 | 8 | 9008 B（0x2330） | `iap_ZZ_DW.bin` 9008 B | 0x4000 | 0x08001300，含 `ZZ-DW` |

   两者 bin 均未越过 APP 起始地址（0x08002800 / 0x08004000），`soft_mode` 与 `BootSoftVersion` 已核对。

### 9.2 与本文档不一致的 5 处（都是踩坑后改的）

1. **`--c99` 显式写进 C 编译器 MiscControls**（同时保留 `<uC99>1`）。
   本机 Keil 读 `<uC99>1` 仍按 C90 编译，`dis_update.c` 的 `for(u16 i=...)` / mid-block 声明报 11 个 error；MiscControls 加 `--c99` 后 0 error。
2. **优化等级 `Optim` 用 `<Optim>3`（-O2）**。
   模板 combo_GYewdb 是 `<Optim>1`（-O0），SW 编出 11056 B 超出 0x2800；-O2 后 8972 B。KS 原 M8 工程用的是 `<Optim>4`（-O3）。
3. **两个 target 输出目录分开**：`.\Objects_SW\`+`.\Listings_SW\`、`.\Objects_DW\`+`.\Listings_DW\`（模板共用 `.\Objects\`）。
   共用时切换 target 只按 Build 会复用另一套宏编出的 `.o`，有编错固件的风险。
4. **`hall_ini()` 比 §4.1.4 多留 4 行**（BKP 时钟 / PD01 remap / 关 LSE / 关 tamper）。
   双驱 PC13 是电源锁，tamper 必须关；只删了霍尔 GPIO 初始化。
5. **SW 的 IROM/OCR_RVCT4 用 0x10000**（跟 combo_Sw 参考工程一致），没有设 0x2800 硬上限；boot 是否越界改为看 bin 大小人工核对。

### 9.3 待确认（需要决定或上板验证）

- `g_tick500hz` 在 `TIM3_IRQHandler` 里 `++`、主循环里读，**没有 volatile**。KS 原工程 -O3 也是这么用的；要不要加 `volatile` 待定。
- 只做了编译/Host 验证，**没上板**：UART4（PC10/PC11）+ DMA2_CH5(TX)/CH3(RX)、PD1 升级开关电平、PC13 电源锁、PA6 扬声器需要实机确认。
- Program_Mark 的清除由 APP 侧负责（与 combo 参考一致），APP 工程未改动。

### 9.4 产物与遗留

- 新工程：`MDK-ARM/iap.uvprojx`；原 64 target 备份：`MDK-ARM/iap.uvprojx.orig64`
- 固件：`MDK-ARM/iap_ZZ_SW.bin`、`MDK-ARM/iap_ZZ_DW.bin`
- 改前快照：`src/main.c.bak`（交接前）、`src/main.c.bak_zz`（本轮改前）
- `MDK-ARM/Objects/`、`MDK-ARM/Listings/` 是旧的共用目录残留，可直接删
- `inc/ymodem.h`、`src/usartset.h`、`usartset_u3.c`、`usartset_u4.c` 沿用交接前的改动，本轮未再修改

## 10. 2026-11-29 追加：协议改裸帧 + 代码清理

### 10.1 协议已改为「裸帧」（用户自己动手改的）

上位机 `ref\ble_serial_bridge.py` 的 `IapDownloader` 组的是 **20 字节裸帧**：
`AA 55 | 包CRC(2) | 块数(2) | 保留(10) | 块序号(2) | 0x70 | 命令 | 头CRC16(2)`。
boot 原走 KS 的 BBIN 包裹通道（`crcexpack` 要求首字节 0x55、回程用 `crcinpack` 包 34 字节），与上位机完全对不上，
表现为 19:54 那次「5 次重发后设备无应答」。

现工程已切到裸帧路径（用户用 `#if 0`/`#if 1` 快速开关验证过，本轮清理已把这些开关固化）：

| 位置 | 现状 |
|---|---|
| `src/usartset_u3.c` | `USART_USER_IRQ_U3 = USART_USER_IRQ_BBAPP` |
| `src/usartset_u4.c` | `USART_USER_IRQ_U4 = USART_USER_IRQ_BBAPP` |
| `src/dis_update.c` | 应答 `BufferTxTrig_bb(temsend,20)`（20 字节裸帧） |
| `src/main.c` | `send_device_model()` / `DIS_makesendpackpp()` / 主循环广播 均为裸帧 |

实测（20:04，单驱 SW）：0x10→应答、0x40→应答（首次会因 `flash_erase` 45 页约 1.9 s 超时触发一次重发，第二次 `flash_eraseflg==1` 立即应答，正常）。
卡点在**第一个数据帧 452 B（20+27×16）一次性 `write_gatt_char` 被 Windows 拒（`WinError -2147024809` / E_INVALIDARG）**，
即蓝牙模组单次写入长度受 MTU 限制。用户决定更换蓝牙模组，换好后继续联调。

上位机侧已打 3 处补丁（`ref\ble_serial_bridge.py`，原版备份 `ble_serial_bridge.py.bak`，`py_compile` 通过、未真机复测）：
MTU 自适应块数（`pack_blocks = (max(20, mtu-3)-20)//16`）、写失败打印「字节数 + MTU」、0x10 超时≥3 s / 0x40 信息帧超时≥8 s。

### 10.2 本轮清理（已落地，两个 target 重编 0 Error / 0 Warning）

| 文件 | 改动 | 行数/字节 |
|---|---|---|
| `src/main.c` | 删 KS 型号宏链（约 40 个 `MODEM_KS_*` 分支）；删 KS 引脚 `#elif/#else` 分支；`SPK_MUTE` 收敛为 `#define SPK_MUTE 0`；`send_device_model()` / `DIS_makesendpackpp()` / 主循环三处 `#if 1/#else` 死分支固化；删 `send_device_model()` 里两个已不用的缓冲区；删 `BMS_USED`、注释掉的 `LARG_FLASH_IC_USED` 块 | 1175 → 632 行 |
| `src/dis_update.c` | 应答分支固化裸帧；删 `YModemChecksum()`（无调用）；删 4 个注释掉的 sumcheck 计数与 `uprevcnt`；`dis_update_pro()` 补 `return 1;`；去掉 `#include "bbcpro.h"` | 281 → 250 行 |
| `src/dis_update.h` | 删 `YModemChecksum` 声明 | — |
| `src/usartset_u3.c` | `#if 0` 死块（含 `BBIN` 分支）删掉，直接定义 `BBAPP` 一组宏；删未用的 `u8 i;`/`u16 i;`/`u8 sendlen;`；补末行换行 | 422 → 393 行 |
| `src/usartset_u4.c` | 删未用的 `u16 i;`/`u8 sendlen;` | — |
| `src/bbcpro.h` | 只留 `USART_USER_IRQ_BBAPP` 一个声明（`crcinpack/BBIN/BTCIN/bbruning` 等全部无人引用） | 13 → 4 行 |
| `src/bbcpro_bb.c` | **移出编译单元后删除**（改名 `bbcpro_bb.c.removed`）。与 `ref\STM32F10x_IAP_KS-B1u1_GD2big_m8\src\bbcpro_bb.c` 哈希一致（3DF57397…29BA4），可随时找回 | — |

清理后编译结果（AC5 V5.06 update1，`<Optim>3` = -O2）：

| target | Error | Warning | Code | bin | 上限 | BootSoftVersion |
|---|---|---|---|---|---|---|
| IAP_ZZ_SW | 0 | 0 | 7640 B | `iap_ZZ_SW.bin` **8136 B** | 0x2800 | 0x08001300，含 `ZZ-SW` |
| IAP_ZZ_DW | 0 | 0 | 7620 B | `iap_ZZ_DW.bin` **8184 B** | 0x4000 | 0x08001300，含 `ZZ-DW` |

bin 只比清理前（8224 B / 8272 B）小约 88 B——删掉的基本都是预处理阶段就不参与编译的死分支，
**逻辑无变化**；少掉的主要是 `send_device_model()` 里两个栈上缓冲（`temtxbuf[66]` + `tempdbuf[64]`）。

回滚备份（均可删除）：`src/main.c.bak_clean`、`dis_update.c.bak_clean`、`dis_update.h.bak_clean`、`usartset_u3.c.bak_clean`、`bbcpro.h.bak_clean`。

### 10.3 仍未处理（留待用户确认）

1. `src/` 下 6 个**不在工程文件组里**的源文件：`uart.c`、`ymodem.c`、`usartset_u1.c`、`rgb_pwm.c`、`flash.c`、`flash_env.c`。
   其中 `ymodem.c` 是「MTU 太小、大包方案不可行」时的退路（当前工程未编译它，`main.c` 只 `#include "ymodem.h"` 取 `ApplicationAddress`），
   其余 5 个在本工程内已无调用。删除与否待定。
2. `MDK-ARM/Objects/`、`MDK-ARM/Listings/`（共用输出目录时期的旧残留）可直接删。
3. 待换蓝牙模组后复测大包联调；若新模组 MTU 仅 23（单帧上限 20 B），大包方案物理无法成立（数据帧最小 36 B）。
4. 早前遗留：`-O2` 是否接受、`g_tick500hz` 是否加 `volatile`。
