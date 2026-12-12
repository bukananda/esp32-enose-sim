/*
 * heater_cell_test.ino - Uji Fisika Ruang Sel Sensor & Anti-Kondensasi (Arduino-ESP32)
 *
 * Pinout konsisten dengan firmware utama:
 *   - GPIO26 : PWM 10-bit @ 1 kHz MOSFET pemanas sel sensor (heater_cell)
 *   - GPIO27 : Relai daya seri 1-kanal SPDT (relay_cell) di jalur 12V -> heater_cell
 *   - GPIO4  : 1-Wire DS18B20 probe suhu sel (index 0 = ds_cell)
 *   - GPIO21/22 : I2C SHT31 ruang sel (0x45) untuk membaca T_sel & penurunan RH_sel nyata
 *   - GPIO19 : Sinyal pengaman trip panas F5 (0=AMAN, 1=TRIP >= 46 C)
 *   - GPIO32 : Tombol tekan MODE (NO ke GND, INPUT_PULLUP):
 *              HC_PID36 (target 36,5 C) -> HC_FULL100 (100% PWM) -> HC_OFF (0% / relai mati)
 */
#include <Arduino.h>
#include <Wire.h>
#include "onewire_bus.h"
#include <math.h>
#include <stdio.h>

#define PIN_HEATER_CELL   26
#define PIN_RELAY_CELL    27
#define PIN_ONEWIRE_DQ    4
#define PIN_I2C_SDA       21
#define PIN_I2C_SCL       22
#define PIN_TRIP_SAFE     19
#define PIN_BTN_MODE      32
#define ADDR_SHT31_CELL   0x45

#define PWM_FREQ_HZ       1000U
#define PWM_RES_BITS      10
#define PWM_MAX_DUTY      1023U

static onewire_bus_handle_t g_ow = nullptr;
static int      g_mode = 0;      /* 0=HC_PID36, 1=HC_FULL100, 2=HC_OFF */
static int      g_prev_btn = HIGH;
static uint32_t g_tick = 0;
static float    g_t_cell = 22.0f;
static float    g_rh_cell = 78.0f;
static float    g_duty = 0.0f;
static bool     g_trip_safe = true;
static bool     g_temp_ok = false;
static bool     g_rh_ok = false;

static float clamp01(float v) {
    if (v < 0.0f) return 0.0f;
    if (v > 1.0f) return 1.0f;
    return v;
}

static uint8_t ow_crc8(const uint8_t *data, int len) {
    uint8_t crc = 0;
    for (int i = 0; i < len; i++) {
        uint8_t inb = data[i];
        for (int b = 0; b < 8; b++) {
            uint8_t mix = (crc ^ inb) & 0x01;
            crc >>= 1;
            if (mix) crc ^= 0x8C;
            inb >>= 1;
        }
    }
    return crc;
}

static bool read_ds18b20_cell(float *out_c) {
    if (!g_ow || onewire_bus_reset(g_ow) != ESP_OK) return false;
    uint8_t sp[9];
    if (onewire_ds18b20_read_scratchpad(g_ow, 0, sp) != ESP_OK) return false;
    if (ow_crc8(sp, 8) != sp[8]) return false;
    int16_t raw = (int16_t)((uint16_t)sp[0] | ((uint16_t)sp[1] << 8));
    *out_c = (float)raw / 16.0f;
    return true;
}

static bool read_sht31_cell(float *out_t, float *out_rh) {
    Wire.beginTransmission(ADDR_SHT31_CELL);
    Wire.write(0x2C);
    Wire.write(0x06);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom((uint8_t)ADDR_SHT31_CELL, (size_t)6) != 6) return false;
    uint8_t b[6];
    for (int i = 0; i < 6; i++) b[i] = (uint8_t)Wire.read();
    uint16_t rt = (uint16_t)(((uint16_t)b[0] << 8) | b[1]);
    uint16_t rh = (uint16_t)(((uint16_t)b[3] << 8) | b[4]);
    *out_t  = -45.0f + 175.0f * ((float)rt / 65535.0f);
    *out_rh = 100.0f * ((float)rh / 65535.0f);
    return true;
}

static const char *mode_name(int m) {
    if (m == 0) return "HC_PID36";
    if (m == 1) return "HC_FULL100";
    return "HC_OFF";
}

extern "C" int fw_get_status_json(char *buf, int buf_len) {
    const char *st = g_trip_safe ? mode_name(g_mode) : "HC_F5_TRIP";
    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"HEATER_CELL\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":%s,\"rh_valid\":%s,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":%s,\"t_milk\":0,\"t_plate\":0,\"t_cell\":%.2f,"
        "\"rh_hs\":0,\"rh_cell\":%.1f,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":0,\"cell\":%.3f,\"pump\":0,\"v1\":0,\"v2\":0},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":0,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        st,
        g_mode,
        (unsigned long)g_tick,
        (unsigned long)g_tick,
        g_trip_safe ? "" : "F5_TRIP",
        g_temp_ok ? "true" : "false",
        g_rh_ok ? "true" : "false",
        g_trip_safe ? "true" : "false",
        g_t_cell,
        g_rh_cell,
        g_duty
    );
}

void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_RELAY_CELL, OUTPUT);
    pinMode(PIN_TRIP_SAFE, INPUT_PULLUP);
    pinMode(PIN_BTN_MODE, INPUT_PULLUP);

    digitalWrite(PIN_RELAY_CELL, LOW);
    ledcAttach(PIN_HEATER_CELL, PWM_FREQ_HZ, PWM_RES_BITS);
    ledcWrite(PIN_HEATER_CELL, 0);

    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 100000U);
    onewire_bus_config_t ow_cfg = { .bus_gpio_num = (gpio_num_t)PIN_ONEWIRE_DQ };
    onewire_new_bus_rmt(&ow_cfg, &g_ow);

    g_mode = 0;
    g_prev_btn = HIGH;
    g_tick = 0;
    g_duty = 0.0f;

    Serial.println("[HC] Uji Fisika Heater Cell & Anti-Kondensasi siap! Mode awal: HC_PID36 (target sel 36,5 C)");
    Serial.println("[HC] Klik kiri `psu`, `relay_cell`, `trip_f5`, atau `heater_cell` untuk ubah parameter fisik.");
}

void loop() {
    delay(1000);
    g_tick++;

    int btn = digitalRead(PIN_BTN_MODE);
    if (g_prev_btn == HIGH && btn == LOW) {
        g_mode = (g_mode + 1) % 3;
        Serial.printf("[HC] Tombol MODE ditekan -> beralih ke %s\n", mode_name(g_mode));
    }
    g_prev_btn = btn;

    float tc = g_t_cell;
    g_temp_ok = read_ds18b20_cell(&tc);
    if (g_temp_ok) g_t_cell = tc;

    float sht_t = g_t_cell, sht_rh = g_rh_cell;
    g_rh_ok = read_sht31_cell(&sht_t, &sht_rh);
    if (g_rh_ok) {
        g_rh_cell = sht_rh;
        if (!g_temp_ok) g_t_cell = sht_t;
    }

    g_trip_safe = (digitalRead(PIN_TRIP_SAFE) == LOW);

    bool relay_on = (g_trip_safe && (g_temp_ok || g_rh_ok) && g_mode != 2);
    float duty = 0.0f;
    if (relay_on) {
        if (g_mode == 0) {
            /* PID target 36,8 C, batas aman 41 C (sama dengan firmware utama) */
            if (g_t_cell < 41.0f) {
                duty = clamp01((36.8f - g_t_cell) * 0.8f);
            }
        } else if (g_mode == 1) {
            duty = 1.0f;
        }
    }
    g_duty = duty;
    digitalWrite(PIN_RELAY_CELL, relay_on ? HIGH : LOW);
    ledcWrite(PIN_HEATER_CELL, (uint32_t)lroundf(duty * (float)PWM_MAX_DUTY));
    digitalWrite(LED_BUILTIN, (duty > 0.05f) ? HIGH : LOW);

    if (!g_temp_ok && !g_rh_ok) {
        Serial.println("[HC] GALAT: Sensor suhu DS18B20 & SHT31 tidak terbaca -> relai & pemanas OFF!");
    } else if (!g_trip_safe) {
        Serial.printf("[HC] F5 TRIP AKTIF! REL=OFF | T_sel=%.2f C | RH_sel=%.1f%% -> PWM=0%%\n", g_t_cell, g_rh_cell);
    } else {
        Serial.printf("[HC] %s | REL=%s | PWM=%3.0f%% | T_sel=%5.2f C | RH_sel=%4.1f%% | SHT31=%s | F5=AMAN\n",
                      mode_name(g_mode), relay_on ? "ON " : "OFF", duty * 100.0f,
                      g_t_cell, g_rh_cell, g_rh_ok ? "OK" : "NACK");
    }
}
