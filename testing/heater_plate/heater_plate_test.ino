/*
 * heater_plate_test.ino - Uji Fisika Pelat Pemanas -> Cawan Susu (Arduino-ESP32)
 *
 * Pinout konsisten dengan firmware utama:
 *   - GPIO25 : PWM 10-bit @ 1 kHz MOSFET pelat pemanas (heater_plate)
 *   - GPIO4  : 1-Wire 2x DS18B20 (index 0 = suhu susu, index 1 = suhu pelat)
 *   - GPIO19 : Sinyal pengaman trip panas F5 (0=AMAN, 1=TRIP >= 46 C)
 *   - GPIO32 : Tombol tekan MODE (NO ke GND, INPUT_PULLUP) untuk ganti mode uji:
 *              PID_30C -> FULL_100% -> OFF_COOL
 *
 * Klik kiri komponen `heater_plate` di kanvas untuk mengubah tegangan (V), resistansi (Ohm),
 * batas arus (A), luas permukaan (cm^2), ketebalan Al, koefisien kontak U, efisiensi, & volume susu!
 */
#include <Arduino.h>
#include "onewire_bus.h"
#include <math.h>
#include <stdio.h>

#define PIN_HEATER_PLATE  25
#define PIN_RELAY_HEATER  26
#define PIN_ONEWIRE_DQ    4
#define PIN_TRIP_SAFE     19
#define PIN_BTN_MODE      32

#define PWM_FREQ_HZ       1000U
#define PWM_RES_BITS      10
#define PWM_MAX_DUTY      1023U

static onewire_bus_handle_t g_ow = nullptr;
static int      g_mode = 0;      /* 0=PID_30C, 1=FULL_100%, 2=OFF_COOL */
static int      g_prev_btn = HIGH;
static uint32_t g_tick = 0;
static float    g_t_milk = 22.0f;
static float    g_t_plate = 24.0f;
static float    g_prev_t_milk = 22.0f;
static float    g_duty = 0.0f;
static bool     g_trip_safe = true;
static bool     g_temp_ok = false;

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

static bool read_ds18b20(int idx, float *out_c) {
    if (!g_ow || onewire_bus_reset(g_ow) != ESP_OK) return false;
    uint8_t sp[9];
    if (onewire_ds18b20_read_scratchpad(g_ow, idx, sp) != ESP_OK) return false;
    if (ow_crc8(sp, 8) != sp[8]) return false;
    int16_t raw = (int16_t)((uint16_t)sp[0] | ((uint16_t)sp[1] << 8));
    *out_c = (float)raw / 16.0f;
    return true;
}

static const char *mode_name(int m) {
    if (m == 0) return "HP_PID30";
    if (m == 1) return "HP_FULL100";
    return "HP_OFF";
}

extern "C" int fw_get_status_json(char *buf, int buf_len) {
    const char *st = g_trip_safe ? mode_name(g_mode) : "HP_F5_TRIP";
    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"HEATER\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":%s,\"rh_valid\":false,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":%s,\"t_milk\":%.2f,\"t_plate\":%.2f,\"t_cell\":0,"
        "\"rh_hs\":0,\"rh_cell\":0,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":%.3f,\"cell\":0,\"pump\":0,\"v1\":0,\"v2\":0},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":0,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        st,
        g_mode,
        (unsigned long)g_tick,
        (unsigned long)g_tick,
        g_trip_safe ? "" : "F5_TRIP",
        g_temp_ok ? "true" : "false",
        g_trip_safe ? "true" : "false",
        g_t_milk,
        g_t_plate,
        g_duty
    );
}

void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_RELAY_HEATER, OUTPUT);
    pinMode(PIN_TRIP_SAFE, INPUT_PULLUP);
    pinMode(PIN_BTN_MODE, INPUT_PULLUP);

    digitalWrite(PIN_RELAY_HEATER, LOW);
    ledcAttach(PIN_HEATER_PLATE, PWM_FREQ_HZ, PWM_RES_BITS);
    ledcWrite(PIN_HEATER_PLATE, 0);

    onewire_bus_config_t ow_cfg = { .bus_gpio_num = (gpio_num_t)PIN_ONEWIRE_DQ };
    onewire_new_bus_rmt(&ow_cfg, &g_ow);

    g_mode = 0;
    g_prev_btn = HIGH;
    g_tick = 0;
    g_duty = 0.0f;

    Serial.println("[HP] Uji Fisika Heater Plate -> Susu siap! Mode awal: PID_30C (target susu 30 C)");
    Serial.println("[HP] Klik kiri komponen `heater_plate` untuk ubah V / R / Imax / Luas / Volume Susu.");
    Serial.println("[HP] Klik tombol biru MODE di kanvas (atau ketik 'mode') untuk ganti: PID30 -> FULL100% -> OFF.");
}

void loop() {
    delay(1000);
    g_tick++;

    /* Deteksi tombol MODE pada GPIO32 (falling edge HIGH -> LOW) */
    int btn = digitalRead(PIN_BTN_MODE);
    if (g_prev_btn == HIGH && btn == LOW) {
        g_mode = (g_mode + 1) % 3;
        Serial.printf("[HP] Tombol MODE ditekan -> beralih ke %s\n", mode_name(g_mode));
    }
    g_prev_btn = btn;

    /* Baca sensor suhu DS18B20 & relai trip F5 */
    float tm = g_t_milk, tp = g_t_plate;
    bool ok_m = read_ds18b20(0, &tm);
    bool ok_p = read_ds18b20(1, &tp);
    g_temp_ok = ok_m && ok_p;
    if (ok_m) g_t_milk = tm;
    if (ok_p) g_t_plate = tp;

    g_trip_safe = (digitalRead(PIN_TRIP_SAFE) == LOW);

    /* Hitung PWM duty & kendali relai daya seri sesuai mode & pengaman */
    bool relay_on = (g_trip_safe && g_temp_ok && g_mode != 2);
    float duty = 0.0f;
    if (relay_on) {
        if (g_mode == 0) {
            /* PID_30C: batas pelat 42 C, panaskan susu sampai ~30 C */
            if (g_t_plate < 42.0f) {
                duty = (g_t_milk < 28.8f) ? 1.0f : clamp01((30.2f - g_t_milk) * 1.1f);
            }
        } else if (g_mode == 1) {
            /* FULL_100%: daya penuh untuk uji Hukum Ohm / batas arus / trip F5 46 C */
            duty = 1.0f;
        }
    }
    g_duty = duty;
    digitalWrite(PIN_RELAY_HEATER, relay_on ? HIGH : LOW);
    ledcWrite(PIN_HEATER_PLATE, (uint32_t)lroundf(duty * (float)PWM_MAX_DUTY));
    digitalWrite(LED_BUILTIN, (duty > 0.05f) ? HIGH : LOW);

    float rate = g_t_milk - g_prev_t_milk;
    g_prev_t_milk = g_t_milk;

    if (!g_temp_ok) {
        Serial.println("[HP] GALAT: Probe DS18B20 (GPIO4) tidak terbaca -> relai & pemanas dimatikan!");
    } else if (!g_trip_safe) {
        Serial.printf("[HP] F5 TRIP AKTIF! REL=OFF | T_pelat=%.2f C | T_susu=%.2f C -> PWM=0%%\n", g_t_plate, g_t_milk);
    } else {
        Serial.printf("[HP] %s | REL=%s | PWM=%3.0f%% | T_pelat=%5.2f C | T_susu=%5.2f C (%+.2f C/s) | F5=AMAN\n",
                      mode_name(g_mode), relay_on ? "ON " : "OFF", duty * 100.0f, g_t_plate, g_t_milk, rate);
    }
}
