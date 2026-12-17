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
#include "stm32f10x.h"
#include "uart1.h"
#include "string.h"

#define USART USART1
#define DMA_Channel_RX DMA1_Channel5
#define DMA_Channel_TX DMA1_Channel4
//#define USART USART3
//#define DMA_Channel_RX DMA1_Channel3
//#define DMA_Channel_TX DMA1_Channel2

struct tagUart uartDMA;
char buffer_dma[UART1_BUFFER_SIZE_DMA];

uint32_t Flag_Uart_Send = 0;
void Uart_Rx_DMA_Configuration(void);
void Uart_Tx_DMA_Configuration(uint8_t *buf , uint32_t len);

u8 ComSendingFlg_u1=0;

extern u8 displaybybte[2];
extern u8 spk_req;
u8 crcinpack(u8*ibuf,u8 tlen,u8 *obuf)
{	u8 temi;
	u16 crctem=0;
	
	*(obuf+0)=0x55;
	*(obuf+1)=0xaa;
	
	if(spk_req==0)
	{
		*(obuf+2)=0xdd;
		*(obuf+3)=displaybybte[0];	
		*(obuf+4)=displaybybte[1];	
	}else
	{
		*(obuf+2)=0x0b;
		*(obuf+3)=3;	
		*(obuf+4)=1;
		spk_req=0;
	}
	
	*(obuf+5)=0;	
	*(obuf+6)=0;

	*(obuf+3+4)=0;	
	*(obuf+4+4)=0;	
	*(obuf+5+4)=0;	
	*(obuf+6+4)=0;	
	
	CRC_ResetDR();
	CRC_CalcCRC((((*(obuf+2))<<24)|0x00ffffff));
	CRC_CalcCRC((((*(obuf+3))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+4))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+5))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+6))<<24)|0x00ffffff));
	
	CRC_CalcCRC((((*(obuf+3+4))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+4+4))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+5+4))<<24)|0x00ffffff));	
	CRC_CalcCRC((((*(obuf+6+4))<<24)|0x00ffffff));	
	
	if(tlen>24)tlen=24;	
	*(obuf+7+4)=tlen;
	CRC_CalcCRC(((tlen<<24)|0x00ffffff));	
	
	for(temi=0;temi<tlen;temi++)
	{
		CRC_CalcCRC((((*(ibuf+temi))<<24)|0x00ffffff));
		*(obuf+temi+8+4)=*(ibuf+temi);
	}
	crctem=CRC_GetCRC()>>16;
	*(obuf+tlen+8+4)=crctem;
	*(obuf+tlen+9+4)=crctem>>8;	
	return 1;
}
u8 crcexpack(u8 *ibuf,u8 *olen,u8 *obuf)
{
	u8 temi,tlen;
	u16 crctem=0,crcin=0;	

	if(*(ibuf+0)!=0x55) return 0;
	if(*(ibuf+1)!=0xaa) return 0;
	if(*(ibuf+2)!=0xdd) return 0;
//	{
//		__nop();
//		if(*(ibuf+8)==0x01)
//		{
//					__nop();
//		}else
//		{
//			
//		}
//	}
	CRC_ResetDR();

	CRC_CalcCRC(((*(ibuf+2))<<24)|0x00ffffff);//type
	CRC_CalcCRC(((*(ibuf+3))<<24)|0x00ffffff);	
	CRC_CalcCRC(((*(ibuf+4))<<24)|0x00ffffff);
	CRC_CalcCRC(((*(ibuf+5))<<24)|0x00ffffff);	
	CRC_CalcCRC(((*(ibuf+6))<<24)|0x00ffffff);	
	
	CRC_CalcCRC(((*(ibuf+3+4))<<24)|0x00ffffff);	
	CRC_CalcCRC(((*(ibuf+4+4))<<24)|0x00ffffff);
	CRC_CalcCRC(((*(ibuf+5+4))<<24)|0x00ffffff);	
	CRC_CalcCRC(((*(ibuf+6+4))<<24)|0x00ffffff);	
	
	tlen=*(ibuf+7+4);
	CRC_CalcCRC((tlen<<24)|0x00ffffff);	
	if(tlen>24) return 0;	
	*olen=tlen;		
	for(temi=0;temi<tlen;temi++)
	{
		CRC_CalcCRC(((*(ibuf+temi+8+4))<<24)|0x00ffffff);	
		*(obuf+temi)=*(ibuf+temi+8+4);
	}
	crctem=CRC_GetCRC()>>16;
	crcin=crctem^(*(ibuf+tlen+8+4)|((*(ibuf+tlen+9+4))<<8));
	if(crcin)return 0;
	return 1;
}

void uart_init(void)
{
	GPIO_InitTypeDef GPIO_InitStructure;
	USART_InitTypeDef USART_InitStructure;
	NVIC_InitTypeDef NVIC_InitStructure;

	uartDMA.head_receive = 0;
  uartDMA.tail_receive = 0;
  uartDMA.error_receive = 0;

	if(USART==USART1){
			//RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA | RCC_APB2Periph_USART1, ENABLE);  
			RCC_APB2PeriphClockCmd(RCC_APB2Periph_USART1| RCC_APB2Periph_GPIOB | RCC_APB2Periph_AFIO, ENABLE); 	//¿ªÆôUSART1Ê±ÖÓ
			RCC_AHBPeriphClockCmd(RCC_AHBPeriph_CRC, ENABLE);
			GPIO_PinRemapConfig(GPIO_Remap_USART1, ENABLE);
		}
//	else if(USART==USART3){
//			RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOB|RCC_APB2Periph_AFIO, ENABLE);
//			RCC_APB1PeriphClockCmd(RCC_APB1Periph_USART3,ENABLE);
//	}
		
  USART_DeInit(USART);

    USART_StructInit( &USART_InitStructure );
    USART_InitStructure.USART_BaudRate = 115200;
    USART_InitStructure.USART_StopBits = USART_StopBits_1;
    USART_InitStructure.USART_WordLength = USART_WordLength_8b;
    USART_InitStructure.USART_Parity = USART_Parity_No;
	  USART_InitStructure.USART_HardwareFlowControl = USART_HardwareFlowControl_None;

    USART_InitStructure.USART_Mode = USART_Mode_Rx | USART_Mode_Tx;
    USART_Init(USART, &USART_InitStructure);

		if(USART==USART1){
			
			GPIO_InitStructure.GPIO_Pin =  GPIO_Pin_6;			  	//ÅäÖÃPA9×÷ÎªUSART1¡¡Tx
			GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz;
			GPIO_InitStructure.GPIO_Mode = GPIO_Mode_AF_OD;//GPIO_Mode_AF_PP;//GD需配成OD
			GPIO_Init(GPIOB , &GPIO_InitStructure);
			

			//USART_ITConfig(USART, USART_IT_TXE, ENABLE);
			//USART_ITConfig(USART, USART_IT_RXNE, ENABLE);

			NVIC_InitStructure.NVIC_IRQChannel = USART1_IRQn;
			NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 1;
			NVIC_InitStructure.NVIC_IRQChannelSubPriority = 0;
			NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
			NVIC_Init( &NVIC_InitStructure );
			
			NVIC_InitStructure.NVIC_IRQChannel = DMA1_Channel4_IRQn; //tx
			NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 3;  
			NVIC_InitStructure.NVIC_IRQChannelSubPriority = 3;  
			NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;  
			NVIC_Init(&NVIC_InitStructure);
		}

    
//	USART_ClearFlag(USART,USART_FLAG_TC);
//	USART_ITConfig(USART,USART_IT_TC,ENABLE);
//	USART_ITConfig(USART,USART_IT_RXNE,ENABLE);
	USART_ClearFlag(USART,USART_FLAG_IDLE);
	USART_ClearITPendingBit(USART, USART_IT_IDLE); 
	USART_ITConfig(USART, USART_IT_IDLE, ENABLE);
	
  /* Enable USART */
	Uart_Rx_DMA_Configuration();
  USART_DMACmd(USART, USART_DMAReq_Rx, ENABLE);  
	USART_DMACmd(USART, USART_DMAReq_Tx, ENABLE);          //使能USART接收DMA请求  
		
	USART_HalfDuplexCmd(USART,ENABLE);	
		
  USART_Cmd(USART, ENABLE);
}
void UsartClose(void){
	USART_Cmd(USART, DISABLE);
	DMA_Cmd(DMA_Channel_RX, DISABLE);        
	DMA_Cmd(DMA_Channel_TX, DISABLE);        
  USART_DMACmd(USART, USART_DMAReq_Rx, DISABLE);              
  USART_DMACmd(USART, USART_DMAReq_Tx, DISABLE);              
	USART_ClearITPendingBit(USART, USART_IT_IDLE);      
	USART_ClearFlag(USART,USART_FLAG_IDLE);
	USART_ITConfig(USART, USART_IT_IDLE, DISABLE);
}
void Uart_Rx_DMA_Configuration(void)
{        
  DMA_InitTypeDef DMA_InitStructure;
  RCC_AHBPeriphClockCmd(RCC_AHBPeriph_DMA1, ENABLE);            //开启DMA时钟 


	
  DMA_DeInit(DMA_Channel_RX);
  DMA_InitStructure.DMA_PeripheralBaseAddr = (uint32_t)(&USART->DR);     //设置DMA源;
  DMA_InitStructure.DMA_MemoryBaseAddr = (uint32_t)(buffer_dma);
  DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralSRC;
  DMA_InitStructure.DMA_BufferSize =sizeof(buffer_dma);//其值最好超过串口缓冲区的值
  DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
  DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc_Enable;
  DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Byte;
  DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize_Byte;
  DMA_InitStructure.DMA_Mode = DMA_Mode_Normal;
  DMA_InitStructure.DMA_Priority = DMA_Priority_VeryHigh;
  DMA_InitStructure.DMA_M2M = DMA_M2M_Disable;
  DMA_Init(DMA_Channel_RX, &DMA_InitStructure);
  DMA_ITConfig(DMA_Channel_RX, DMA_IT_TC | DMA_IT_HT | DMA_IT_TE, DISABLE);
  DMA_Cmd(DMA_Channel_RX, ENABLE);        
}
void Uart_Tx_DMA_Configuration(uint8_t *buf , uint32_t len)
{
  DMA_InitTypeDef DMA_InitStructure;
  
  if(Flag_Uart_Send)
    return;
  Flag_Uart_Send=!Flag_Uart_Send;
  
	//ComSendingFlg_u1=2;
	ComSendingFlg_u1=1;
	
  RCC_AHBPeriphClockCmd(RCC_AHBPeriph_DMA1, ENABLE);            //开启DMA时钟 

  DMA_DeInit(DMA_Channel_TX);
  DMA_InitStructure.DMA_PeripheralBaseAddr = (u32)(&USART->DR);     //设置DMA源;
  DMA_InitStructure.DMA_MemoryBaseAddr = (u32)buf;
  DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralDST;
  DMA_InitStructure.DMA_BufferSize = len;
  DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
  DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc_Enable;
  DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Byte;
  DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize_Byte;
  DMA_InitStructure.DMA_Mode = DMA_Mode_Normal;
  DMA_InitStructure.DMA_Priority = DMA_Priority_High;
  DMA_InitStructure.DMA_M2M = DMA_M2M_Disable;
  DMA_Init(DMA_Channel_TX, &DMA_InitStructure);
  
  DMA_ITConfig(DMA_Channel_TX, DMA_IT_TC, ENABLE);       //使能DMA通道4传输完成中断 
  DMA_Cmd(DMA_Channel_TX, ENABLE);
}

void SerialPutChar(uint8_t c)
{ 
  USART_SendData(USART, c);
  
  while (USART_GetFlagStatus(USART, USART_FLAG_TXE) == RESET){}
}
u8 gobal_TX_DMA[48]={0};
void Serial_PutString(uint8_t *s)
{
	int len=0;
	uint8_t str[20] = {0};
//	static uint8_t stro[31] = {0};	
//	uint8_t *str=s;
  while (*s != '\0')
  {
		str[len++] = *s;
//    len++;
    s++;
  }
	
	//USART->CR1&=~(USART_Mode_Rx);
//	crcinpack(str,len+1,stro);
//	Uart_Tx_DMA_Configuration(stro,len+11+4);
	crcinpack(str,len+1,gobal_TX_DMA);
	Uart_Tx_DMA_Configuration(gobal_TX_DMA,len+11+4);	

}

int32_t uart_ValidBufferSize(struct tagUart uart){
	if(uart.tail_receive <= uart.head_receive)
		return uart.head_receive - uart.tail_receive;
	return uart.head_receive + (sizeof(uart.buffer_receive)- uart.tail_receive);
}
int32_t uart_receiveValidBufferSize(struct tagUart uart)
{
	return uart_ValidBufferSize(uart);
}
int32_t uart1_readBuffer(struct tagUart *uart,void * outputBuffer,int32_t outputBufferLength)
{
	uint32_t i=0;
	uint32_t returnLength = uart_ValidBufferSize(*uart);
	if(outputBufferLength<=0){
		return outputBufferLength;
	}	
	if(outputBufferLength < returnLength){
		returnLength = outputBufferLength;
	}

	for(i=0;i<returnLength;i++){
		((uint8_t *)outputBuffer)[i] = uart->buffer_receive[uart->tail_receive];
		uart->tail_receive ++;
		if(uart->tail_receive == sizeof(uart->buffer_receive)){
				uart->tail_receive = 0;
		}
	}

	return returnLength;
}
int32_t uart1_readReceiveBuffer(void * outputBuffer,int32_t outputBufferLength)
{
	return uart1_readBuffer(&uartDMA,outputBuffer,outputBufferLength);
}

void uart_rePushToBuffer(struct tagUart *uart,uint32_t len){
	if(uart->tail_receive < len){
		uart->tail_receive = sizeof(uart->buffer_receive) - 1 - (len-uart->tail_receive);
	}else {
		uart->tail_receive -= len;
	}
}
	
uint8_t uart_receivePushToBuffer(struct tagUart *uart,char* DMAData,uint32_t len)
{
	uint32_t i,buflen=sizeof(uart->buffer_receive);
	if(len<=0){
		return UART_FAILED;
	}	
		if((buflen-uart_receiveValidBufferSize(*uart)) >= len){

			for(i=0;i<len;i++){
				uart->buffer_receive[uart->head_receive++] = DMAData[i];
				if(uart->head_receive == sizeof(uart->buffer_receive)){
					uart->head_receive = 0;
				}
			}

			return UART_SUCCEED;
		}else{
			uart->error_receive++;
			return UART_FAILED;
		}
}

void USART1_IRQHandler(void)
{
	u8 temi;
  u32 len;
  u8 temdmabuf[36];
	u8 temlen=0;
  if(USART_GetITStatus(USART, USART_IT_IDLE) != RESET)
  {
    DMA_Cmd(DMA_Channel_RX, DISABLE);
    len = USART->SR;
    len = USART->DR;
    USART_ClearITPendingBit(USART, USART_IT_IDLE);      

    len = sizeof(buffer_dma) - DMA_GetCurrDataCounter(DMA_Channel_RX);   //获得接收字符串长度
		//if(buffer_dma[
		if(ComSendingFlg_u1)
		{
			ComSendingFlg_u1--;
    }
		//else
//		{
//		crcexpack(buffer_dma,&temlen,temdmabuf);
//    uart_receivePushToBuffer(&uartDMA,temdmabuf,temlen);			
//		}
		for(temi=0;temi<10;temi++)
		{
			if(buffer_dma[temi]^gobal_TX_DMA[temi])
			{
				crcexpack(buffer_dma,&temlen,temdmabuf);
				uart_receivePushToBuffer(&uartDMA,temdmabuf,temlen);
				break;
			}				
		}
		
    DMA_Channel_RX->CNDTR=sizeof(buffer_dma);
    DMA_Cmd(DMA_Channel_RX, ENABLE);   
  }
}


void DMA1_Channel4_IRQHandler(void)
{
  DMA_ClearFlag(DMA1_FLAG_TC4); //tx  
  DMA_Cmd(DMA_Channel_TX,DISABLE);   
  Flag_Uart_Send = 0; 
	
	if(ComSendingFlg_u1)ComSendingFlg_u1--;
//	DMA_Channel_RX->CNDTR = UART1_BUFFER_SIZE_DMA;
//	USART->CR1|=(USART_Mode_Rx);	
	
}
