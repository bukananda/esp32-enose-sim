/*
 * milk_enose.ino - Sketch Utama Firmware ESP32-WROOM-32E-N8 (E-Nose 4 Kanal Konsep C)
 * Gaya Resmi Arduino-ESP32 (berjalan di atas ESP-IDF v5.x + Datasheet WROOM-32 V2.9).
 *
 * Dapat langsung dipakai untuk:
 *   1) Simulasi web interaktif lokal (make -> libesp32_fw.so), DAN
 *   2) Upload langsung ke ESP32-WROOM-32E-N8 fisik via Arduino IDE / PlatformIO.
 *
 * Pembagian modul firmware:
 *   - board_pins.h    : Peta pin ESP32 & alamat I2C (Tabel 14-15)
 *   - sensor.h/.cpp   : F1.3, F2.1-F2.2 (Wire: ADS1115 x2, SHT31 x2, DS3231; 1-Wire DS18B20 x3; G18/G19)
 *   - actuator.h/.cpp : F1.1-F1.2, F2.3, F5.2 (ledcAttach/ledcWrite G25/G26, Pompa G27, V1/V2 G17/G23)
 *   - ui_panel.h/.cpp : F4.1 (LCD 20x4 0x27, 3 LED G13/14/16, 4 tombol G32-35)
 *   - gas_features.cpp: F3.2 (20 fitur 4 kanal + 5 kovariat)
 *   - fallback_model  : F3.3 lokal (Regresi Logistik 512 byte float32)
 *   - web_client.cpp  : F3a<=>F3b & F4a<=>F4b (HTTPClient Skema 2 pseudonim)
 *   - offline_queue   : F4.2 / DFD D1 (Antrean luring 64 catatan + CRC-16)
 *   - fsm.h/.cpp      : F3.1 / Gambar 7 (Mesin keadaan 7 state + GALAT)
 */
#include <Arduino.h>

#include "actuator.h"
#include "fsm.h"
#include "offline_queue.h"
#include "sensor.h"
#include "ui_panel.h"

#include <stdio.h>
#include <string.h>

static SensorReading g_last_reading;

void setup() {
    Serial.begin(115200);
    memset(&g_last_reading, 0, sizeof(g_last_reading));

    sensor_init();
    actuator_init();
    ui_panel_init();
    offline_queue_init();
    fsm_init();

    Serial.println("[MAIN] ESP32-WROOM-32E-N8 (Konsep C 4 Kanal, Arduino-ESP32) selesai boot dan siap operasi");
}

void loop() {
    delay(1000);
    sensor_read_all(&g_last_reading);
    UiButtonEvent btn = ui_panel_poll_buttons();
    actuator_tick_1s();
    fsm_step_1s(&g_last_reading, btn);
}

/* Ekspor ringkasan status terpadu ke JSON (dipakai simulator lokal & diagnostik serial) */
extern "C" int fw_get_status_json(char *buf, int buf_len) {
    const FsmStatus *fs = fsm_get_status();
    const ActuatorState *ac = actuator_get_state();
    const UiPanelState *ui = ui_panel_get_state();
    OfflineQueueStats qs = offline_queue_stats();
    static const char *CLS[3] = {"BAIK", "MARJINAL", "BURUK"};

    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32E-N8\",\"api\":\"Arduino-ESP32\",\"state_id\":%d,\"state\":\"%s\",\"sub_phase\":%d,"
        "\"phase_elapsed_s\":%d,\"cycle_elapsed_s\":%d,\"farmer_code\":\"%s\",\"sample_id\":\"%s\","
        "\"fault_reason\":\"%s\",\"last_class\":%d,\"last_class_name\":\"%s\","
        "\"last_source\":\"%s\",\"last_model_ver\":\"%s\","
        "\"probs\":[%.4f,%.4f,%.4f],\"purge_dev_pct\":%.2f,"
        "\"sensor\":{\"gas_valid\":%s,\"temp_valid\":%s,\"rh_valid\":%s,\"rtc_valid\":%s,"
        "\"lid_safe\":%s,\"trip_safe\":%s,\"t_milk\":%.2f,\"t_plate\":%.2f,\"t_cell\":%.2f,"
        "\"rh_hs\":%.1f,\"rh_cell\":%.1f,\"rs\":[%.2f,%.2f,%.2f,%.2f]},"
        "\"actuator\":{\"plate\":%.2f,\"cell\":%.2f,\"pump\":%d,\"v1\":%d,\"v2\":%d},"
        "\"ui\":{\"lcd_ok\":%s,\"led_g\":%d,\"led_y\":%d,\"led_r\":%d,"
        "\"lcd\":[\"%s\",\"%s\",\"%s\",\"%s\"]},"
        "\"queue\":{\"pending\":%d,\"cap\":%d,\"pushed\":%d,\"acked\":%d,\"crc_err\":%d}}",
        (int)fs->state, fsm_state_name(fs->state), fs->sub_phase,
        fs->phase_elapsed_s, fs->cycle_elapsed_s, fs->farmer_code, fs->sample_id,
        fs->fault_reason, fs->last_class,
        (fs->last_class >= 0 && fs->last_class <= 2) ? CLS[fs->last_class] : "-",
        fs->last_source, fs->last_model_ver,
        fs->last_probs[0], fs->last_probs[1], fs->last_probs[2], fs->last_purge_dev_pct,
        g_last_reading.gas_valid ? "true" : "false",
        g_last_reading.temp_valid ? "true" : "false",
        g_last_reading.rh_valid ? "true" : "false",
        g_last_reading.rtc_valid ? "true" : "false",
        g_last_reading.lid_safe ? "true" : "false",
        g_last_reading.trip_safe ? "true" : "false",
        g_last_reading.t_milk_c, g_last_reading.t_plate_c, g_last_reading.t_cell_c,
        g_last_reading.rh_headspace_pct, g_last_reading.rh_cell_pct,
        g_last_reading.rs_kohm[0], g_last_reading.rs_kohm[1], g_last_reading.rs_kohm[2], g_last_reading.rs_kohm[3],
        ac->plate_duty, ac->cell_duty, ac->pump, ac->v1, ac->v2,
        ui->lcd_connected ? "true" : "false", ui->led_green, ui->led_yellow, ui->led_red,
        ui->lcd[0], ui->lcd[1], ui->lcd[2], ui->lcd[3],
        qs.pending, qs.capacity, qs.total_pushed, qs.total_acked, qs.crc_errors
    );
}
