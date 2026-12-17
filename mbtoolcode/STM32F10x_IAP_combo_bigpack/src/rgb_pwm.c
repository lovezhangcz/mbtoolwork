#include "stm32f10x.h"

#define RGB_LED_NUM 1

#define RGB_R 0
#define RGB_G 70//61
#define RGB_B 20//29
#define RGB_H 90
#define RGB_BV(v,b) ((((v)>>(b))&0x0001)*RGB_G+((~((v)>>(b)))&0x0001)*RGB_B)
#define RGB_V(vv)    RGB_BV((vv),7),RGB_BV((vv),6),RGB_BV((vv),5),RGB_BV((vv),4),RGB_BV((vv),3),RGB_BV((vv),2),RGB_BV((vv),1),RGB_BV((vv),0)
#define RGB_LED(gg,rr,bb) RGB_V((gg)),RGB_V((rr)),RGB_V((bb))

#define RGB_LED_GREEN RGB_LED(200,10,10)
#define RGB_LED_RED RGB_LED(10,200,10)
#define RGB_LED_BLUE RGB_LED(10,10,200)

u8 dmalockflg=0;
u32 rgb_data[1+40*6+24*RGB_LED_NUM] = {RGB_R};


void rgb_init(void){

	DMA_InitTypeDef DMA_InitStructure;
	GPIO_InitTypeDef GPIO_InitStructure;
	TIM_TimeBaseInitTypeDef  TIM_TimeBaseStructure;
	TIM_OCInitTypeDef  TIM_OCInitStructure;
	NVIC_InitTypeDef NVIC_InitStructure;
	return;		
	RCC_APB2PeriphClockCmd(RCC_APB2Periph_GPIOA|RCC_APB2Periph_AFIO, ENABLE);
	
	GPIO_InitStructure.GPIO_Pin =  GPIO_Pin_0;//|GPIO_Pin_1;	 
	GPIO_InitStructure.GPIO_Speed = GPIO_Speed_50MHz; 
	GPIO_InitStructure.GPIO_Mode = GPIO_Mode_AF_OD;
	GPIO_Init(GPIOA, &GPIO_InitStructure);

	RCC_AHBPeriphClockCmd(RCC_AHBPeriph_DMA1, ENABLE);            //开启DMA时钟 
	DMA_DeInit(DMA1_Channel2);
  DMA_InitStructure.DMA_PeripheralBaseAddr =(uint32_t)(&TIM2->DMAR);      //设置DMA源;
  DMA_InitStructure.DMA_MemoryBaseAddr = (uint32_t)(rgb_data);
  DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralDST;
  DMA_InitStructure.DMA_BufferSize =sizeof(rgb_data)/2;
  DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
  DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc_Enable;
  DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_HalfWord;
  DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize_HalfWord;
  DMA_InitStructure.DMA_Mode = DMA_Mode_Circular;
  DMA_InitStructure.DMA_Priority = DMA_Priority_Low;
  DMA_InitStructure.DMA_M2M = DMA_M2M_Disable;
  DMA_Init(DMA1_Channel2, &DMA_InitStructure);
	
	NVIC_InitStructure.NVIC_IRQChannel = DMA1_Channel2_IRQn;
	NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 3;
	NVIC_InitStructure.NVIC_IRQChannelSubPriority = 3;
	NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
	NVIC_Init( &NVIC_InitStructure );

  DMA_ITConfig(DMA1_Channel2, DMA_IT_TC, ENABLE);
  DMA_Cmd(DMA1_Channel2, ENABLE);        

	RCC_APB1PeriphClockCmd(RCC_APB1Periph_TIM2, ENABLE);

	TIM_TimeBaseStructure.TIM_Period = 90;		
	TIM_TimeBaseStructure.TIM_Prescaler =0;		// 分频数
	TIM_TimeBaseStructure.TIM_ClockDivision = 0;
	TIM_TimeBaseStructure.TIM_CounterMode = TIM_CounterMode_Up;
	TIM_TimeBaseInit(TIM2, &TIM_TimeBaseStructure);

	TIM_OCInitStructure.TIM_OCMode = TIM_OCMode_PWM1;
	TIM_OCInitStructure.TIM_OutputState = TIM_OutputState_Enable;
	TIM_OCInitStructure.TIM_OCPolarity = TIM_OCPolarity_High;
	TIM_OCInitStructure.TIM_Pulse = 0;
	
  TIM_OC1Init(TIM2, &TIM_OCInitStructure);	
  TIM_OC2Init(TIM2, &TIM_OCInitStructure);
	
	//TIM_OC3PreloadConfig(TIM8, TIM_OCPreload_Enable);
	//TIM_OC4PreloadConfig(TIM8, TIM_OCPreload_Enable);

 	TIM_ARRPreloadConfig(TIM2, ENABLE);
	//TIM_UpdateDisableConfig(TIM2, DISABLE);

	TIM_DMAConfig(TIM2,TIM_DMABase_CCR1,TIM_DMABurstLength_2Bytes);
	TIM_DMACmd(TIM2,TIM_DMA_Update,ENABLE);
	//TIM_CtrlPWMOutputs(TIM8,ENABLE);
	TIM_Cmd(TIM2, ENABLE);
//	ledbyte_to_DMA();
}
void rgb_close(void){
	TIM_Cmd(TIM2, DISABLE);
	TIM_DMACmd(TIM2,TIM_DMA_Update,DISABLE);
 	TIM_CtrlPWMOutputs(TIM2,DISABLE);
  DMA_Cmd(DMA1_Channel2, DISABLE);        
	DMA_ClearITPendingBit(DMA1_IT_TC2);
}
void DMA1_Channel2_IRQHandler(void)
{
	if(DMA_GetITStatus(DMA1_IT_TC2) != RESET){
		//TIM_UpdateDisableConfig(TIM4, ENABLE);
		TIM2->CCR2 = 0;
		dmalockflg = 0;
		DMA_ClearITPendingBit(DMA1_IT_TC2);
	}
}

void sendToLed(u8 rgb_left[],u8 rgb_right[]){//9*3
	u8 i=0,j=0,k=0;
	if(dmalockflg==0){
		for(i=0;i<RGB_LED_NUM;i++)
		{
				for(j=0;j<3;j++)
			{
					for(k=0;k<8;k++)
				{
					 rgb_data[40*6+i*24+j*8+k]=(RGB_BV(rgb_left[i*3+j],(7-k)))|((RGB_BV(rgb_right[i*3+j],(7-k)))<<16);
				}
			}	
		}
		//TIM_UpdateDisableConfig(TIM4, DISABLE);
		dmalockflg = 1;
	}
}
