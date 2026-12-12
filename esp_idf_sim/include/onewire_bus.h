/*
 * onewire_bus.h - Antarmuka 1-Wire Bus DS18B20 Kompatibel ESP-IDF v5.x (GPIO4)
 * Pada simulasi: terhubung ke NetlistEngine (DS18B20 9-byte scratchpad + Dallas CRC-8).
 * Pada ESP32 fisik: dapat diganti komponen resmi `espressif/onewire_bus` + `espressif/ds18b20`.
 */
#ifndef ESP_IDF_SIM_ONEWIRE_BUS_H
#define ESP_IDF_SIM_ONEWIRE_BUS_H

#include "driver/gpio.h"
#include "esp_err.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    gpio_num_t bus_gpio_num;
} onewire_bus_config_t;

typedef struct onewire_bus_t *onewire_bus_handle_t;

esp_err_t onewire_new_bus_rmt(const onewire_bus_config_t *bus_config, onewire_bus_handle_t *ret_bus);
esp_err_t onewire_bus_reset(onewire_bus_handle_t bus);
esp_err_t onewire_ds18b20_read_scratchpad(onewire_bus_handle_t bus, int device_index, uint8_t scratchpad_9[9]);

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_ONEWIRE_BUS_H */
