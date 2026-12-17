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
//#include "common.h"
#include "ymodem.h"
#include "flash.h"
#include "string.h"
#include "uart1.h"

uint32_t g_fileSize=0;
uint32_t g_updateSize=0;
static uint32_t m_ProgramAddr = ApplicationAddress;
unsigned char m_Str[4] = {0};

/** @addtogroup STM32F0xx_IAP
  * @{
  */
  
/* Private typedef -----------------------------------------------------------*/
/* Private define ------------------------------------------------------------*/
/* Private macro -------------------------------------------------------------*/
/* Private variables ---------------------------------------------------------*/
uint8_t FileName[256];

void aesDecInit(void);
void aesDecrypt( unsigned char * buffer, unsigned char * chainBlock );
unsigned char chainCipherBlock[16];

u16 gobal_crc16cal=0,gobal_crc16get=0;


#define IS_AF(c)  ((c >= 'A') && (c <= 'F'))
#define IS_af(c)  ((c >= 'a') && (c <= 'f'))
#define IS_09(c)  ((c >= '0') && (c <= '9'))
#define ISVALIDHEX(c)  IS_AF(c) || IS_af(c) || IS_09(c)
#define ISVALIDDEC(c)  IS_09(c)
#define CONVERTDEC(c)  (c - '0')

#define CONVERTHEX_alpha(c)  (IS_AF(c) ? (c - 'A'+10) : (c - 'a'+10))
#define CONVERTHEX(c)   (IS_09(c) ? (c - '0') : CONVERTHEX_alpha(c))

u32 Str2Int(char *inputstr, u32 *intnum)
{
    u32 i = 0, res = 0;
    u32 val = 0;

    if (inputstr[0] == '0' && (inputstr[1] == 'x' || inputstr[1] == 'X'))
    {
        if (inputstr[2] == '\0')
        {
            return 0;
        }
        for (i = 2; i < 11; i++)
        {
            if (inputstr[i] == '\0')
            {
                *intnum = val;
                //返回1
                res = 1;
                break;
            }
            if (ISVALIDHEX(inputstr[i]))
            {
                val = (val << 4) + CONVERTHEX(inputstr[i]);
            }
            else
            {
                //无效输入返回0
                res = 0;
                break;
            }
        }

        if (i >= 11)
        {
            res = 0;
        }
    }
    else//最多10为2输入
    {
        for (i = 0; i < 11; i++)
        {
            if (inputstr[i] == '\0')
            {
                *intnum = val;
                //返回1
                res = 1;
                break;
            }
            else if ((inputstr[i] == 'k' || inputstr[i] == 'K') && (i > 0))
            {
                val = val << 10;
                *intnum = val;
                res = 1;
                break;
            }
            else if ((inputstr[i] == 'm' || inputstr[i] == 'M') && (i > 0))
            {
                val = val << 20;
                *intnum = val;
                res = 1;
                break;
            }
            else if (ISVALIDDEC(inputstr[i]))
            {
                val = val * 10 + CONVERTDEC(inputstr[i]);
            }
            else
            {
                //无效输入返回0
                res = 0;
                break;
            }
        }
        //超过10位无效，返回0
        if (i >= 11)
        {
            res = 0;
        }
    }

    return res;
}

void FLASH_ProgramStart(char *pData)
{
//    FLASH_Status FLASHStatus = FLASH_COMPLETE;
//    uint32_t NbrOfPage = 0;
//    uint32_t EraseCounter = 0;
 
	char file_size[FILE_SIZE_LENGTH], *file_ptr;
	u32 i,size = 0,f_size;
	
//    FLASH_Unlock();
//    m_EraseCounter = 0;

	
		for (i = 0, file_ptr = pData; (*file_ptr != 0) && (i < FILE_NAME_LENGTH);)
		{
			FileName[i++] = *file_ptr++;
		}
		FileName[i++] = '\0';
		for (i = 0, file_ptr++; (*file_ptr != ' ') && (i < FILE_SIZE_LENGTH);)
		{
			file_size[i++] = *file_ptr++;
		}
		file_size[i++] = '\0';
		Str2Int(file_size, &size);


		memset(chainCipherBlock,0x00,sizeof(chainCipherBlock));
		aesDecInit();

		//测试数据包是否过大
		f_size = (uint32_t)(((*(vu16 *)(0x1FFFF7E0))) * PAGE_SIZE)+FLASH_BASE - ApplicationAddress;
		if (size > (f_size - 1))
		{
			m_Str[0] = ACK;
			m_Str[1] = CA;
			m_Str[2] = CA;
			m_Str[3] = 0;
			Serial_PutString(m_Str);
			return;
		}
		g_fileSize=size;
		g_updateSize=0;
//		flash_erase(ApplicationAddress,APP_SIZE);
		flash_erase(ApplicationAddress,size);
		m_ProgramAddr = ApplicationAddress; 

		//计算需要擦除Flash的页
//		NbrOfPage = FLASH_PagesMask(size);
    //NbrOfPage = FLASH_PagesMask(ApplicationSize);
//		FlashDestination = ApplicationAddress;
//    for (; (EraseCounter < NbrOfPage) && (FLASHStatus == FLASH_COMPLETE); EraseCounter++)
//    {
//        FLASHStatus = FLASH_ErasePage(ApplicationAddress + (PAGE_SIZE * EraseCounter));
//    }
//		FlashDestination += (PAGE_SIZE * EraseCounter);
}
static unsigned short int YModemCrc(char *pData, unsigned short sLen)
{  
   unsigned short int crc = 0;
   unsigned short int i = 0;
   while (sLen--)  //len是所要计算的长度
   {
       crc = crc^(int)(*pData++) << 8; //    
       for (i=8; i!=0; i--) 
       {
           if (crc & 0x8000)   
               crc = crc << 1 ^ 0x1021;    
           else
               crc = crc << 1;
       }    
   }
   return crc;
}
static int ReceivePacket (char *pRece, int sReceLen, char *pData, int *sLen, char cNum,u16 *pcrcval)
{
    int len = 0;            //数据的长度
    int tmp = 0;
		u8 cnumerrflg=0;

    if (pRece[0] == SOH)
    {
      gobal_crc16get=(pRece[16]<<8)|pRece[17];  
			len = PACKET_SIZE;
    } 
    else if (pRece[0] == STX)
    {
        len = PACKET_1K_SIZE;
    }
    else if (pRece[0] == EOT)   
    {
			
				gobal_crc16get=(pRece[16]<<8)|pRece[17];
			
        return FALSE;           //接收到结束标志
    }
    else if (pRece[0] == ETX)   
    {
        return FALSE;           //接收到中止标志 ctrl + c
    }
    else if (pRece[0] == CA)    //接收到中止标志
    {
        if (pRece[1] == CA)     //确认中止标志
            return FALSE; 
        else
            return -6;          //接收到中止错误标志
    }
    else
    {
        return -1;              //数据头错误
    }

//    if (pRece[1] != cNum)
//        return -2;              //数据编号错误
		if(pRece[1]>cNum)
		{
			return -2;
		}else if(pRece[1]<cNum)
		{
			cnumerrflg=1;
		}
     
//    if (pRece[2] != (char)(~cNum))
//        return -3;              //数据编号补码错误

    if (sReceLen < (len + PACKET_OVERHEAD))
        return 2;              //数据总长度错误

    // YModem只效验数据部分
    tmp = YModemCrc(pRece + PACKET_HEADER, len);
    if (((pRece[(len + PACKET_OVERHEAD) - 2] << 8) |pRece[(len + PACKET_OVERHEAD) - 1]) != tmp)
        return -5;              //crc效验错误

		if(cnumerrflg)return -9;
		
    memcpy(pData, &pRece[PACKET_HEADER], len);  //保存数据
    *sLen = len;
		
		*pcrcval=tmp;
		
    return TRUE;
}
void YmodemSendStr(unsigned char *s, eYM_STAT *stat, int *errCount)
{
	Serial_PutString(s);
	if (*s == ACK)          //错误计数器清零
	{
			*errCount = 0;
	}
	else if (*s == NAK)     //错误计数器累加
	{
			(*errCount)++;
			if ((*errCount) > MAX_ERRORS)  //超过最大错误次数
			{
					*stat = eYM_END;
			}
	}
}
void YmodemSendChar(unsigned char ch, eYM_STAT *stat, int *errCount)
{
//    while(TRUE != SendString(&ch, 1));
		SerialPutChar(ch);
    if (ch == ACK)          //错误计数器清零
    {
        *errCount = 0;
    }
    else if (ch == NAK)     //错误计数器累加
    {
        (*errCount)++;
        if ((*errCount) > MAX_ERRORS)  //超过最大错误次数
        {
            *stat = eYM_END;
        }
    }
}
/*******************************************************************************
* Function Name :char YmodemReceive(char *buff, unsigned short *len)
* Description   :YModem 处理程序
* Input         :pRece:接收到的数据帧   pData:帧中的数据部分
* Output        :res < 0: 接收结束 res>0 :接收到有效数据
* Other         :
* Date          :2013.02.19
*******************************************************************************/
eYM_STAT ymodemstat= eYM_INIT; 
u32 dbcnt=0;
int YmodemReceive(char *pData, uint32_t pLen)
{
	char Data[256] = {0};
	int Len = 0;
	
	u16 temgobalcrcval=0;
	
	int cRes = YM_VOIDER;
    //static eYM_STAT stat= eYM_INIT;          //当前状态
    static char endaffirmflg=0;
    static char affirmCount = 0;                //确认次数    
    static int iNumber = 0;                     //数据包编号
    static int sErrorCount = 0;                 //错误包次数
		
		static int iTimes=0;
    int8_t cTmp = 0;
	
    static int eTimYModem;
		if(++eTimYModem>=NAK_TIMEOUT){
			eTimYModem=NAK_TIMEOUT;
		}
	
		
    switch (ymodemstat)
    {
    case eYM_INIT:
        iNumber = 0;
        sErrorCount = 0;   
        affirmCount = 0;
        ymodemstat = eYM_RECE_HEAD_PACKET;
        eTimYModem=0;          //清超时计数器
				//gobal_crc16cal=0;
        break;

    case eYM_RECE_HEAD_PACKET:
        if (eTimYModem>=NAK_TIMEOUT)            //若等待超时 
        {         
						if(iTimes++>3){
							iTimes=0;
							eTimYModem = 0;
							ymodemstat = eYM_END;
						}else {
							//YmodemSendChar(CRC16, &stat, &sErrorCount);         //发送 'C'
							m_Str[0] = CRC16;
							m_Str[1] = 0;
							YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
							ymodemstat = eYM_INIT;
						}
            break;
        }
        if (pLen == 0)
            break;
  
        cTmp = ReceivePacket(pData, pLen, Data, &Len, iNumber & 0xFF,&temgobalcrcval);//没超时，查一下接收的信息
        switch (cTmp)
        {
				case 2:
					cRes = YM_FEWDATE;
					//eTimYModem = 0;
					return cRes;
        case TRUE:                      //接收正确
            if (pData[PACKET_HEADER] == 0){                      //无文件发送
                ymodemstat = eYM_END;
								//cRes = YM_FINISHDATE;
								//if(endaffirmflg && gobal_crc16cal==gobal_crc16get)cRes = YM_FINISHDATE;
								if(endaffirmflg && (gobal_crc16cal==gobal_crc16get || gobal_crc16get==0x0000))cRes = YM_FINISHDATE;
            }else{
                ymodemstat = eYM_RECE_DATA_START;                     //有文件发送
                cRes = YM_FILE_INFO;    //返回接收头文件
                iNumber++;
                affirmCount = 0;           
								FLASH_ProgramStart(Data);
								endaffirmflg=0;
								gobal_crc16cal=0;
            }
            break;

        case 0:                         //接收到结束标志
//            if (affirmCount){
//                iNumber = 0;  
//                //YmodemSendChar(ACK, &stat, &sErrorCount);       //正确应答
//								m_Str[0] = ACK;
//								m_Str[1] = 0;
//								YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
//            }else
						{       
                //YmodemSendChar(NAK, &stat, &sErrorCount);       //错误应答 二次确认
//								m_Str[0] = NAK;
//								m_Str[1] = 0;
//								YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
            }
//            affirmCount++;
						ymodemstat = eYM_END;
            break;
        default:                        //接收数据有误  
            affirmCount = 0;
            //YmodemSendChar(NAK, &stat, &sErrorCount);           //错误应答
						m_Str[0] = NAK;
						m_Str[1] = 0;
						YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
            break;
        }
        eTimYModem=0;                          //清超时计数器
        break;
        
    case eYM_RECE_DATA_START:
        ymodemstat = eYM_RECE_DATA;
        //YmodemSendChar(ACK, &stat, &sErrorCount);               //正确应答
        //YmodemSendChar(CRC16, &stat, &sErrorCount);             //发送 'C' 
				m_Str[0] = ACK;
				m_Str[1] = CRC16;
				m_Str[2] = 0;
				YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
        break;
                
    case eYM_RECE_DATA:
    {
				static u8 temnakcntflg=0;
			
				if (eTimYModem>=NAK_TIMEOUT)            //若等待超时 
        {
            if(temnakcntflg<6)
						{
							temnakcntflg++;
							eTimYModem=0;
								m_Str[0] = NAK;
								m_Str[1] = 0;
								YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);							
						}else
						{
							ymodemstat = eYM_END;					
						}
            break;
        }
            
        if (pLen == 0)
            break;
  
        cTmp = ReceivePacket(pData, pLen, Data, &Len, iNumber & 0xFF,&temgobalcrcval);
				temnakcntflg=0;
        switch (cTmp)
        {
				case 2:
					cRes = YM_FEWDATE;
					//eTimYModem = 0;
					return cRes;
        case TRUE:                      //接收正确
						
						gobal_crc16cal^=temgobalcrcval;
						
            cRes = YM_FILE_DATA;        //返回接收数据正确
            iNumber++;                  //
            affirmCount = 0;
				
						{						
							int i=0;
							unsigned char * buf_ptr = (unsigned char *)Data;
							for(i=0;i<Len;){
								aesDecrypt(buf_ptr, chainCipherBlock);
								i+=16;
								buf_ptr+=16;
							}
						}	
						g_updateSize += Len;
						flash_write(m_ProgramAddr,(uint32_t *)Data,Len);
						m_ProgramAddr += Len;

            //YmodemSendChar(ACK, &stat, &sErrorCount);        //正确应答
						m_Str[0] = ACK;
						m_Str[1] = 0;
						YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
            break;

        case 0:                         //接收到结束标志
          //if(gobal_crc16cal==gobal_crc16get)
					if((gobal_crc16cal==gobal_crc16get)||(gobal_crc16get==0x0000))
					{	
						endaffirmflg=1;	
						
						if (affirmCount)
            {
                iNumber = 0;
								//affirmCount=0;
                ymodemstat = eYM_RECE_HEAD_PACKET;
                //YmodemSendChar(ACK, &stat, &sErrorCount);    //正确应答
								m_Str[0] = ACK;
								m_Str[1] = 0;
								YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
            }
            else
            {
									//YmodemSendChar(NAK, &stat, &sErrorCount);    //错误应答
									m_Str[0] = NAK;
									m_Str[1] = 0;
									YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
									affirmCount++;
            }
					}else
					{
						endaffirmflg=0;
						gobal_crc16cal=0;
						ymodemstat = eYM_END;	
					}					
            break;
        default:                        //接收数据有误  
            affirmCount = 0;
            //YmodemSendChar(NAK, &stat, &sErrorCount);       //错误应答
						if(cTmp==-9)
						{
							m_Str[0] = ACK;
						}else
						{
							m_Str[0] = NAK;							
						}
						m_Str[1] = 0;
						YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
            break;
        } 
        eTimYModem=0;                      //清超时计数器   
		}
			break;        
    case eYM_END:
				//YmodemSendChar(ACK, &stat, &sErrorCount);           //中止
				//YmodemSendChar(CA, &stat, &sErrorCount);            //中止
				//YmodemSendChar(CA, &stat, &sErrorCount);            //中止
				m_Str[0] = ACK;
				m_Str[1] = CA;
				m_Str[2] = CA;
				m_Str[3] = 0;
				YmodemSendStr(m_Str, &ymodemstat, &sErrorCount);         //发送 'C'
				cRes = YM_EXIT;
				ymodemstat = eYM_INIT;
        break;
    }
    
    return cRes;
}


/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/
