/*
 * Wire.h - Wrapper I2C Master Resmi Arduino-ESP32 di atas driver/i2c_master.h (ESP-IDF v5.x)
 */
#ifndef ESP_IDF_SIM_WIRE_H
#define ESP_IDF_SIM_WIRE_H

#include "Arduino.h"
#include "driver/i2c_master.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
class TwoWire {
public:
    bool begin(int sda = 21, int scl = 22, uint32_t frequency = 100000U) {
        freq_hz_ = frequency;
        tx_len_ = 0;
        rx_len_ = 0;
        rx_pos_ = 0;
        pending_rep_start_ = false;
        for (int i = 0; i < dev_count_; i++) {
            if (dev_handles_[i]) {
                i2c_master_bus_rm_device(dev_handles_[i]);
                dev_handles_[i] = nullptr;
            }
            dev_addrs_[i] = 0;
        }
        dev_count_ = 0;
        if (bus_ != nullptr) {
            i2c_del_master_bus(bus_);
            bus_ = nullptr;
        }
        i2c_master_bus_config_t cfg = {};
        cfg.i2c_port = I2C_NUM_0;
        cfg.sda_io_num = (gpio_num_t)sda;
        cfg.scl_io_num = (gpio_num_t)scl;
        cfg.clk_source = I2C_CLK_SRC_DEFAULT;
        cfg.glitch_ignore_cnt = 7;
        cfg.flags.enable_internal_pullup = 1;
        if (i2c_new_master_bus(&cfg, &bus_) != ESP_OK) {
            return false;
        }
        return true;
    }

    void setClock(uint32_t frequency) {
        freq_hz_ = frequency;
    }

    void beginTransmission(uint8_t address) {
        tx_addr_ = address;
        tx_len_ = 0;
        pending_rep_start_ = false;
    }

    size_t write(uint8_t data) {
        if (tx_len_ >= sizeof(tx_buf_)) return 0;
        tx_buf_[tx_len_++] = data;
        return 1;
    }

    size_t write(const uint8_t *data, size_t len) {
        size_t written = 0;
        for (size_t i = 0; i < len && tx_len_ < sizeof(tx_buf_); i++) {
            tx_buf_[tx_len_++] = data[i];
            written++;
        }
        return written;
    }

    uint8_t endTransmission(bool sendStop = true) {
        if (!bus_) return 4;
        if (!sendStop) {
            pending_rep_start_ = true;
            return 0;
        }
        i2c_master_dev_handle_t dev = get_or_add_dev_(tx_addr_);
        if (!dev) return 4;
        esp_err_t rc = i2c_master_transmit(dev, tx_buf_, tx_len_, 50);
        tx_len_ = 0;
        pending_rep_start_ = false;
        return (rc == ESP_OK) ? 0 : 2;
    }

    size_t requestFrom(uint8_t address, size_t quantity) {
        rx_len_ = 0;
        rx_pos_ = 0;
        if (!bus_ || quantity == 0 || quantity > sizeof(rx_buf_)) return 0;
        i2c_master_dev_handle_t dev = get_or_add_dev_(address);
        if (!dev) return 0;

        esp_err_t rc;
        if (pending_rep_start_ && tx_addr_ == address && tx_len_ > 0) {
            rc = i2c_master_transmit_receive(dev, tx_buf_, tx_len_, rx_buf_, quantity, 50);
            tx_len_ = 0;
            pending_rep_start_ = false;
        } else {
            rc = i2c_master_receive(dev, rx_buf_, quantity, 50);
        }
        if (rc != ESP_OK) return 0;
        rx_len_ = quantity;
        return quantity;
    }

    int available(void) const {
        return (int)(rx_len_ - rx_pos_);
    }

    int read(void) {
        if (rx_pos_ >= rx_len_) return -1;
        return (int)rx_buf_[rx_pos_++];
    }

private:
    static const int MAX_DEVS = 16;
    i2c_master_bus_handle_t bus_ = nullptr;
    uint32_t freq_hz_ = 100000U;
    uint8_t dev_addrs_[MAX_DEVS] = {0};
    i2c_master_dev_handle_t dev_handles_[MAX_DEVS] = {nullptr};
    int dev_count_ = 0;

    uint8_t tx_addr_ = 0;
    uint8_t tx_buf_[64] = {0};
    size_t  tx_len_ = 0;
    bool    pending_rep_start_ = false;

    uint8_t rx_buf_[64] = {0};
    size_t  rx_len_ = 0;
    size_t  rx_pos_ = 0;

    i2c_master_dev_handle_t get_or_add_dev_(uint8_t addr) {
        for (int i = 0; i < dev_count_; i++) {
            if (dev_addrs_[i] == addr) return dev_handles_[i];
        }
        if (dev_count_ >= MAX_DEVS || !bus_) return nullptr;
        i2c_device_config_t dcfg = {};
        dcfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        dcfg.device_address = addr;
        dcfg.scl_speed_hz = freq_hz_;
        i2c_master_dev_handle_t h = nullptr;
        if (i2c_master_bus_add_device(bus_, &dcfg, &h) != ESP_OK) return nullptr;
        dev_addrs_[dev_count_] = addr;
        dev_handles_[dev_count_] = h;
        dev_count_++;
        return h;
    }
};

extern TwoWire Wire;
#endif /* __cplusplus */

#endif /* ESP_IDF_SIM_WIRE_H */
