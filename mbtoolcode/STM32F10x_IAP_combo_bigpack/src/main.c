/*
 * This file is part of the EasyFlash Library.
 *
 * Copyright (c) 2014, Cargle, <kargoo@qq.com>
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <http://www.gnu.org/licenses/>.
 *
 * Function: Is is an head file for this library. You can see all be called functions.
 * Created on: 2015-01-10
 */


/* Includes ------------------------------------------------------------------*/
#include <stm32f10x.h>
#include "flash.h"
#include "string.h"
#include "ymodem.h"
//#include "uart1.h"
//#include "rgb_pwm.h"

#include "stm32f10x_bkp.h"
#include "stm32f10x_pwr.h"
#include "usartset.h"
#include "dis_update.h"
#include "bbcpro.h"
/** @addtogroup STM32F0xx_IAP
  * @{
  */
typedef  void (*pFunction)(void);

//u32 g_tick500hz=0;
/* Private typedef -----------------------------------------------------------*/
/* Private define ------------------------------------------------------------*/
/* Private macro -------------------------------------------------------------*/
/* Private variables ---------------------------------------------------------*/

//uint8_t FileName[FILE_NAME_LENGTH];

//struct tagUart uartDate;
//extern struct tagUart uartDMA;
//extern uint32_t g_fileSize;
//extern uint32_t g_updateSize;
uint32_t g_updateSize;


volatile u32 g_tick500hz=0;
u32 thisstaticcnt;
u32 g_tick500hz_main;
#if defined(MODEM_ZZ_JIG)
/* 最近一个有效升级协议帧的时标；由 UART4 接收中断更新。 */
volatile u32 g_boot_rx_tick=0;
volatile u8 g_boot_rx_seen=0;
#endif
#define DIS_CC_CNT_BASE 150
#define DIS_CC_CNT_EACH 30

/* Private function prototypes -----------------------------------------------*/
//static void IAP_Init(void);
//static void SerialDownload(void);

/* Private functions ---------------------------------------------------------*/
void RCC_InternalConfiguration(void);
void NVIC_Configuration(void);
void speakerInit(void);
void speaker(int on);
void LockInit(void);
void key_scan(void);
void Time3Init(void);
void Time3Close(void);
void led_control(void);


#define HALL_MAX_WAITCNT 2000
u8 Hall_ReadState(void);
void hall_ini(void);
u32 hall_boot_cnt=0;
u8 hall_boot_waitflg=0;
u8 cputype_boot_waitflg=0;
u8 usartsendbuffer_app[21]={0};
//extern eYM_STAT ymodemstat;


char soft_version[5]={'0','1','0','0',0};
// ---- 型号清单：ZZ 双驱(DW) / ZZ 单驱(SW) / 治具(JIG) ----

#if defined(MODEM_ZZ_JIG)
	char soft_mode[]={'Z','Z','-','J','I','G',0};
	__attribute__((at(0x8001300))) const char BootSoftVersion[]="BootSoftVersion-Date-20261218--Model-ZZ-JIG____GD32F103RC";
#elif defined(MODEM_ZZ_DW)
	char soft_mode[]={'Z','Z','-','D','W',0};
	__attribute__((at(0x8001300))) const char BootSoftVersion[]="BootSoftVersion-Date-20261129--Model-ZZ-DW____CH32F103CP";
#elif defined(MODEM_ZZ_SW)
	char soft_mode[]={'Z','Z','-','S','W',0};
	__attribute__((at(0x8001300))) const char BootSoftVersion[]="BootSoftVersion-Date-20261129--Model-ZZ-SW____CH32F103CP";
#endif

#define SPK_MUTE 0

#if defined(MODEM_ZZ_JIG)
#define APP_END_INDX_ADDRESS  0x08004800
#define APP_END_CHECK_VALUE   0x145089BD
#define APP_SIGN_CHECK_VALUE  0x14500301
#define APP_MAX_END_ADDRESS   0x0803F800
#endif

u8 appcompletcheck(void)
{
#if defined(MODEM_ZZ_JIG)
	/* 与 app_metadata.c 保持一致：末尾标记、升级标志、机型签名。 */
	u32 *indxaddr=(u32*)APP_END_INDX_ADDRESS;
	u32 *psign=(u32*)(APP_END_INDX_ADDRESS+20);
	u32 *checkaddr;
	if(indxaddr[0]<ApplicationAddress || indxaddr[0]>APP_MAX_END_ADDRESS)return 0;
	checkaddr=(u32*)indxaddr[0];
	if(checkaddr[0]==APP_END_CHECK_VALUE && indxaddr[1]==0xFFFFFFFF && psign[0]==APP_SIGN_CHECK_VALUE)
	{
		return 1;
	}
	return 0;
#else
	return 1;
#endif
}



void IWDG_Init(u8 prer,u16 rlr)
{
	IWDG_WriteAccessCmd(IWDG_WriteAccess_Enable);//去保护
	IWDG_SetPrescaler(prer);//预分频
	IWDG_SetReload(rlr);//重装值
	IWDG_ReloadCounter();// 重载计数值
	IWDG_Enable();//开启看门狗
}	
	/*	版本说明
	
20190604增加嗡鸣器响	
	
	
*/

//__attribute__((at(0x8002700))) const char SERIERNUM[20]={0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff};
	
#if defined(MODEM_ZZ_JIG)
	#define SPEAKERPORT_RCC 			RCC_APB2Periph_GPIOA
	#define SPEAKERPORT 			GPIOA
	#define SPEAKERPIN 				GPIO_Pin_8

	#define READ_SWITCHIO_RCC   RCC_APB2Periph_GPIOB
	#define READ_SWITCHIO_PORT  GPIOB
	#define READ_SWITCHIO_PIN		GPIO_Pin_12
	#define READ_SWITCH 			0

	#define POWER_LOCK_RCC			RCC_APB2Periph_GPIOA
	#define POWER_LOCK_PORT  		GPIOA
	#define POWER_LOCK_PIN			GPIO_Pin_8
	#define SET_POWER_LOCK
	#define SET_POWER_UNLOCK
#elif defined(MODEM_ZZ_DW)
	#define SPEAKERPORT_RCC 			RCC_APB2Periph_GPIOC
	#define SPEAKERPORT 			GPIOC
	#define SPEAKERPIN 				GPIO_Pin_9

	#define READ_SWITCHIO_RCC   RCC_APB2Periph_GPIOD
	#define READ_SWITCHIO_PORT  GPIOD
	#define READ_SWITCHIO_PIN		GPIO_Pin_1
	#define READ_SWITCH 			GPIO_ReadInputDataBit(GPIOD , GPIO_Pin_1)

	#define POWER_LOCK_RCC			RCC_APB2Periph_GPIOC
	#define POWER_LOCK_PORT  		GPIOC
	#define POWER_LOCK_PIN			GPIO_Pin_13
	#define SET_POWER_LOCK    	GPIO_SetBits(GPIOC, GPIO_Pin_13)
	#define SET_POWER_UNLOCK  	GPIO_ResetBits(GPIOC, GPIO_Pin_13)
#elif defined(MODEM_ZZ_SW)
	#define SPEAKERPORT_RCC 			RCC_APB2Periph_GPIOA
	#define SPEAKERPORT 			GPIOA
	#define SPEAKERPIN 				GPIO_Pin_6

	#define READ_SWITCHIO_RCC   RCC_APB2Periph_GPIOB
	#define READ_SWITCHIO_PORT  GPIOB
	#define READ_SWITCHIO_PIN		GPIO_Pin_0
	#define READ_SWITCH 			GPIO_ReadInputDataBit(GPIOB , GPIO_Pin_0)

	#define POWER_LOCK_RCC			RCC_APB2Periph_GPIOB
	#define POWER_LOCK_PORT  		GPIOB
	#define POWER_LOCK_PIN			GPIO_Pin_9
	#define SET_POWER_LOCK    	GPIO_SetBits(GPIOB, GPIO_Pin_9)
	#define SET_POWER_UNLOCK  	GPIO_ResetBits(GPIOB, GPIO_Pin_9)
#endif


#if defined(MODEM_ZZ_JIG)
	#define Program_Mark_ADDR  0x08004804
#elif defined(MODEM_ZZ_DW)
	#define Program_Mark_ADDR  0x0803D000
#else
	#define Program_Mark_ADDR  0x0800F000
#endif
#define Program_Mark_VALUE 0x55AA5A55


//读取指定地址的半字(16位数据)
//faddr:读地址(此地址必须为2的倍数!!)
//返回值:对应数据.
u16 STMFLASH_ReadHalfWord(u32 faddr)			 // 只读一个半字
{
	return *(__IO uint16_t*)faddr; 
}
u32 STMFLASH_ReadWord(u32 faddr)			 // 只读一个字
{
	return (*(__IO uint32_t*)faddr);
}

extern u8 displaybybte[2];
extern u8 spk_req;

void send_device_model(void)			   //7
{
 	int i=0;
 	int len1 = strlen(soft_mode);
 	int len2 = strlen(soft_version);
	
 	u16 check = 0;	
	
 	usartsendbuffer_app[0]=0xaa;
 	usartsendbuffer_app[1]=0x55;
	
 	for(i=0;i<len1;i++){
 		usartsendbuffer_app[i+2]=soft_mode[i];
 		check += soft_mode[i];
 	}
 	usartsendbuffer_app[len1+2]='-';
 	check += '-';
 	for(i=0;i<len2;i++){
 		usartsendbuffer_app[len1+3+i]=soft_version[i];
 		check += soft_version[i];
 	}
 	for(i=len1+len2+1;i<14;i++){//5
		usartsendbuffer_app[i+2]=0;
 	}
 	usartsendbuffer_app[16]=0xbb;
 	usartsendbuffer_app[17]=20;
 	
 	check = 0xffff - check;
 	usartsendbuffer_app[18]=check;
	usartsendbuffer_app[19]=check>>8;
	
	usartsendbuffer_app[20]=0;

	{u32 temdlycnt=60000;while(temdlycnt--);}
	BufferTxTrig_bb(usartsendbuffer_app,20);

	DisDataPool.msgcntflg=DIS_CC_CNT_BASE+DIS_CC_CNT_EACH;	
} 

	int bootload=0;
void bootstartset(void)
{
//		FLASH_Unlock();	
//		FLASH_ErasePage(Program_Mark_ADDR);
//		FLASH_ProgramWord(Program_Mark_ADDR,0x55AAAA55);
//		FLASH_Lock();
		hall_boot_waitflg=0;				
		bootload=1;	
}

u8 DIS_makesendpackpp(u8 *temtxbuf)
{
	u16 crc16;

	temtxbuf[0]=0xAA;
	temtxbuf[1]=0x55;
	temtxbuf[2]=0;
	temtxbuf[3]=0;
	temtxbuf[4]=0;
	temtxbuf[5]=0;
	temtxbuf[14]=0xff;
	temtxbuf[15]=0xff;
	temtxbuf[16]=0x70;
	temtxbuf[17]=0x4c;//切换协议，请求重置
	crc16=YModemCrc((char *)&temtxbuf[2],16,0);
	temtxbuf[18]=crc16>>8;
	temtxbuf[19]=crc16;
	return 20;
}

void USART_USER_IRQ_BBAPP(u8 *pdata,u16 dlen)
{
	if(pdata[16]==0x70)
	{
#if defined(MODEM_ZZ_JIG)
		g_boot_rx_tick=g_tick500hz;
		g_boot_rx_seen=1;
#endif
		dis_update_pro(pdata,dlen);
	}else if(pdata[16]==0x9b)
	{
		send_device_model();
	}
	
}


int main(void)
{
//	RCC_InternalConfiguration();
	NVIC_Configuration();
#if defined(MODEM_ZZ_JIG)
	/* 复位后最先固定危险输出，避免跳 Boot 时继电器、开机键和按键灯误动作。 */
	LockInit();
#endif
	
		hall_ini();
	
	if((STMFLASH_ReadWord(Program_Mark_ADDR) == Program_Mark_VALUE) || (Hall_ReadState()==0x07) || appcompletcheck()==0){
		speakerInit();
		LockInit();
		USART_Initial_bb(115200);
		RCC_AHBPeriphClockCmd(RCC_AHBPeriph_CRC, ENABLE);		
		Time3Init();
	}
	if((STMFLASH_ReadWord(Program_Mark_ADDR) == Program_Mark_VALUE) || appcompletcheck()==0)
	{
		bootload=1;
	}else
	{
		if((Hall_ReadState()==0x07))
		{
			hall_boot_waitflg=1;
		}
	}
	DisDataPool.msgcntflg=DIS_CC_CNT_BASE;
  while (1)
  {
		thisstaticcnt++;
		if(g_tick500hz_main<g_tick500hz)
		{
			g_tick500hz_main++;
			thisstaticcnt=0;
		}			
		
		if(bootload==1||hall_boot_waitflg == 1){

			
			if(g_tick500hz_main%20==0 && thisstaticcnt==0)//定时
			{
				if(DisDataPool.msgcntflg++>(DIS_CC_CNT_BASE+DIS_CC_CNT_EACH+10))
				{
					u8 sendbuff[64];
					DIS_makesendpackpp(sendbuff);
					BufferTxTrig_bb(sendbuff,20);

					
					DisDataPool.msgcntflg=DIS_CC_CNT_BASE;
				}					
			}			

			if(DisDataPool.finishflg==1)
			{
				if(updatacheck() && appcompletcheck())
				{ 
					DisDataPool.checkokflg=1;
					DisDataPool.jumpdelay=999999;
					bootload=0;	
				}
				DisDataPool.finishflg=2;
			}

			if(hall_boot_cnt>=HALL_MAX_WAITCNT)
			{			
				hall_boot_waitflg=0;
			}
						
		}else if (((*(__IO uint32_t*)ApplicationAddress) & 0x2FFE0000 ) == 0x20000000){ //跳到应用区
			pFunction Jump_To_Application;
			uint32_t JumpAddress;
			if(DisDataPool.jumpdelay>0)
			{
				DisDataPool.jumpdelay--;
			}else
			{	
				UsartClose_bb();
				Time3Close();
				//rgb_close();
				IWDG_Init(4,2777);
			
				JumpAddress = *(__IO uint32_t*) (ApplicationAddress + 4);
				Jump_To_Application = (pFunction) JumpAddress;
				
				/* Initialize user application's Stack Pointer */
				__set_MSP(*(__IO uint32_t*) ApplicationAddress);
				
				/* Jump to application */
				Jump_To_Application();
			}
		}else{
			if(bootload==0){
				speakerInit();
				LockInit();
				USART_Initial_bb(115200);//				uart_init();
				Time3Init();
				//rgb_init();
				bootload=1;
			}

		}
	}

}



void NVIC_Configuration(void)
{
#ifdef  VECT_TAB_RAM
    /* Set the Vector Table base location at 0x20000000 */
    NVIC_SetVectorTable(NVIC_VectTab_RAM, 0x0);
#else  /* VECT_TAB_FLASH  */
    /* Set the Vector Table base location at 0x08000000 */
    NVIC_SetVectorTable(NVIC_VectTab_FLASH, 0x0000);
#endif
    
    /* 1 bit for pre-emption priority, 3 bits for subpriority */
    NVIC_PriorityGroupConfig(NVIC_PriorityGroup_2);//优先级设置  全为抢占式优先级
}
void speaker(int on){
#if defined(MODEM_ZZ_JIG)
	/* 治具 Boot 不驱动蜂鸣器 PA8。 */
	(void)on;
#else
	if (on) {
		GPIO_SetBits(SPEAKERPORT, SPEAKERPIN);
	}else {
		GPIO_ResetBits(SPEAKERPORT, SPEAKERPIN);
	}
#endif
}
void speakerInit(void)
{
#if defined(MODEM_ZZ_JIG)
	/* 历史函数名保留；治具 Boot 只初始化运行灯 PA9。 */
	GPIO_InitTypeDef GPIO_InitStructure;
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA, ENABLE);
	GPIO_StructInit(&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_9;
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_Out_PP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_10MHz;
	GPIO_Init(GPIOA, &GPIO_InitStructure);
	GPIO_ResetBits(GPIOA, GPIO_Pin_9);
#else
    GPIO_InitTypeDef GPIO_InitStructure;
	RCC_APB2PeriphClockCmd( SPEAKERPORT_RCC|RCC_APB2Periph_GPIOB|RCC_APB2Periph_GPIOC|RCC_APB2Periph_AFIO, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_SWJ_JTAGDisable, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_PD01,ENABLE);
	#if SPK_MUTE==0
	  GPIO_DeInit(SPEAKERPORT);
		GPIO_StructInit(&GPIO_InitStructure);
		GPIO_InitStructure.GPIO_Pin = SPEAKERPIN;//蜂鸣器
		GPIO_InitStructure.GPIO_Speed = GPIO_Speed_10MHz;
		GPIO_InitStructure.GPIO_Mode = GPIO_Mode_Out_PP;
		GPIO_Init(SPEAKERPORT, &GPIO_InitStructure);
	#else	
	GPIO_InitStructure.GPIO_Pin = GPIO_Pin_15; 	//PW_sw
	GPIO_InitStructure.GPIO_Mode = GPIO_Mode_Out_PP;//GPIO_Mode_Out_OD;//GPIO_Mode_Out_PP; 
	GPIO_InitStructure.GPIO_Speed = GPIO_Speed_10MHz; 
	GPIO_Init(GPIOA, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin = GPIO_Pin_12; 	//PW_sw
	GPIO_InitStructure.GPIO_Mode = GPIO_Mode_Out_PP;//GPIO_Mode_Out_OD;//GPIO_Mode_Out_PP; 
	GPIO_InitStructure.GPIO_Speed = GPIO_Speed_10MHz; 
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_ResetBits(GPIOA,GPIO_Pin_15);
	GPIO_ResetBits(GPIOC,GPIO_Pin_12);	
	#endif
#endif
}
void LockInit(void)
{
#if defined(MODEM_ZZ_JIG)
	/* PC13=主供电输出保持断开；PC15/PD0 因 U21 方向反固定下拉输入。 */
	GPIO_InitTypeDef GPIO_InitStructure;
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB | RCC_APB2Periph_GPIOC |
	                       RCC_APB2Periph_GPIOD | RCC_APB2Periph_AFIO, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_PD01, ENABLE);

	GPIO_ResetBits(GPIOC, GPIO_Pin_13 | GPIO_Pin_15 | GPIO_Pin_7);
	GPIO_ResetBits(GPIOB, GPIO_Pin_13 | GPIO_Pin_15);
	GPIO_ResetBits(GPIOD, GPIO_Pin_0);
	GPIO_StructInit(&GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_Out_PP;
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_2MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_7;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Speed=GPIO_Speed_10MHz;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_13 | GPIO_Pin_15;
	GPIO_Init(GPIOB, &GPIO_InitStructure);

	GPIO_InitStructure.GPIO_Mode=GPIO_Mode_IPD;
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_15;
	GPIO_Init(GPIOC, &GPIO_InitStructure);
	GPIO_InitStructure.GPIO_Pin=GPIO_Pin_0;
	GPIO_Init(GPIOD, &GPIO_InitStructure);
	return;
#else
    GPIO_InitTypeDef GPIO_InitStructure;

		RCC_APB2PeriphClockCmd( POWER_LOCK_RCC|READ_SWITCHIO_RCC|RCC_APB2Periph_AFIO, ENABLE);

		GPIO_InitStructure.GPIO_Pin =POWER_LOCK_PIN; 	//SD_DC自锁
		GPIO_InitStructure.GPIO_Mode = GPIO_Mode_Out_PP;//GPIO_Mode_Out_OD;//GPIO_Mode_Out_PP; 
		GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz; 
		GPIO_Init(POWER_LOCK_PORT, &GPIO_InitStructure);	
	
		//GPIO_SetBits(GPIOC, GPIO_Pin_15);
		SET_POWER_LOCK;
	
		GPIO_InitStructure.GPIO_Pin =READ_SWITCHIO_PIN; 	//SWTEST按键
		GPIO_InitStructure.GPIO_Mode = GPIO_Mode_IPD; 
		GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz; 
		GPIO_Init(READ_SWITCHIO_PORT, &GPIO_InitStructure);
#endif
}
u8 Hall_ReadState(void)
{
#if defined(MODEM_ZZ_JIG)
	/* 治具只由升级标记进入 Boot，不读取或配置额外按键 IO。 */
	return 1;
#else
	return 1;
#endif
}
void hall_ini(void)
{
#if defined(MODEM_ZZ_JIG)
	/* 治具 Boot 无霍尔、按键或备份域 IO 初始化。 */
	return;
#else
	/* ZZ: no hall sensor; marker-driven only. JTAG off + backup domain safe */
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_AFIO, ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_SWJ_JTAGDisable, ENABLE);
	
	RCC_APB1PeriphClockCmd(RCC_APB1Periph_BKP,ENABLE);
	GPIO_PinRemapConfig(GPIO_Remap_PD01,ENABLE);
	
	PWR_BackupAccessCmd(ENABLE);
	RCC_LSEConfig(RCC_LSE_OFF);
	BKP_TamperPinCmd(DISABLE);
	PWR_BackupAccessCmd(DISABLE);
#endif
}

void Time3Init(void)											//
{
	NVIC_InitTypeDef NVIC_InitStructure;
	TIM_TimeBaseInitTypeDef TIM_TimeBaseStructure;
	uint16_t PrescalerValue = 0;  

	RCC_APB1PeriphClockCmd(RCC_APB1Periph_TIM3,ENABLE);				//基础设置，时基和比较输出设置，由于这里只需定时，所以不用OC比较输出	
	PrescalerValue = (uint16_t) (SystemCoreClock / 500000) - 1; 	//计算分频系数

	TIM_DeInit(TIM3);
	TIM_TimeBaseStructure.TIM_Period=1000;				  			//a period is 1000 times   //改低为200HZ,5MS
	TIM_TimeBaseStructure.TIM_Prescaler=PrescalerValue;				//division number   is 72 	  	//prescaler is 1200,that is 72000000/72/1000=1000Hz;
	TIM_TimeBaseStructure.TIM_ClockDivision=TIM_CKD_DIV1; 			//set clock division //or TIM_CKD_DIV2 or TIM_CKD_DIV4
	TIM_TimeBaseStructure.TIM_CounterMode=TIM_CounterMode_Up;	 	//count up
	TIM_TimeBaseInit(TIM3,&TIM_TimeBaseStructure);
	
	NVIC_InitStructure.NVIC_IRQChannel = TIM3_IRQn;
	NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 3;
	NVIC_InitStructure.NVIC_IRQChannelSubPriority = 3;
	NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
	NVIC_Init( &NVIC_InitStructure );
	
	TIM_ClearFlag(TIM3,TIM_FLAG_Update);	  						//clear the TIM2 overflow interrupt flag
	TIM_ITConfig(TIM3,TIM_IT_Update,ENABLE);		 				//TIM2 overflow interrupt enable
	TIM_Cmd(TIM3,ENABLE);								 			//enable TIM2
}
void Time3Close(void){
	TIM_Cmd(TIM3,DISABLE);	
	TIM_ITConfig(TIM3,TIM_IT_Update,DISABLE);//20190417这个不处理容易引起跳转后残留中断死机
	TIM_ClearITPendingBit(TIM3 , TIM_FLAG_Update);
#if defined(MODEM_ZZ_JIG)
	GPIO_ResetBits(GPIOA,GPIO_Pin_9);
#endif
}

u8 spk_req=0;

void TIM3_IRQHandler(void)	
{
	if(TIM_GetITStatus(TIM3 , TIM_IT_Update) != RESET ) {     
		TIM_ClearITPendingBit(TIM3 , TIM_FLAG_Update); 
		g_tick500hz++;
#if defined(MODEM_ZZ_JIG)
		/* 100ms 更新一次运行灯；不扫描按键、不驱动蜂鸣器。 */
		if(g_tick500hz%50==0){
			led_control();
		}
#else
		key_scan();	
		if(g_tick500hz%100==0){
			led_control();
			{
				static u8 lastwaitflg=0;
				if(hall_boot_waitflg)
				{
					if(hall_boot_cnt<HALL_MAX_WAITCNT)
					{
						if(Hall_ReadState()==0x07)
						{
							hall_boot_cnt++;
						}else
						{
							hall_boot_cnt+=200;						
						}

					}
					if(hall_boot_cnt%20==6)
					{
						spk_req=1;
					}
				}else
				{
					if(lastwaitflg==1)
					{
						speaker(0);
					}
				}
				lastwaitflg=hall_boot_waitflg;
			}			
		}
#endif
	}
}
void key_scan(void){
#if defined(MODEM_ZZ_JIG)
	/* 治具无长按关机逻辑。 */
	return;
#else
	static u32 press = 0,delaytimes=0,poweroff=0,data=0;
	if(READ_SWITCH == 1){
		press++;
	}else {
		press = 0;
		data = g_updateSize;
	}

	if(press > 2500 && data==g_updateSize){//播放bee时间
		delaytimes = 0;
		poweroff = 1;
		speaker(1);
	}else if(poweroff == 1 && delaytimes++ >100 && data==g_updateSize){//播放bee时间
		SET_POWER_UNLOCK;
		while(1);
	}
#endif
}

#define DSP_CODE_P 0x73
#define DSP_CODE_E 0x79
#define DSP_CODE_C 0x39
#define DSP_CODE_r 0x50
#define DSP_CODE_PP 0x40 // -
#define DSP_CODE_L 0x38 
#define DSP_CODE_o 0x5C
#define DSP_CODE_e 0x7B
#define DSP_CODE_U 0x3E
#define DSP_CODE_H 0x76
#if !defined(MODEM_ZZ_JIG)
static unsigned char TM16_Display_buf[10]={0x3F,0x6,0x5B,0x4F,0x66,0x6D,0x7D,0x7,0x7F,0x6F};
#endif

u8 displaybybte[2]={0,0};

void led_control(void){
#if defined(MODEM_ZZ_JIG)
	u32 phase=g_tick500hz%1000;
	u8 on;
	if(g_boot_rx_seen && (g_tick500hz-g_boot_rx_tick)<=500){
		/* 升级活动：100ms 亮 / 100ms 灭，连续快闪（5Hz）。 */
		on=(g_tick500hz%100<50)?1:0;
	}else{
		/* Boot 等待：每 2 秒双闪，亮100ms、间隔100ms，其余熄灭。 */
		on=(phase<50 || (phase>=100 && phase<150))?1:0;
	}
	if(on)GPIO_SetBits(GPIOA,GPIO_Pin_9);else GPIO_ResetBits(GPIOA,GPIO_Pin_9);
#else
	int rate = DisDataPool.dispc;//g_updateSize*100/g_fileSize;

	if(spk_req==0)
	{
		if(cputype_boot_waitflg)
		{
			if(g_tick500hz%2000<400)
			{	
				displaybybte[0]=DSP_CODE_C;
				displaybybte[1]=DSP_CODE_H;				
			}else if(g_tick500hz%2000<800)
			{
				displaybybte[0]=DSP_CODE_U;
				displaybybte[1]=DSP_CODE_P;				
			}else
			{		
				displaybybte[0]=TM16_Display_buf[(rate/10)%10];
				displaybybte[1]=TM16_Display_buf[rate%10];		
			}			
		}else
		{
			if(g_tick500hz%2000<500)
			{	
				displaybybte[0]=DSP_CODE_U;
				displaybybte[1]=DSP_CODE_P;
						
			}else
			{		
				displaybybte[0]=TM16_Display_buf[(rate/10)%10];
				displaybybte[1]=TM16_Display_buf[rate%10];		
			}			
		}

	}
#endif
}
void DISPLAYPRO(u8 *dbuf)
{
	
}

#ifdef  USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t* file, uint32_t line)
{ 
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */

  /* Infinite loop */
  while (1)
  {
  }
}
#endif

/**
  * @}
  */


/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/


