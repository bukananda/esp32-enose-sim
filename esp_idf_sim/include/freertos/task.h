/*
 * freertos/task.h - Kompatibilitas Task Delay FreeRTOS ESP-IDF v5.x
 */
#ifndef ESP_IDF_SIM_FREERTOS_TASK_H
#define ESP_IDF_SIM_FREERTOS_TASK_H

#include "FreeRTOS.h"

#ifdef __cplusplus
extern "C" {
#endif

void vTaskDelay(const TickType_t xTicksToDelay);
TickType_t xTaskGetTickCount(void);

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_FREERTOS_TASK_H */
