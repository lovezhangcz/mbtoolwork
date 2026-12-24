/**
  ******************************************************************************
  * @file    test_flow.h
  * @brief   测试流程状态机（依据 design/测试方案与接口定义_v0.2.md §3）
  *
  *  自动基础流程状态序列（枚举值保持不变）：
  *    自检 → PC14 上电键 → PC13 送电 → PC15 按住开机
  *    → 原生 0x9B/0xBB 通讯建立后释放 PC15 → 模拟量展示
  *    → PB12 第 3 路键 → PC13 断电 → PD0 残电排放 → 待机。
  *  不做电机测试或 ADC 合格门限判定；KEY2 中途取消也走断电放电。
  *  测试中途 KEY2(取消) → POWER_OFF；自检失败 → SELF_ERR 停机。
  *
  *  由 CMotionTask 以 10ms 周期调用 test_flow_run()。
  ******************************************************************************
  */

#ifndef __TEST_FLOW_H
#define __TEST_FLOW_H

#ifdef __cplusplus
 extern "C" {
#endif

#include "my_type.h"

typedef enum {
    TF_SELF_CHECK = 0,   /* 治具自检 */
    TF_SELF_ERR,         /* 自检失败停机 */
    TF_WAIT_BOARD,       /* 调试版等待 PC14 上电键 */
    TF_PRE_CHECK,        /* 上电前检查（母线残压/放电回路） */
    TF_POWER_ON,         /* 继电器吸合，给被测板通电 */
    TF_BOOT_DUT,         /* PC15 按住被测主板开机键 */
    TF_VOLTAGE_TEST,     /* 治具侧四路电压检查 */
    TF_COMM_TEST,        /* 串口握手+版本读取 */
    TF_DATA_ACQ,         /* 读主板自采数据 */
    TF_MOTOR_TEST,       /* 电机实测（主板 selfcheck 整套） */
    TF_RESULT,           /* 结果显示 */
    TF_POWER_OFF,        /* 断 PC13 后控制 PD0 残电排放 */
    TF_STATE_NUM
} tf_state_e;

/* 判定类失败记录（判定失败不终止，记录后继续） */
#define TF_FAIL_MAX   16
typedef struct {
    u8  cnt;
    u8  state[TF_FAIL_MAX];      /* 失败发生时的状态 */
    u8  item[TF_FAIL_MAX];       /* 相关测试项索引（0xFF=与测试项无关） */
    s16 value[TF_FAIL_MAX];      /* 实测值 */
} tf_fail_t;
extern tf_fail_t g_tf_fail;

void        test_flow_init(void);
void        test_flow_run(void);          /* 10ms 周期 */
tf_state_e  test_flow_state(void);
u8          test_flow_progress(void);     /* 0~100，供进度条 */
const char *test_flow_state_text(void);   /* 当前状态中文文本 */
void        test_flow_key(u8 idx);
/* 上位机人工核对：冻结自动测试，退出时安全关闭输出并回到等待放板 */
void        test_flow_set_manual(u8 on);
u8          test_flow_manual(void);
/* 屏被重刷/重连后，把主页静态字段和 34 项结果全量回填一遍 */
void        test_flow_ui_reload(void);        /* 1=测试键 2=KEY2 3=KEY3 */

#ifdef __cplusplus
}
#endif

#endif /* __TEST_FLOW_H */
