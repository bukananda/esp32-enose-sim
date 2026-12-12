/*
 * driver/spi_master.h - Sintaks Resmi ESP-IDF v5.x (ESP32-WROOM-32 SPI Master)
 * Referensi: https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/peripherals/spi_master.html
 */
#ifndef ESP_IDF_SIM_DRIVER_SPI_MASTER_H
#define ESP_IDF_SIM_DRIVER_SPI_MASTER_H

#include "esp_err.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    SPI1_HOST = 0,
    SPI2_HOST = 1,
    SPI3_HOST = 2,
    SPI_HOST_MAX = 3
} spi_host_device_t;

#define HSPI_HOST SPI2_HOST
#define VSPI_HOST SPI3_HOST

typedef enum {
    SPI_DMA_DISABLED = 0,
    SPI_DMA_CH1 = 1,
    SPI_DMA_CH2 = 2,
    SPI_DMA_CH_AUTO = 3
} spi_dma_chan_t;

typedef struct {
    int mosi_io_num;
    int miso_io_num;
    int sclk_io_num;
    int quadwp_io_num;
    int quadhd_io_num;
    int max_transfer_sz;
    uint32_t flags;
} spi_bus_config_t;

typedef struct {
    uint8_t mode;
    int clock_speed_hz;
    int spics_io_num;
    int queue_size;
    uint32_t flags;
} spi_device_interface_config_t;

#define SPI_TRANS_USE_RXDATA (1U << 2)
#define SPI_TRANS_USE_TXDATA (1U << 3)

typedef struct {
    uint32_t flags;
    size_t length;      /* Total panjang transfer dalam BIT */
    size_t rxlength;    /* Panjang baca dalam BIT (0 = sama dengan length) */
    const void *tx_buffer;
    uint8_t tx_data[4];
    void *rx_buffer;
    uint8_t rx_data[4];
} spi_transaction_t;

typedef struct spi_device_t *spi_device_handle_t;

esp_err_t spi_bus_initialize(spi_host_device_t host_id, const spi_bus_config_t *bus_config, spi_dma_chan_t dma_chan);
esp_err_t spi_bus_free(spi_host_device_t host_id);
esp_err_t spi_bus_add_device(spi_host_device_t host_id, const spi_device_interface_config_t *dev_config, spi_device_handle_t *handle);
esp_err_t spi_bus_remove_device(spi_device_handle_t handle);
esp_err_t spi_device_transmit(spi_device_handle_t handle, spi_transaction_t *trans_desc);
esp_err_t spi_device_polling_transmit(spi_device_handle_t handle, spi_transaction_t *trans_desc);

#ifdef __cplusplus
}
#endif

#endif /* ESP_IDF_SIM_DRIVER_SPI_MASTER_H */
