/*
 * freertos/FreeRTOS.h - Kompatibilitas Tipe & Makro FreeRTOS ESP-IDF v5.x
 */
#ifndef ESP_IDF_SIM_FREERTOS_H
#define ESP_IDF_SIM_FREERTOS_H

#include <stdint.h>

typedef uint32_t TickType_t;
typedef int32_t  BaseType_t;
typedef uint32_t UBaseType_t;

#define pdFALSE                 ((BaseType_t)0)
#define pdTRUE                  ((BaseType_t)1)
#define pdPASS                  (pdTRUE)
#define pdFAIL                  (pdFALSE)

#define configTICK_RATE_HZ      1000U
#define portTICK_PERIOD_MS      (1000U / configTICK_RATE_HZ)
#define pdMS_TO_TICKS(xTimeInMs) ((TickType_t)(((uint64_t)(xTimeInMs) * configTICK_RATE_HZ) / 1000ULL))

#endif /* ESP_IDF_SIM_FREERTOS_H */
