/*
 * arduino_main.cpp - Titik Masuk Arduino-ESP32 (setup/loop, Serial, Wire, LEDC) di atas ESP-IDF
 */
#include "Arduino.h"
#include "SPI.h"
#include "Wire.h"

HardwareSerialSim Serial;
TwoWire Wire;
SPIClass SPI(VSPI);

/* Peta pin -> kanal LEDC untuk API resmi arduino-esp32 v3.x (ledcAttach / ledcWrite) */
static int g_ledc_pin_ch[40];
static int g_ledc_next_ch = 0;

static void reset_ledc_map(void) {
    for (int i = 0; i < 40; i++) g_ledc_pin_ch[i] = -1;
    g_ledc_next_ch = 0;
}

bool ledcAttach(uint8_t pin, uint32_t freq, uint8_t resolution) {
    if (pin >= 40 || g_ledc_next_ch >= LEDC_CHANNEL_MAX) return false;
    int ch = g_ledc_pin_ch[pin];
    if (ch < 0) ch = g_ledc_next_ch++;

    ledc_timer_config_t tc = {};
    tc.speed_mode = LEDC_LOW_SPEED_MODE;
    tc.duty_resolution = (ledc_timer_bit_t)resolution;
    tc.timer_num = LEDC_TIMER_0;
    tc.freq_hz = freq;
    tc.clk_cfg = LEDC_AUTO_CLK;
    if (ledc_timer_config(&tc) != ESP_OK) return false;

    ledc_channel_config_t cc = {};
    cc.gpio_num = (int)pin;
    cc.speed_mode = LEDC_LOW_SPEED_MODE;
    cc.channel = (ledc_channel_t)ch;
    cc.intr_type = LEDC_INTR_DISABLE;
    cc.timer_sel = LEDC_TIMER_0;
    cc.duty = 0;
    cc.hpoint = 0;
    if (ledc_channel_config(&cc) != ESP_OK) return false;

    g_ledc_pin_ch[pin] = ch;
    return true;
}

bool ledcWrite(uint8_t pin, uint32_t duty) {
    if (pin >= 40) return false;
    int ch = g_ledc_pin_ch[pin];
    if (ch < 0) return false;
    ledc_set_duty(LEDC_LOW_SPEED_MODE, (ledc_channel_t)ch, duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, (ledc_channel_t)ch);
    return true;
}

extern "C" void fw_serial_feed(const char *data) {
    Serial.feed_rx_(data);
}

extern "C" void app_main(void) {
    reset_ledc_map();
    setup();
    while (1) {
        unsigned long t_before = millis();
        loop();
        /* Jika loop() tidak memanggil delay(), serahkan kendali tiap 1 siklus agar tidak hang */
        if (millis() == t_before) {
            delay(1000);
        }
    }
}
