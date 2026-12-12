/*
 * ui_panel.cpp - Driver LCD 20x4 (Wire 0x27), 3 LED Eksklusif & 4 Tombol (Arduino-ESP32)
 */
#include "ui_panel.h"
#include "board_pins.h"

#include <Arduino.h>
#include <Wire.h>
#include <stdio.h>
#include <string.h>

static UiPanelState g_ui;
static int g_prev_btn[4] = {1, 1, 1, 1}; /* Aktif rendah -> 1 = dilepas, 0 = ditekan */

void ui_panel_init(void) {
    memset(&g_ui, 0, sizeof(g_ui));
    for (int i = 0; i < 4; i++) {
        g_prev_btn[i] = 1;
        snprintf(g_ui.lcd[i], 21, "%-20s", "");
    }

    pinMode(PIN_LED_GREEN, OUTPUT);
    pinMode(PIN_LED_YELLOW, OUTPUT);
    pinMode(PIN_LED_RED, OUTPUT);
    ui_panel_set_led(UI_LED_OFF);

    /* 4 tombol fisik IP65 memakai pull-up eksternal 10 kOhm (G34/G35 input-only -> INPUT) */
    pinMode(PIN_BTN_START, INPUT);
    pinMode(PIN_BTN_BACK, INPUT);
    pinMode(PIN_BTN_UP, INPUT);
    pinMode(PIN_BTN_DOWN, INPUT);

    Wire.beginTransmission(ADDR_LCD_PCF8574);
    Wire.write(0xFE);
    Wire.write(0x01);
    g_ui.lcd_connected = (Wire.endTransmission(true) == 0);
    Serial.printf("[UI] Inisialisasi LED (G13/14/16), Tombol (G32-35), LCD 0x27 (%s)\n",
                  g_ui.lcd_connected ? "TERHUBUNG" : "NACK");
}

void ui_panel_set_led(UiLedClass cls) {
    g_ui.led_green  = (cls == UI_LED_GREEN)  ? 1 : 0;
    g_ui.led_yellow = (cls == UI_LED_YELLOW) ? 1 : 0;
    g_ui.led_red    = (cls == UI_LED_RED)    ? 1 : 0;
    digitalWrite(PIN_LED_GREEN,  g_ui.led_green  ? HIGH : LOW);
    digitalWrite(PIN_LED_YELLOW, g_ui.led_yellow ? HIGH : LOW);
    digitalWrite(PIN_LED_RED,    g_ui.led_red    ? HIGH : LOW);
}

void ui_panel_lcd_line(int row, const char *text) {
    if (row < 0 || row >= 4) return;
    snprintf(g_ui.lcd[row], 21, "%-20.20s", text ? text : "");

    Wire.beginTransmission(ADDR_LCD_PCF8574);
    Wire.write((uint8_t)(0x80U | (uint8_t)row));
    Wire.write((const uint8_t *)g_ui.lcd[row], 20);
    g_ui.lcd_connected = (Wire.endTransmission(true) == 0);
}

void ui_panel_lcd_screen(const char *l0, const char *l1, const char *l2, const char *l3) {
    ui_panel_lcd_line(0, l0);
    ui_panel_lcd_line(1, l1);
    ui_panel_lcd_line(2, l2);
    ui_panel_lcd_line(3, l3);
}

UiButtonEvent ui_panel_poll_buttons(void) {
    const uint8_t pins[4] = {PIN_BTN_START, PIN_BTN_BACK, PIN_BTN_UP, PIN_BTN_DOWN};
    const UiButtonEvent evs[4] = {UI_BTN_START, UI_BTN_BACK, UI_BTN_UP, UI_BTN_DOWN};
    UiButtonEvent fired = UI_BTN_NONE;

    for (int i = 0; i < 4; i++) {
        int lv = digitalRead(pins[i]);
        if (g_prev_btn[i] == 1 && lv == 0 && fired == UI_BTN_NONE) {
            fired = evs[i];
        }
        g_prev_btn[i] = lv;
    }
    return fired;
}

const UiPanelState *ui_panel_get_state(void) {
    return &g_ui;
}
