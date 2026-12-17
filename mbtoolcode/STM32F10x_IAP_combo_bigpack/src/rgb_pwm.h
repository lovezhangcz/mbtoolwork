#ifndef _RGB_PWM_H_
#define _RGB_PWM_H_

void rgb_init(void);
void rgb_close(void);
void sendToLed(u8 rgb_left[],u8 rgb_right[]);

#endif
