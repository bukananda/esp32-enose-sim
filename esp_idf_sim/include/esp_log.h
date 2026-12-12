/*
 * esp_log.h - Kompatibilitas API Logging Resmi ESP-IDF v5.x
 */
#ifndef ESP_IDF_SIM_ESP_LOG_H
#define ESP_IDF_SIM_ESP_LOG_H

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    ESP_LOG_NONE = 0,
    ESP_LOG_ERROR,
    ESP_LOG_WARN,
    ESP_LOG_INFO,
    ESP_LOG_DEBUG,
    ESP_LOG_VERBOSE
} esp_log_level_t;

void esp_log_write_sim(esp_log_level_t level, const char *tag, const char *fmt, ...);

#define ESP_LOGE(tag, format, ...) esp_log_write_sim(ESP_LOG_ERROR, tag, format, ##__VA_ARGS__)
#define ESP_LOGW(tag, format, ...) esp_log_write_sim(ESP_LOG_WARN,  tag, format, ##__VA_ARGS__)
#define ESP_LOGI(tag, format, ...) esp_log_write_sim(ESP_LOG_INFO,  tag, format, ##__VA_ARGS__)
#define ESP_LOGD(tag, format, ...) esp_log_write_sim(ESP_LOG_DEBUG, tag, format, ##__VA_ARGS__)
#define ESP_LOGV(tag, format, ...) esp_log_write_sim(ESP_LOG_VERBOSE, tag, format, ##__VA_ARGS__)

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_ESP_LOG_H */
