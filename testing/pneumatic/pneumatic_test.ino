/*
 * pneumatic_test.ino - Uji Sistem Pneumatik (Pompa Diafragma 12V + Katup Solenoid V1/V2 + MQ-135)
 *
 * Menggunakan 100% sintaks resmi Arduino-ESP32 (<Arduino.h>, <Wire.h>) dengan pinout konsisten
 * terhadap firmware utama:
 *   - GPIO26 : Relai daya seri 1-kanal SPDT (relay_pneu) pada bus 12V pneumatik
 *   - GPIO27 : Pompa udara diafragma 12V (pump)
 *   - GPIO14 : Katup solenoid V1 udara bersih / bilas (valve_v1, NC)
 *   - GPIO12 : Katup solenoid V2 gas headspace sampel susu (valve_v2, NC)
 *   - GPIO21/22 : I2C ADS1115 (0x48) membaca tegangan AOUT sensor gas MQ-135 (A0)
 *   - GPIO32 : Tombol fisik MODE (NO ke GND, INPUT_PULLUP) untuk siklus mode uji:
 *              PNEU_SAMPLE (Pompa + V2) -> PNEU_PURGE (Pompa + V1) ->
 *              PNEU_DEADHEAD (Pompa + V1/V2 TUTUP) -> PNEU_OFF (Semua MATI)
 *
 * Klik kiri `pump`, `valve_v1`, `valve_v2`, `relay_pneu`, atau `psu` di kanvas untuk mengubah
 * parameter fisik (debit maks, tekanan maks, orifis, daya koil, NC/NO, tegangan PSU)!
 */
#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <stdio.h>

#define PIN_RELAY_PNEU    26
#define PIN_PUMP          27
#define PIN_VALVE_V1      14
#define PIN_VALVE_V2      12
#define PIN_I2C_SDA       21
#define PIN_I2C_SCL       22
#define PIN_BTN_MODE      32
#define ADDR_ADS1115_1    0x48

static int      g_mode = 0;       /* 0=SAMPLE(V2), 1=PURGE(V1), 2=DEADHEAD, 3=OFF */
static int      g_prev_btn = HIGH;
static uint32_t g_tick = 0;
static float    g_mq135_v = 0.0f;
static float    g_mq135_rs = 40.0f;
static bool     g_adc_ok = false;
static bool     g_pump_on = false;
static bool     g_v1_on = false;
static bool     g_v2_on = false;
static bool     g_relay_on = false;

static bool read_ads1115_ch0(float *out_v) {
    /* Konfigurasi ADS1115 single-ended AIN0, PGA +/-4.096V, 128 SPS */
    uint16_t cfg = 0xC383;
    Wire.beginTransmission(ADDR_ADS1115_1);
    Wire.write(0x01);
    Wire.write((uint8_t)(cfg >> 8));
    Wire.write((uint8_t)(cfg & 0xFF));
    if (Wire.endTransmission(true) != 0) return false;

    Wire.beginTransmission(ADDR_ADS1115_1);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom((uint8_t)ADDR_ADS1115_1, (size_t)2) != 2) return false;

    uint8_t hi = (uint8_t)Wire.read();
    uint8_t lo = (uint8_t)Wire.read();
    int16_t raw = (int16_t)(((uint16_t)hi << 8) | lo);
    *out_v = ((float)raw * 4.096f) / 32768.0f;
    return true;
}

static const char *mode_name(int m) {
    if (m == 0) return "PNEU_SAMPLE";
    if (m == 1) return "PNEU_PURGE";
    if (m == 2) return "PNEU_DEADHEAD";
    return "PNEU_OFF";
}

extern "C" int fw_get_status_json(char *buf, int buf_len) {
    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"PNEUMATIC\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"sensor\":{\"gas_valid\":%s,\"temp_valid\":false,\"rh_valid\":false,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":true,\"t_milk\":0,\"t_plate\":0,\"t_cell\":0,"
        "\"rh_hs\":0,\"rh_cell\":0,\"rs\":[%.2f,0,0,0]},"
        "\"actuator\":{\"plate\":0,\"cell\":0,\"pump\":%d,\"v1\":%d,\"v2\":%d},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":0,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        mode_name(g_mode),
        g_mode,
        (unsigned long)g_tick,
        (unsigned long)g_tick,
        g_adc_ok ? "true" : "false",
        g_mq135_rs,
        g_pump_on ? 1 : 0,
        g_v1_on ? 1 : 0,
        g_v2_on ? 1 : 0
    );
}

void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_RELAY_PNEU, OUTPUT);
    pinMode(PIN_PUMP, OUTPUT);
    pinMode(PIN_VALVE_V1, OUTPUT);
    pinMode(PIN_VALVE_V2, OUTPUT);
    pinMode(PIN_BTN_MODE, INPUT_PULLUP);

    digitalWrite(PIN_RELAY_PNEU, LOW);
    digitalWrite(PIN_PUMP, LOW);
    digitalWrite(PIN_VALVE_V1, LOW);
    digitalWrite(PIN_VALVE_V2, LOW);
    digitalWrite(LED_BUILTIN, LOW);

    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 100000);

    g_mode = 0;
    g_prev_btn = HIGH;
    g_tick = 0;
    g_mq135_v = 0.0f;
    g_mq135_rs = 40.0f;
    g_adc_ok = false;

    Serial.println("[PNEU] Uji Pneumatik (Pompa Diafragma 12V + Solenoid V1/V2 + MQ-135) siap!");
    Serial.println("[PNEU] Mode awal: PNEU_SAMPLE (Pompa ON + V2 Gas Sampel BUKA -> hisap headspace susu).");
    Serial.println("[PNEU] Klik tombol biru MODE (atau ketik 'mode') untuk siklus: SAMPLE -> PURGE -> DEADHEAD -> OFF.");
    Serial.println("[PNEU] Klik kiri `pump` / `valve_v1` / `valve_v2` / `psu` di kanvas untuk atur parameter fisiknya.");
}

void loop() {
    delay(1000);
    g_tick++;

    int btn = digitalRead(PIN_BTN_MODE);
    if (g_prev_btn == HIGH && btn == LOW) {
        g_mode = (g_mode + 1) % 4;
        Serial.printf("[PNEU] Tombol MODE ditekan -> beralih ke %s\n", mode_name(g_mode));
    }
    g_prev_btn = btn;

    /* Atur relai 12V, pompa, dan katup solenoid V1/V2 sesuai mode */
    if (g_mode == 0) {
        /* SAMPLING: hisap gas headspace susu lewat V2 */
        g_relay_on = true;
        g_pump_on  = true;
        g_v1_on    = false;
        g_v2_on    = true;
    } else if (g_mode == 1) {
        /* PURGE / BILAS: bilas ruang sel dengan udara bersih lewat V1 */
        g_relay_on = true;
        g_pump_on  = true;
        g_v1_on    = true;
        g_v2_on    = false;
    } else if (g_mode == 2) {
        /* DEAD-HEAD: uji saluran buntu (pompa ON tapi V1 & V2 tertutup!) */
        g_relay_on = true;
        g_pump_on  = true;
        g_v1_on    = false;
        g_v2_on    = false;
    } else {
        /* OFF: semua aktuator pneumatik & relai dimatikan */
        g_relay_on = false;
        g_pump_on  = false;
        g_v1_on    = false;
        g_v2_on    = false;
    }

    digitalWrite(PIN_RELAY_PNEU, g_relay_on ? HIGH : LOW);
    digitalWrite(PIN_PUMP, g_pump_on ? HIGH : LOW);
    digitalWrite(PIN_VALVE_V1, g_v1_on ? HIGH : LOW);
    digitalWrite(PIN_VALVE_V2, g_v2_on ? HIGH : LOW);
    digitalWrite(LED_BUILTIN, g_pump_on ? HIGH : LOW);

    float v_out = 0.0f;
    g_adc_ok = read_ads1115_ch0(&v_out);
    if (g_adc_ok) {
        g_mq135_v = v_out;
        /* RL = 7.87 kOhm, Vc = 5.0 V -> Rs = RL * (5 - Vout) / Vout */
        if (v_out > 0.05f && v_out < 4.95f) {
            g_mq135_rs = 7.87f * (5.0f - v_out) / v_out;
        }
    }

    Serial.printf("[PNEU] %-13s | REL=%s | POMPA=%s | V1(BERSIH)=%s | V2(GAS)=%s | MQ135=%.2fV (Rs=%.1fk)\n",
                  mode_name(g_mode),
                  g_relay_on ? "ON " : "OFF",
                  g_pump_on ? "ON " : "OFF",
                  g_v1_on ? "BUKA " : "TUTUP",
                  g_v2_on ? "BUKA " : "TUTUP",
                  g_mq135_v,
                  g_mq135_rs);
}
