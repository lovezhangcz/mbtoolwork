#include "stm32f10x.h"
//#include "ucos_ii.h"
//#include "main.h"
#include "usartset.h"
#include "GD32_ADD.h"

#if defined(MODEM_ZZ_DW) || defined(MODEM_ZZ_JIG)

#define BOOTPRJFLG 1

#ifndef DMARXPACKAGELENGTH_U4
#define DMARXPACKAGELENGTH_U4   (512)
#endif
#ifndef DMATXPACKAGELENGTH_U4
#define DMATXPACKAGELENGTH_U4   (512)
#endif
#ifndef USED_IDLE_U4
#define USED_IDLE_U4
#endif

 #define DSP_HalfDuplex_u4 0 // full-duplex for ZZ_DW (PC10 TX / PC11 RX)

 #define BufferTxTrig_u4 BufferTxTrig_bb
 #define USART_USER_IRQ_U4 USART_USER_IRQ_BBAPP
 #define USART_Initial_u4 USART_Initial_bb
 #define UsartClose_u4 UsartClose_bb

u8 UsartDMARxTable_u4[DMARXPACKAGELENGTH_U4] = {0};
u8 UsartDMATxTable_u4[DMATXPACKAGELENGTH_U4] = {0};

 volatile u8 ComSendingFlg_u4=0;

u16 HeadCode_send_u4=0;
u16 HeadCode_rev_u4=0;

void MsgTxCallBack_u4(void);

void USART_Initial_u4(u32 baudrate)
{
    USART_InitTypeDef USART_InitStructure;
    GPIO_InitTypeDef GPIO_InitStructure;
    NVIC_InitTypeDef NVIC_InitStructure;
    DMA_InitTypeDef DMA_InitStructure;

    u16 GPIO_Pin_Tx;
    u16 GPIO_Pin_Rx;
    GPIO_TypeDef *GPIOx_Rx, *GPIOx_Tx;
    USART_TypeDef *UsartBase;
    volatile u8 USARTx_IRQChannel;

    RCC->APB2ENR |=  RCC_APB2Periph_GPIOC | RCC_APB2Periph_AFIO;
    RCC->APB1ENR |= RCC_APB1Periph_UART4;
    GPIO_Pin_Tx = GPIO_Pin_10;
    GPIO_Pin_Rx = GPIO_Pin_11;
    GPIOx_Tx = GPIOC;
    GPIOx_Rx = GPIOC;
    UsartBase = UART4;
    USARTx_IRQChannel = UART4_IRQn;

#if DSP_HalfDuplex_u4==0
    GPIO_InitStructure.GPIO_Pin =  GPIO_Pin_Tx ;
    GPIO_InitStructure.GPIO_Mode = GPIO_Mode_AF_PP;
    GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz;
    GPIO_Init(GPIOx_Tx, &GPIO_InitStructure);
    GPIO_InitStructure.GPIO_Pin =  GPIO_Pin_Rx ;
    GPIO_InitStructure.GPIO_Mode = GPIO_Mode_IPU;
    GPIO_Init(GPIOx_Rx, &GPIO_InitStructure);
#else
    GPIO_InitStructure.GPIO_Pin =  GPIO_Pin_Tx ;
    GPIO_InitStructure.GPIO_Mode = GPIO_Mode_AF_PP;
    GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz;
    GPIO_Init(GPIOx_Tx, &GPIO_InitStructure);
#endif

    USART_InitStructure.USART_BaudRate = baudrate;
    USART_InitStructure.USART_WordLength = USART_WordLength_8b;
    USART_InitStructure.USART_StopBits = USART_StopBits_1;
    USART_InitStructure.USART_Parity = USART_Parity_No;
    USART_InitStructure.USART_HardwareFlowControl = USART_HardwareFlowControl_None;
    USART_InitStructure.USART_Mode = USART_Mode_Rx | USART_Mode_Tx;

#ifdef USED_IDLE_U4
     NVIC_InitStructure.NVIC_IRQChannel = USARTx_IRQChannel;
     NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 5;
     NVIC_InitStructure.NVIC_IRQChannelSubPriority = 0;
     NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
     NVIC_Init(&NVIC_InitStructure);
	 USART_ITConfig(UsartBase, USART_IT_ORE, ENABLE);
	 USART_ITConfig(UsartBase, USART_IT_IDLE, ENABLE);
#endif
	USART_DMACmd(UsartBase, USART_DMAReq_Tx, ENABLE);
	USART_DMACmd(UsartBase, USART_DMAReq_Rx, ENABLE);

	/*DMA Config*/
	RCC_AHBPeriphClockCmd(RCC_AHBPeriph_DMA2, ENABLE);

	/* UART4 TX DMA config - DMA2 Channel5 */
	DMA_DeInit(DMA2_Channel5);
	DMA_InitStructure.DMA_PeripheralBaseAddr = (u32)&(UsartBase->DR);
	DMA_InitStructure.DMA_MemoryBaseAddr = (u32)UsartDMATxTable_u4;
	DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralDST;
	DMA_InitStructure.DMA_BufferSize = DMATXPACKAGELENGTH_U4;
	DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
	DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc_Enable;
	DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Byte;
	DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize_Byte;
	DMA_InitStructure.DMA_Mode = DMA_Mode_Normal;
	DMA_InitStructure.DMA_Priority = DMA_Priority_High;
	DMA_InitStructure.DMA_M2M = DMA_M2M_Disable;
	DMA_Init(DMA2_Channel5, &DMA_InitStructure);

	DMA_ITConfig(DMA2_Channel5, DMA_IT_TC, ENABLE);
	DMA_Cmd(DMA2_Channel5, DISABLE);

	/* UART4 RX DMA config - DMA2 Channel3 */
	DMA_DeInit(DMA2_Channel3);
	DMA_InitStructure.DMA_PeripheralBaseAddr = (u32)&(UsartBase->DR);
	DMA_InitStructure.DMA_MemoryBaseAddr = (u32)UsartDMARxTable_u4;
	DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralSRC;
	DMA_InitStructure.DMA_BufferSize = (DMARXPACKAGELENGTH_U4);
	DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
	DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc_Enable;
	DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Byte;
	DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize_Byte;
	DMA_InitStructure.DMA_Mode = DMA_Mode_Circular;
	DMA_InitStructure.DMA_Priority = DMA_Priority_High;
	DMA_InitStructure.DMA_M2M = DMA_M2M_Disable;
	DMA_Init(DMA2_Channel3, &DMA_InitStructure);

#ifndef USED_IDLE_U4
    DMA_ITConfig(DMA2_Channel3,DMA_IT_TC, ENABLE);
#endif
	DMA_Cmd(DMA2_Channel3, ENABLE);

	/* NVIC Config - TX complete is DMA2 channel4/5 shared */
	NVIC_InitStructure.NVIC_IRQChannel = DMA2_Channel4_5_IRQn;
	NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 5;
	NVIC_InitStructure.NVIC_IRQChannelSubPriority = 0;
	NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
	NVIC_Init(&NVIC_InitStructure);

#ifndef USED_IDLE_U4
	NVIC_InitStructure.NVIC_IRQChannel = DMA2_Channel3_IRQn;
	NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 5;
	NVIC_InitStructure.NVIC_IRQChannelSubPriority = 0;
	NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
	NVIC_Init(&NVIC_InitStructure);
#endif

#if defined(MODEM_ZZ_JIG)
	USART_Init_GD(UsartBase, &USART_InitStructure);
#else
    USART_Init(UsartBase, &USART_InitStructure);
#endif

#if DSP_HalfDuplex_u4>0
		USART_HalfDuplexCmd(UsartBase,ENABLE);
#endif

    USART_Cmd(UsartBase, ENABLE);
}

//UART4 TX IRQ (DMA2 channel4/5 shared)
void DMA2_Channel4_5_IRQHandler(void)
{
#ifndef BOOTPRJFLG
	OS_CPU_SR cpu_sr;
	OS_ENTER_CRITICAL();
	OSIntNesting++;
	OS_EXIT_CRITICAL();
#endif
	if(DMA_GetITStatus(DMA2_FLAG_TC5) != RESET)
	{
		DMA_ClearITPendingBit(DMA2_FLAG_TC5);
		DMA_Cmd(DMA2_Channel5, DISABLE);
		MsgTxCallBack_u4();
	}
#ifndef BOOTPRJFLG
	OSIntExit();
#endif
}

extern u8 USART_USER_IRQ_U4(u8 *pdata,u16 data_len);
void UART4_IRQHandler(void)
{
#ifndef BOOTPRJFLG
	OS_CPU_SR cpu_sr;
#endif
	u8 data;
#ifndef BOOTPRJFLG
	OS_ENTER_CRITICAL();
	OSIntNesting++;
	OS_EXIT_CRITICAL();
#endif

	if(USART_GetITStatus(UART4, USART_IT_IDLE) != RESET)
	{
			u32 data_len = DMARXPACKAGELENGTH_U4 - DMA_GetCurrDataCounter(DMA2_Channel3);

			DMA_Cmd(DMA2_Channel3,DISABLE);
	    DMA2_Channel3->CNDTR = DMARXPACKAGELENGTH_U4;
			DMA_Cmd(DMA2_Channel3,ENABLE);

			USART_ClearITPendingBit(UART4,USART_IT_IDLE);

	#if DSP_HalfDuplex_u4==0
				USART_USER_IRQ_U4(UsartDMARxTable_u4,data_len);
	#elif DSP_HalfDuplex_u4==1
				if(ComSendingFlg_u4)
				{
					ComSendingFlg_u4--;
				}
				for(i=0;i<12;i++)
				{
					if(UsartDMARxTable_u4[i]^UsartDMATxTable_u4[i])
					{
						USART_USER_IRQ_U4(UsartDMARxTable_u4,data_len);
						break;
					}
				}
	#endif

        data = UART4->SR;
        data = UART4->DR;
				data = data;
	}

	if(USART_GetITStatus(UART4, USART_IT_TXE) != RESET)
	{
		USART_ClearITPendingBit(UART4, USART_IT_TXE);
		USART_ITConfig(UART4, USART_IT_TXE, DISABLE);
	}

	if(USART_GetITStatus(UART4, USART_IT_RXNE) != RESET)
	{
		USART_ClearITPendingBit(UART4,USART_IT_RXNE);
	}

	if(USART_GetITStatus(UART4, USART_IT_NE) != RESET)
	{
		USART_ClearITPendingBit(UART4,USART_IT_NE);
	}
	if(USART_GetITStatus(UART4, USART_IT_FE) != RESET)
	{
		USART_ClearITPendingBit(UART4,USART_IT_FE);
	}

#ifndef BOOTPRJFLG
	OSIntExit();
#endif
}

u8 BufferTxTrig_u4(u8 *data,u16 datalen)
{
	static u16 sendcnt;
	u16 i=0;
	if(!ComSendingFlg_u4)
	{
		sendcnt++;
#if DSP_HalfDuplex_u4==0
			ComSendingFlg_u4=1;

		if(datalen>(DMATXPACKAGELENGTH_U4))datalen=(DMATXPACKAGELENGTH_U4);
		for(;datalen>0;datalen--)
		{
			UsartDMATxTable_u4[i]=*(data+i);
			i++;
		}
#elif DSP_HalfDuplex_u4==1
		ComSendingFlg_u4=1;
		if(datalen>(DMATXPACKAGELENGTH_U4))datalen=(DMATXPACKAGELENGTH_U4);
		for(;datalen>0;datalen--)
		{
			UsartDMATxTable_u4[i]=*(data+i);
			i++;
		}
#endif
				DMA_ClearITPendingBit(DMA2_FLAG_TC5);
				DMA_Cmd(DMA2_Channel5, DISABLE);
				DMA_SetCurrDataCounter(DMA2_Channel5, i);
        DMA_Cmd(DMA2_Channel5, ENABLE);
		return 1;
	}else
	{
		return 0;
	}
}

void MsgTxCallBack_u4(void)
{
	#if DSP_HalfDuplex_u4==0
		{
			ComSendingFlg_u4=0;
		}
	#elif DSP_HalfDuplex_u4==1
			if(ComSendingFlg_u4)ComSendingFlg_u4--;
	#endif
}
void UsartClose_u4(void)
{
	USART_Cmd(UART4, DISABLE);
	DMA_Cmd(DMA2_Channel3, DISABLE);
	DMA_Cmd(DMA2_Channel5, DISABLE);
  USART_DMACmd(UART4, USART_DMAReq_Rx, DISABLE);
  USART_DMACmd(UART4, USART_DMAReq_Tx, DISABLE);
	USART_ClearITPendingBit(UART4, USART_IT_IDLE);
	USART_ClearFlag(UART4,USART_FLAG_IDLE);
	USART_ITConfig(UART4, USART_IT_IDLE, DISABLE);
}

#endif // defined(MODEM_ZZ_DW)

