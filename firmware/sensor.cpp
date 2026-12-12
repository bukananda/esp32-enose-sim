/*
 * sensor.cpp - Implementasi Driver Sensor E-Nose Gaya Arduino-ESP32 (Wire + OneWire + digitalRead)
 */
#include "sensor.h"
#include "board_pins.h"

#include <Arduino.h>
#include <Wire.h>
#include "onewire_bus.h"

#include <math.h>
#include <string.h>

static onewire_bus_handle_t g_ow_bus = nullptr;

/* --- CRC-8 Sensirion SHT31 (polinomial 0x31, init 0xFF) --- */
static uint8_t sht31_crc8(const uint8_t *data, size_t len) {
    uint8_t crc = 0xFF;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x31) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

/* --- CRC-8 Dallas/Maxim 1-Wire DS18B20 (polinomial refleksi 0x8C) --- */
static uint8_t onewire_crc8(const uint8_t *data, size_t len) {
    uint8_t crc = 0x00;
    for (size_t i = 0; i < len; i++) {
        uint8_t inbyte = data[i];
        for (int b = 0; b < 8; b++) {
            uint8_t mix = (crc ^ inbyte) & 0x01;
            crc >>= 1;
            if (mix) crc ^= 0x8C;
            inbyte >>= 1;
        }
    }
    return crc;
}

static uint8_t bcd_to_bin(uint8_t v) {
    return (uint8_t)(((v >> 4) * 10U) + (v & 0x0FU));
}

/* --- Baca 1 kanal single-ended ADS1115 lewat Wire (PGA +-4,096 V) --- */
static bool ads1115_read_single(uint8_t addr, int ch, float *out_v) {
    if (ch < 0 || ch > 3) return false;
    uint16_t cfg = (uint16_t)(0x8000U | ((4U + (uint16_t)ch) << 12) | (0x01U << 9) | 0x0100U | (0x04U << 5) | 0x0003U);

    Wire.beginTransmission(addr);
    Wire.write(0x01);
    Wire.write((uint8_t)(cfg >> 8));
    Wire.write((uint8_t)(cfg & 0xFF));
    if (Wire.endTransmission(true) != 0) return false;

    Wire.beginTransmission(addr);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) return false;

    if (Wire.requestFrom(addr, (size_t)2) != 2) return false;
    uint8_t hi = (uint8_t)Wire.read();
    uint8_t lo = (uint8_t)Wire.read();
    int16_t raw = (int16_t)(((uint16_t)hi << 8) | lo);
    *out_v = (float)raw * (4.096f / 32768.0f);
    return true;
}

/* --- Baca SHT31 lewat Wire (perintah 0x2C 0x06 + cek CRC-8) --- */
static bool sht31_read(uint8_t addr, float *out_t, float *out_rh) {
    Wire.beginTransmission(addr);
    Wire.write(0x2C);
    Wire.write(0x06);
    if (Wire.endTransmission(false) != 0) return false;

    if (Wire.requestFrom(addr, (size_t)6) != 6) return false;
    uint8_t rx[6];
    for (int i = 0; i < 6; i++) rx[i] = (uint8_t)Wire.read();

    if (sht31_crc8(rx, 2) != rx[2] || sht31_crc8(rx + 3, 2) != rx[5]) return false;
    uint16_t raw_t  = (uint16_t)(((uint16_t)rx[0] << 8) | rx[1]);
    uint16_t raw_rh = (uint16_t)(((uint16_t)rx[3] << 8) | rx[4]);
    *out_t  = -45.0f + 175.0f * ((float)raw_t / 65535.0f);
    *out_rh = 100.0f * ((float)raw_rh / 65535.0f);
    return true;
}

/* --- Baca 1 probe DS18B20 pada bus 1-Wire GPIO4 --- */
static bool ds18b20_read_probe(int idx, float *out_t) {
    uint8_t sp[9] = {0};
    if (onewire_ds18b20_read_scratchpad(g_ow_bus, idx, sp) != ESP_OK) return false;
    if (onewire_crc8(sp, 8) != sp[8]) return false;
    int16_t raw = (int16_t)(((uint16_t)sp[1] << 8) | sp[0]);
    float t = (float)raw * 0.0625f;
    if (t < -55.0f || t > 125.0f) return false;
    *out_t = t;
    return true;
}

/* --- Baca waktu dari DS3231 (0x68) lewat Wire --- */
static bool ds3231_read_epoch(uint32_t *out_epoch) {
    Wire.beginTransmission(ADDR_RTC_DS3231);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) return false;

    if (Wire.requestFrom(ADDR_RTC_DS3231, (size_t)7) != 7) return false;
    uint8_t rx[7];
    for (int i = 0; i < 7; i++) rx[i] = (uint8_t)Wire.read();

    uint32_t sec = bcd_to_bin(rx[0] & 0x7F);
    uint32_t min = bcd_to_bin(rx[1] & 0x7F);
    uint32_t hr  = bcd_to_bin(rx[2] & 0x3F);
    uint32_t day = bcd_to_bin(rx[4] & 0x3F);
    uint32_t mon = bcd_to_bin(rx[5] & 0x1F);
    uint32_t yr  = 2000U + bcd_to_bin(rx[6]);
    uint32_t days = (yr - 1970U) * 365U + (yr - 1969U) / 4U + (mon - 1U) * 30U + (day > 0 ? day - 1U : 0U);
    *out_epoch = days * 86400U + hr * 3600U + min * 60U + sec;
    return true;
}

void sensor_init(void) {
    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_CLOCK_HZ);
    Wire.setClock(I2C_CLOCK_HZ);

    if (g_ow_bus == nullptr) {
        onewire_bus_config_t ow_cfg = { (gpio_num_t)PIN_ONEWIRE_DQ };
        onewire_new_bus_rmt(&ow_cfg, &g_ow_bus);
    }

    pinMode(PIN_LID_SAFE, INPUT_PULLUP);
    pinMode(PIN_TRIP_SAFE, INPUT_PULLUP);
    Serial.println("[SENS] Inisialisasi Wire I2C (G21/G22), 1-Wire (G4), dan pin aman (G18/G19)");
}

void sensor_read_all(SensorReading *out) {
    memset(out, 0, sizeof(*out));

    /* 1. Pengaman perangkat keras (0 = aman, 1 = terbuka/trip/kabel putus) */
    out->lid_safe  = (digitalRead(PIN_LID_SAFE) == LOW);
    out->trip_safe = (digitalRead(PIN_TRIP_SAFE) == LOW);

    /* 2. Pembacaan 4 kanal gas + Vref 5V melalui 2x ADS1115 (0x48 & 0x49) */
    bool ok_a0 = ads1115_read_single(ADDR_ADS1115_1, 0, &out->adc_v[0]);
    bool ok_a1 = ads1115_read_single(ADDR_ADS1115_1, 1, &out->adc_v[1]);
    bool ok_vr = ads1115_read_single(ADDR_ADS1115_1, 2, &out->adc_vref_v);
    bool ok_b0 = ads1115_read_single(ADDR_ADS1115_2, 0, &out->adc_v[2]);
    bool ok_b1 = ads1115_read_single(ADDR_ADS1115_2, 1, &out->adc_v[3]);

    out->gas_valid = false;
    if (ok_a0 && ok_a1 && ok_vr && ok_b0 && ok_b1) {
        float vc = out->adc_vref_v / SENSOR_DIV_RATIO;
        out->vc_measured_v = vc;
        if (vc >= 4.3f && vc <= 5.6f) {
            bool all_ch_ok = true;
            for (int ch = 0; ch < SENSOR_N_GAS_CH; ch++) {
                float v_adc = out->adc_v[ch];
                if (v_adc < 0.05f || v_adc > 3.25f) {
                    all_ch_ok = false;
                    break;
                }
                float v_out = v_adc / SENSOR_DIV_RATIO;
                if (v_out <= 0.05f || v_out >= vc - 0.05f) {
                    all_ch_ok = false;
                    break;
                }
                out->rs_kohm[ch] = SENSOR_RB_KOHM * (vc / v_out - 1.0f);
            }
            out->gas_valid = all_ch_ok;
        }
    }

    /* 3. Pembacaan 3 probe suhu DS18B20 pada 1-Wire GPIO4 */
    out->temp_valid = false;
    if (onewire_bus_reset(g_ow_bus) == ESP_OK) {
        bool ok_m = ds18b20_read_probe(0, &out->t_milk_c);
        bool ok_p = ds18b20_read_probe(1, &out->t_plate_c);
        bool ok_c = ds18b20_read_probe(2, &out->t_cell_c);
        out->temp_valid = (ok_m && ok_p && ok_c);
    }

    /* 4. Pembacaan 2x SHT31 (0x44 headspace, 0x45 ruang sensor) */
    bool ok_sh1 = sht31_read(ADDR_SHT31_HS, &out->t_headspace_c, &out->rh_headspace_pct);
    bool ok_sh2 = sht31_read(ADDR_SHT31_CELL, &out->t_cell_sht_c, &out->rh_cell_pct);
    out->rh_valid = (ok_sh1 && ok_sh2);

    /* 5. Pembacaan RTC DS3231 (0x68) */
    out->rtc_valid = ds3231_read_epoch(&out->rtc_epoch);
}
