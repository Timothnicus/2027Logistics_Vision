#ifndef RAW_PICKUP_H
#define RAW_PICKUP_H
/* MC02 可选适配层。在 Main_Task 上下文调用，不改变原工程的上电行为。 */
#include "QR.h"
#include "Chassis_visual.h"
#include "visual_unpack.h"
#include "cmsis_os2.h"

/* begin 完成该槽的预定位，store 执行实际夹取、抬升、入仓并确认成功。 */
typedef bool (*RawStep)(uint8_t color, uint8_t slot);

static inline bool Raw_ReadTask(uint32_t timeout_ms)
{
    /* 原 QR_WaitTaskCode 超时可能只收到一帧。 */
    return QR_WaitTaskCode(timeout_ms) && QR_Task.order_valid && QR_Task.color_valid;
}

static inline bool Raw_PickThree(uint8_t batch, int yaw, RawStep begin, RawStep store)
{
    if (!begin || !store || batch < 1 || batch > 2 ||
        !QR_Task.order_valid || !QR_Task.color_valid) return false;
    uint8_t offset = 3U * (batch - 1U), seen = 0;
    for (uint8_t i=0; i<3; ++i) {
        /* HMI 的第 1、3 组保存在 color，值为比赛编号 1..6。 */
        uint8_t n = QR_Task.color[offset+i];
        if (!n || n > COLOR_NUM || (seen & (1U << n))) return false;
        seen |= 1U << n;
        color_task[i] = n-1U;
    }
    for (uint8_t i=0; i<3; ++i) {
        uint8_t col = color_task[i];
        if (!begin(col,i+1U)) return false;
        Chassis_Visual_SetBlockColor(col);
        uint32_t start = HAL_GetTick(), last = start;
        uint32_t seq = visual_block_seq;
        Chassis_Visual_Start(CHASSIS_VISUAL_MATERIAL_BLOCK,400,300,yaw,0U);
        for (;;) {
            Chassis_Visual_State_e s = Chassis_Visual_GetState();
            uint32_t now = HAL_GetTick();
            if (visual_block_seq != seq) {
                seq = visual_block_seq;
                last = now;
            }
            if (s == CHASSIS_VISUAL_FINISHED) {
                if (now-last > 150U) return false;
                break;
            }
            if ((s != CHASSIS_VISUAL_WAIT_DATA && s != CHASSIS_VISUAL_ADJUSTING)
                || (s == CHASSIS_VISUAL_ADJUSTING && now-last > 150U)
                || now-start > 30000U) {
                Chassis_Visual_Stop();
                return false;
            }
            osDelay(10U);
        }
        if (!store(col,i+1U)) return false;
    }
    return true;
}
#endif
