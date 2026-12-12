/*
 * esp_err.h - Kompatibilitas API ESP-IDF v5.x (docs.espressif.com/projects/esp-idf/en/stable/esp32)
 */
#ifndef ESP_IDF_SIM_ESP_ERR_H
#define ESP_IDF_SIM_ESP_ERR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef int32_t esp_err_t;

#define ESP_OK                  0
#define ESP_FAIL                -1
#define ESP_ERR_NO_MEM          0x101
#define ESP_ERR_INVALID_ARG     0x102
#define ESP_ERR_INVALID_STATE   0x103
#define ESP_ERR_INVALID_SIZE    0x104
#define ESP_ERR_NOT_FOUND       0x105
#define ESP_ERR_NOT_SUPPORTED   0x106
#define ESP_ERR_TIMEOUT         0x107
#define ESP_ERR_INVALID_RESPONSE 0x108

const char *esp_err_to_name(esp_err_t code);
void _esp_error_check_failed(esp_err_t rc, const char *file, int line, const char *expr);

#define ESP_ERROR_CHECK(x) do {                                         \
        esp_err_t err_rc_ = (x);                                        \
        if (err_rc_ != ESP_OK) {                                        \
            _esp_error_check_failed(err_rc_, __FILE__, __LINE__, #x);   \
        }                                                               \
    } while (0)

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_ESP_ERR_H */
