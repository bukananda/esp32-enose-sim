/*
 * sensor.h - Driver Sensor E-Nose Berbasis Arduino-ESP32 (Wire.h + OneWire + GPIO)
 */
#ifndef SENSOR_H
#define SENSOR_H

#include <stdbool.h>
#include <stdint.h>

#define SENSOR_N_GAS_CH   4
#define SENSOR_RB_KOHM    7.87f
#define SENSOR_DIV_RATIO  (22.0f / 37.0f) /* Pembagi 15 kOhm / 22 kOhm (rasio 0,5946) */

typedef struct {
    /* 4 kanal gas MOS: [0]=MQ135, [1]=MQ3B, [2]=TGS2602, [3]=TGS2620 */
    float adc_v[SENSOR_N_GAS_CH];
    float adc_vref_v;
    float vc_measured_v;
    float rs_kohm[SENSOR_N_GAS_CH];
    bool  gas_valid;

    /* 3 probe DS18B20 pada bus 1-Wire GPIO4 */
    float t_milk_c;
    float t_plate_c;
    float t_cell_c;
    bool  temp_valid;

    /* 2 sensor SHT31 (0x44 headspace, 0x45 ruang sensor) */
    float t_headspace_c;
    float rh_headspace_pct;
    float t_cell_sht_c;
    float rh_cell_pct;
    bool  rh_valid;

    /* Waktu RTC DS3231 (0x68) */
    uint32_t rtc_epoch;
    bool     rtc_valid;

    /* Pengaman perangkat keras (aktif rendah di pin -> true = aman) */
    bool lid_safe;
    bool trip_safe;
} SensorReading;

void sensor_init(void);
void sensor_read_all(SensorReading *out);

#endif /* SENSOR_H */
