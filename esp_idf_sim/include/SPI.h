/*
 * SPI.h - Wrapper SPI Master Resmi Arduino-ESP32 di atas driver/spi_master.h (ESP-IDF v5.x)
 *
 * Pin bawaan ESP32-WROOM-32:
 *   - VSPI (default SPI): SCK=18, MISO=19, MOSI=23, SS=5
 *   - HSPI              : SCK=14, MISO=12, MOSI=13, SS=15
 */
#ifndef ESP_IDF_SIM_SPI_H
#define ESP_IDF_SIM_SPI_H

#include "Arduino.h"
#include "driver/spi_master.h"
#include <stddef.h>
#include <stdint.h>

#ifndef LSBFIRST
#define LSBFIRST 0
#endif
#ifndef MSBFIRST
#define MSBFIRST 1
#endif

#define SPI_MODE0 0
#define SPI_MODE1 1
#define SPI_MODE2 2
#define SPI_MODE3 3

#define HSPI 1
#define VSPI 2

#ifdef __cplusplus
class SPISettings {
public:
    SPISettings(uint32_t clock = 1000000U, uint8_t bitOrder = MSBFIRST, uint8_t dataMode = SPI_MODE0)
        : _clock(clock), _bitOrder(bitOrder), _dataMode(dataMode) {}

    uint32_t _clock;
    uint8_t  _bitOrder;
    uint8_t  _dataMode;
};

class SPIClass {
public:
    explicit SPIClass(uint8_t spi_bus = VSPI)
        : host_((spi_bus == HSPI) ? HSPI_HOST : VSPI_HOST) {}

    void begin(int8_t sck = -1, int8_t miso = -1, int8_t mosi = -1, int8_t ss = -1) {
        if (dev_) {
            spi_bus_remove_device(dev_);
            dev_ = nullptr;
        }
        if (bus_ready_) {
            spi_bus_free(host_);
            bus_ready_ = false;
        }
        if (sck < 0 && miso < 0 && mosi < 0) {
            if (host_ == HSPI_HOST) {
                sck = 14; miso = 12; mosi = 13; if (ss < 0) ss = 15;
            } else {
                sck = 18; miso = 19; mosi = 23; if (ss < 0) ss = 5;
            }
        }
        sck_ = sck;
        miso_ = miso;
        mosi_ = mosi;
        ss_ = ss;

        spi_bus_config_t buscfg = {};
        buscfg.mosi_io_num = mosi_;
        buscfg.miso_io_num = miso_;
        buscfg.sclk_io_num = sck_;
        buscfg.quadwp_io_num = -1;
        buscfg.quadhd_io_num = -1;
        buscfg.max_transfer_sz = 65536;
        if (spi_bus_initialize(host_, &buscfg, SPI_DMA_CH_AUTO) != ESP_OK) {
            return;
        }
        bus_ready_ = true;

        spi_device_interface_config_t devcfg = {};
        devcfg.mode = 0;
        devcfg.clock_speed_hz = (int)clock_hz_;
        devcfg.spics_io_num = -1; /* CS dikendalikan manual oleh sketch via digitalWrite */
        devcfg.queue_size = 1;
        spi_bus_add_device(host_, &devcfg, &dev_);
    }

    void end() {
        if (dev_) {
            spi_bus_remove_device(dev_);
            dev_ = nullptr;
        }
        if (bus_ready_) {
            spi_bus_free(host_);
            bus_ready_ = false;
        }
    }

    void beginTransaction(SPISettings settings) {
        clock_hz_ = settings._clock;
        if (!dev_) begin();
    }

    void endTransaction() {}

    uint8_t transfer(uint8_t data) {
        uint8_t rx = 0;
        transferBytes(&data, &rx, 1);
        return rx;
    }

    uint16_t transfer16(uint16_t data) {
        uint8_t tx[2] = { (uint8_t)(data >> 8), (uint8_t)(data & 0xFF) };
        uint8_t rx[2] = { 0, 0 };
        transferBytes(tx, rx, 2);
        return (uint16_t)(((uint16_t)rx[0] << 8) | rx[1]);
    }

    void transfer(void *buf, size_t count) {
        if (!buf || count == 0) return;
        transferBytes((const uint8_t *)buf, (uint8_t *)buf, (uint32_t)count);
    }

    void transferBytes(const uint8_t *data, uint8_t *out, uint32_t size) {
        if (!dev_ || size == 0) return;
        spi_transaction_t t = {};
        t.length = (size_t)size * 8U;
        t.tx_buffer = data;
        t.rx_buffer = out;
        spi_device_polling_transmit(dev_, &t);
    }

    void write(uint8_t data) {
        transferBytes(&data, nullptr, 1);
    }

    void write16(uint16_t data) {
        uint8_t tx[2] = { (uint8_t)(data >> 8), (uint8_t)(data & 0xFF) };
        transferBytes(tx, nullptr, 2);
    }

    void writeBytes(const uint8_t *data, uint32_t size) {
        if (!data || size == 0) return;
        transferBytes(data, nullptr, size);
    }

    void writePixels(const void *data, uint32_t size) {
        if (!data || size == 0) return;
        transferBytes((const uint8_t *)data, nullptr, size);
    }

    void writePattern(const uint8_t *data, uint8_t size, uint32_t repeat) {
        if (!data || size == 0 || repeat == 0) return;
        uint8_t chunk[256];
        uint32_t per_chunk = sizeof(chunk) / size;
        if (per_chunk == 0) per_chunk = 1;
        while (repeat > 0) {
            uint32_t n = (repeat < per_chunk) ? repeat : per_chunk;
            for (uint32_t i = 0; i < n; i++) {
                for (uint8_t j = 0; j < size; j++) {
                    chunk[i * size + j] = data[j];
                }
            }
            transferBytes(chunk, nullptr, n * size);
            repeat -= n;
        }
    }

private:
    spi_host_device_t host_ = VSPI_HOST;
    spi_device_handle_t dev_ = nullptr;
    bool bus_ready_ = false;
    int8_t sck_ = 18;
    int8_t miso_ = 19;
    int8_t mosi_ = 23;
    int8_t ss_ = 5;
    uint32_t clock_hz_ = 15000000U;
};

extern SPIClass SPI;
#endif /* __cplusplus */

#endif /* ESP_IDF_SIM_SPI_H */
