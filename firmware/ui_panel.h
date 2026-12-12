/*
 * ui_panel.h - Driver Panel Lokal E-Nose Gaya Arduino-ESP32 (LCD I2C 0x27, 3 LED, 4 Tombol)
 */
#ifndef UI_PANEL_H
#define UI_PANEL_H

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    UI_BTN_NONE = 0,
    UI_BTN_START = 1,
    UI_BTN_BACK = 2,
    UI_BTN_UP = 3,
    UI_BTN_DOWN = 4
} UiButtonEvent;

typedef enum {
    UI_LED_OFF = -1,
    UI_LED_GREEN = 0,  /* Baik */
    UI_LED_YELLOW = 1, /* Marjinal */
    UI_LED_RED = 2     /* Buruk */
} UiLedClass;

typedef struct {
    char lcd[4][21];
    int  led_green;
    int  led_yellow;
    int  led_red;
    bool lcd_connected;
} UiPanelState;

void ui_panel_init(void);
void ui_panel_set_led(UiLedClass cls);
void ui_panel_lcd_line(int row, const char *text);
void ui_panel_lcd_screen(const char *l0, const char *l1, const char *l2, const char *l3);
UiButtonEvent ui_panel_poll_buttons(void);
const UiPanelState *ui_panel_get_state(void);

#endif /* UI_PANEL_H */
