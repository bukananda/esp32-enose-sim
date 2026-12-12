/*
 * esp_timer.h - Kompatibilitas Timer Mikrodetik ESP-IDF v5.x
 */
#ifndef ESP_IDF_SIM_ESP_TIMER_H
#define ESP_IDF_SIM_ESP_TIMER_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

int64_t esp_timer_get_time(void);

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_ESP_TIMER_H */
