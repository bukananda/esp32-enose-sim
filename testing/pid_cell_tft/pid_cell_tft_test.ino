/*
 * pid_cell_tft_test.ino - Uji Kontroler PID Ruang Sel Sensor (Heater Cell) + TFT ST7796S
 *
 * Menggunakan 100% sintaks resmi Arduino-ESP32 (<Arduino.h>, <Wire.h>, <SPI.h>, "onewire_bus.h")
 * dengan kontroler PID diskret (anti-windup & derivative-on-measurement), sensor kelembapan
 * anti-kondensasi SHT31 (I2C 0x45), probe suhu DS18B20 (1-Wire GPIO4), serta dashboard
 * grafik tren real-time (T_sel + RH_sel + Target) pada layar TFT 4.0" ST7796S (480x320 RGB565).
 *
 * Koneksi Pin (ESP32-WROOM-32E-N8):
 *   - TFT ST7796S (4-Line VSPI):
 *       SCK=GPIO18, MISO=GPIO19 (RDID4=0x7796), MOSI=GPIO23, CS=GPIO5,
 *       RST=GPIO17, DC=GPIO16, LED=GPIO15, VCC=3V3, GND=GND
 *   - Heater Cell & Relai Seri:
 *       PWM=GPIO26 (LEDC 10-bit @ 1 kHz), RELAI_IN=GPIO27 (COM-NO seri dari PSU 12V)
 *   - Sensor Ruang Sel:
 *       SHT31 (0x45, ADDR=3V3): SDA=GPIO21, SCL=GPIO22 (baca T_sel & RH_sel)
 *       DS18B20 (1-Wire):       DQ=GPIO4 (index 0 = ds_cell)
 *   - Pengaman & Tombol:
 *       TRIP_F5=GPIO33 (aktif rendah = AMAN), Tombol PID ON/OFF=GPIO32 (INPUT_PULLUP)
 *
 * Perintah Serial (UART0 115200 baud):
 *   SET <suhu_C>           -> ubah target suhu ruang sel (25.0 - 55.0 C)
 *   PID <kp> <ki> <kd>     -> ubah konstanta PID
 *   PMAX <suhu_C>          -> ubah batas pengaman suhu sel (38.0 - 65.0 C)
 *   RUN <1|0>              -> aktifkan / matikan kontroler PID
 */
#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include "onewire_bus.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

/* ==================== Pemetaan Pin ==================== */
#define PIN_TFT_SCK       18
#define PIN_TFT_MISO      19
#define PIN_TFT_MOSI      23
#define PIN_TFT_CS        5
#define PIN_TFT_RST       17
#define PIN_TFT_DC        16
#define PIN_TFT_LED       15

#define PIN_HEATER_CELL   26
#define PIN_RELAY_CELL    27
#define PIN_ONEWIRE_DQ    4
#define PIN_I2C_SDA       21
#define PIN_I2C_SCL       22
#define PIN_TRIP_SAFE     33
#define PIN_BTN_PID       32
#define ADDR_SHT31_CELL   0x45

#define PWM_FREQ_HZ       1000U
#define PWM_RES_BITS      10
#define PWM_MAX_DUTY      1023U

#define TFT_W             480
#define TFT_H             320

/* Warna RGB565 (MADCTL=0x20 RGB) */
#define C_BG              0x08A3  /* #0F172A */
#define C_CARD            0x18E5  /* #1E293B */
#define C_BORDER          0x31C9  /* #334155 */
#define C_GRID            0x2126  /* #222B3A */
#define C_WHITE           0xFFFF
#define C_MUTED           0x94B2
#define C_CYAN            0x3E7F  /* Kurva Suhu Sel */
#define C_GREEN           0x262B  /* Status Stabil / ON */
#define C_YELLOW          0xFE60  /* Target Setpoint */
#define C_MAGENTA         0xE2BF  /* Kurva RH Sel (%) */
#define C_ORANGE          0xFD20
#define C_RED             0xF9A6  /* Peringatan / Trip F5 */
#define C_BLUE            0x3B9F
#define C_DARKBAR         0x10A4

/* ==================== State Kontroler PID & Grafik ==================== */
static onewire_bus_handle_t g_ow = nullptr;
static uint16_t g_rdid4 = 0;

static bool     g_pid_enabled = true;
static float    g_setpoint = 36.0f;
static float    g_kp = 18.0f;
static float    g_ki = 0.45f;
static float    g_kd = 35.0f;
static float    g_t_cell_max = 55.0f;

static float    g_t_cell = 22.0f;
static float    g_rh_cell = 78.0f;
static float    g_prev_t_cell = 22.0f;
static float    g_integral = 0.0f;
static float    g_term_p = 0.0f;
static float    g_term_i = 0.0f;
static float    g_term_d = 0.0f;
static float    g_error = 14.0f;
static float    g_duty = 0.0f;
static bool     g_relay_on = false;
static bool     g_trip_safe = true;
static bool     g_temp_ok = true;
static bool     g_rh_ok = true;
static bool     g_stable = false;
static int      g_prev_btn = HIGH;
static uint32_t g_tick = 0;

/* Riwayat grafik tren (112 titik terakhir) */
#define HIST_LEN 112
static float    g_hist_cell[HIST_LEN];
static float    g_hist_rh[HIST_LEN];
static float    g_hist_sp[HIST_LEN];
static float    g_hist_pwm[HIST_LEN];
static int      g_hist_count = 0;

/* Framebuffer plot grafik (224 x 180 px = 80 KB, 1 kali SPI transfer) */
#define CHART_X  240
#define CHART_Y  64
#define CHART_W  224
#define CHART_H  180
static uint8_t  g_chart_buf[CHART_W * CHART_H * 2];

static float clampf(float v, float lo, float hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

/* ==================== Font Bitmap 5x7 Ringkas ==================== */
static void get_glyph_5x7(char c, uint8_t cols[5]) {
    if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
    static const uint8_t SPACE[5] = {0, 0, 0, 0, 0};
    memcpy(cols, SPACE, 5);
    switch (c) {
        case '0': { const uint8_t g[5]={0x3E,0x51,0x49,0x45,0x3E}; memcpy(cols,g,5); break; }
        case '1': { const uint8_t g[5]={0x00,0x42,0x7F,0x40,0x00}; memcpy(cols,g,5); break; }
        case '2': { const uint8_t g[5]={0x42,0x61,0x51,0x49,0x46}; memcpy(cols,g,5); break; }
        case '3': { const uint8_t g[5]={0x21,0x41,0x45,0x4B,0x31}; memcpy(cols,g,5); break; }
        case '4': { const uint8_t g[5]={0x18,0x14,0x12,0x7F,0x10}; memcpy(cols,g,5); break; }
        case '5': { const uint8_t g[5]={0x27,0x45,0x45,0x45,0x39}; memcpy(cols,g,5); break; }
        case '6': { const uint8_t g[5]={0x3C,0x4A,0x49,0x49,0x30}; memcpy(cols,g,5); break; }
        case '7': { const uint8_t g[5]={0x01,0x71,0x09,0x05,0x03}; memcpy(cols,g,5); break; }
        case '8': { const uint8_t g[5]={0x36,0x49,0x49,0x49,0x36}; memcpy(cols,g,5); break; }
        case '9': { const uint8_t g[5]={0x06,0x49,0x49,0x29,0x1E}; memcpy(cols,g,5); break; }
        case 'A': { const uint8_t g[5]={0x7E,0x11,0x11,0x11,0x7E}; memcpy(cols,g,5); break; }
        case 'B': { const uint8_t g[5]={0x7F,0x49,0x49,0x49,0x36}; memcpy(cols,g,5); break; }
        case 'C': { const uint8_t g[5]={0x3E,0x41,0x41,0x41,0x22}; memcpy(cols,g,5); break; }
        case 'D': { const uint8_t g[5]={0x7F,0x41,0x41,0x22,0x1C}; memcpy(cols,g,5); break; }
        case 'E': { const uint8_t g[5]={0x7F,0x49,0x49,0x49,0x41}; memcpy(cols,g,5); break; }
        case 'F': { const uint8_t g[5]={0x7F,0x09,0x09,0x09,0x01}; memcpy(cols,g,5); break; }
        case 'G': { const uint8_t g[5]={0x3E,0x41,0x49,0x49,0x7A}; memcpy(cols,g,5); break; }
        case 'H': { const uint8_t g[5]={0x7F,0x08,0x08,0x08,0x7F}; memcpy(cols,g,5); break; }
        case 'I': { const uint8_t g[5]={0x00,0x41,0x7F,0x41,0x00}; memcpy(cols,g,5); break; }
        case 'J': { const uint8_t g[5]={0x20,0x40,0x41,0x3F,0x01}; memcpy(cols,g,5); break; }
        case 'K': { const uint8_t g[5]={0x7F,0x08,0x14,0x22,0x41}; memcpy(cols,g,5); break; }
        case 'L': { const uint8_t g[5]={0x7F,0x40,0x40,0x40,0x40}; memcpy(cols,g,5); break; }
        case 'M': { const uint8_t g[5]={0x7F,0x02,0x0C,0x02,0x7F}; memcpy(cols,g,5); break; }
        case 'N': { const uint8_t g[5]={0x7F,0x04,0x08,0x10,0x7F}; memcpy(cols,g,5); break; }
        case 'O': { const uint8_t g[5]={0x3E,0x41,0x41,0x41,0x3E}; memcpy(cols,g,5); break; }
        case 'P': { const uint8_t g[5]={0x7F,0x09,0x09,0x09,0x06}; memcpy(cols,g,5); break; }
        case 'Q': { const uint8_t g[5]={0x3E,0x41,0x51,0x21,0x5E}; memcpy(cols,g,5); break; }
        case 'R': { const uint8_t g[5]={0x7F,0x09,0x19,0x29,0x46}; memcpy(cols,g,5); break; }
        case 'S': { const uint8_t g[5]={0x46,0x49,0x49,0x49,0x31}; memcpy(cols,g,5); break; }
        case 'T': { const uint8_t g[5]={0x01,0x01,0x7F,0x01,0x01}; memcpy(cols,g,5); break; }
        case 'U': { const uint8_t g[5]={0x3F,0x40,0x40,0x40,0x3F}; memcpy(cols,g,5); break; }
        case 'V': { const uint8_t g[5]={0x1F,0x20,0x40,0x20,0x1F}; memcpy(cols,g,5); break; }
        case 'W': { const uint8_t g[5]={0x3F,0x40,0x38,0x40,0x3F}; memcpy(cols,g,5); break; }
        case 'X': { const uint8_t g[5]={0x63,0x14,0x08,0x14,0x63}; memcpy(cols,g,5); break; }
        case 'Y': { const uint8_t g[5]={0x07,0x08,0x70,0x08,0x07}; memcpy(cols,g,5); break; }
        case 'Z': { const uint8_t g[5]={0x61,0x51,0x49,0x45,0x43}; memcpy(cols,g,5); break; }
        case ':': { const uint8_t g[5]={0x00,0x36,0x36,0x00,0x00}; memcpy(cols,g,5); break; }
        case '.': { const uint8_t g[5]={0x00,0x60,0x60,0x00,0x00}; memcpy(cols,g,5); break; }
        case '-': { const uint8_t g[5]={0x08,0x08,0x08,0x08,0x08}; memcpy(cols,g,5); break; }
        case '+': { const uint8_t g[5]={0x08,0x08,0x3E,0x08,0x08}; memcpy(cols,g,5); break; }
        case '%': { const uint8_t g[5]={0x23,0x13,0x08,0x64,0x62}; memcpy(cols,g,5); break; }
        case '/': { const uint8_t g[5]={0x20,0x10,0x08,0x04,0x02}; memcpy(cols,g,5); break; }
        case '|': { const uint8_t g[5]={0x00,0x00,0x7F,0x00,0x00}; memcpy(cols,g,5); break; }
        case '!': { const uint8_t g[5]={0x00,0x00,0x5F,0x00,0x00}; memcpy(cols,g,5); break; }
        case '=': { const uint8_t g[5]={0x14,0x14,0x14,0x14,0x14}; memcpy(cols,g,5); break; }
        case '(': { const uint8_t g[5]={0x00,0x1C,0x22,0x41,0x00}; memcpy(cols,g,5); break; }
        case ')': { const uint8_t g[5]={0x00,0x41,0x22,0x1C,0x00}; memcpy(cols,g,5); break; }
        default: break;
    }
}

/* ==================== Driver 4-Line SPI ST7796S ==================== */
static void tft_write_cmd(uint8_t cmd) {
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(cmd);
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_write_cmd_data(uint8_t cmd, const uint8_t *data, size_t len) {
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(cmd);
    if (data && len > 0) {
        digitalWrite(PIN_TFT_DC, HIGH);
        SPI.writeBytes(data, (uint32_t)len);
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_set_window(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
    uint8_t caset[4] = {(uint8_t)(x0 >> 8), (uint8_t)(x0 & 0xFF), (uint8_t)(x1 >> 8), (uint8_t)(x1 & 0xFF)};
    uint8_t raset[4] = {(uint8_t)(y0 >> 8), (uint8_t)(y0 & 0xFF), (uint8_t)(y1 >> 8), (uint8_t)(y1 & 0xFF)};
    tft_write_cmd_data(0x2A, caset, 4);
    tft_write_cmd_data(0x2B, raset, 4);
    tft_write_cmd(0x2C);
}

static void tft_fill_rect(int x, int y, int w, int h, uint16_t color) {
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > TFT_W) w = TFT_W - x;
    if (y + h > TFT_H) h = TFT_H - y;
    if (w <= 0 || h <= 0) return;

    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + w - 1), (uint16_t)(y + h - 1));
    uint8_t hi = (uint8_t)(color >> 8);
    uint8_t lo = (uint8_t)(color & 0xFF);
    static uint8_t row[TFT_W * 2];
    for (int i = 0; i < w; i++) {
        row[i * 2] = hi;
        row[i * 2 + 1] = lo;
    }
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, HIGH);
    for (int r = 0; r < h; r++) {
        SPI.writeBytes(row, (uint32_t)(w * 2));
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_draw_rect(int x, int y, int w, int h, uint16_t color) {
    tft_fill_rect(x, y, w, 1, color);
    tft_fill_rect(x, y + h - 1, w, 1, color);
    tft_fill_rect(x, y, 1, h, color);
    tft_fill_rect(x + w - 1, y, 1, h, color);
}

static void tft_draw_text_bg(int x, int y, const char *s, uint16_t fg, uint16_t bg, int scale, int pad_w) {
    int len = (int)strlen(s);
    int char_w = 6 * scale;
    int text_w = len * char_w;
    int total_w = (pad_w > text_w) ? pad_w : text_w;
    int total_h = 7 * scale;
    if (total_w <= 0 || total_h <= 0 || x < 0 || y < 0) return;
    if (x + total_w > TFT_W) total_w = TFT_W - x;
    if (y + total_h > TFT_H) total_h = TFT_H - y;
    if (total_w <= 0 || total_h <= 0) return;

    static uint8_t tbuf[TFT_W * 28 * 2];
    if (total_h > 28) total_h = 28;
    uint8_t fhi = (uint8_t)(fg >> 8), flo = (uint8_t)(fg & 0xFF);
    uint8_t bhi = (uint8_t)(bg >> 8), blo = (uint8_t)(bg & 0xFF);
    int total_px = total_w * total_h;
    for (int i = 0; i < total_px; i++) {
        tbuf[i * 2] = bhi;
        tbuf[i * 2 + 1] = blo;
    }

    for (int idx = 0; idx < len; idx++) {
        uint8_t cols[5];
        get_glyph_5x7(s[idx], cols);
        int cx = idx * char_w;
        for (int c = 0; c < 5; c++) {
            for (int r = 0; r < 7; r++) {
                if ((cols[c] >> r) & 1) {
                    for (int sy = 0; sy < scale; sy++) {
                        int py = r * scale + sy;
                        if (py >= total_h) continue;
                        for (int sx = 0; sx < scale; sx++) {
                            int px = cx + c * scale + sx;
                            if (px >= total_w) continue;
                            int off = (py * total_w + px) * 2;
                            tbuf[off] = fhi;
                            tbuf[off + 1] = flo;
                        }
                    }
                }
            }
        }
    }

    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + total_w - 1), (uint16_t)(y + total_h - 1));
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, HIGH);
    SPI.writeBytes(tbuf, (uint32_t)(total_px * 2));
    digitalWrite(PIN_TFT_CS, HIGH);
}

static uint16_t tft_read_rdid4(void) {
    uint8_t tx[4] = {0x00, 0x00, 0x00, 0x00};
    uint8_t rx[4] = {0, 0, 0, 0};
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(0xD3);
    digitalWrite(PIN_TFT_DC, HIGH);
    SPI.transferBytes(tx, rx, 4);
    digitalWrite(PIN_TFT_CS, HIGH);
    return (uint16_t)(((uint16_t)rx[2] << 8) | rx[3]);
}

static void tft_init_st7796s(void) {
    pinMode(PIN_TFT_CS, OUTPUT);
    pinMode(PIN_TFT_RST, OUTPUT);
    pinMode(PIN_TFT_DC, OUTPUT);
    pinMode(PIN_TFT_LED, OUTPUT);

    digitalWrite(PIN_TFT_CS, HIGH);
    digitalWrite(PIN_TFT_DC, HIGH);
    digitalWrite(PIN_TFT_LED, HIGH);

    digitalWrite(PIN_TFT_RST, LOW);
    delay(20);
    digitalWrite(PIN_TFT_RST, HIGH);
    delay(60);

    SPI.begin(PIN_TFT_SCK, PIN_TFT_MISO, PIN_TFT_MOSI, PIN_TFT_CS);
    SPI.beginTransaction(SPISettings(40000000U, MSBFIRST, SPI_MODE0));

    tft_write_cmd(0x01); /* SWRESET */
    delay(60);
    tft_write_cmd(0x11); /* SLPOUT */
    delay(60);

    uint8_t cscon_en = 0xC3; tft_write_cmd_data(0xF0, &cscon_en, 1);
    uint8_t cscon_2  = 0x96; tft_write_cmd_data(0xF0, &cscon_2, 1);
    uint8_t madctl   = 0x20; tft_write_cmd_data(0x36, &madctl, 1); /* Landscape 480x320 RGB */
    uint8_t colmod   = 0x55; tft_write_cmd_data(0x3A, &colmod, 1); /* RGB565 */
    uint8_t cscon_d1 = 0x3C; tft_write_cmd_data(0xF0, &cscon_d1, 1);
    uint8_t cscon_d2 = 0x69; tft_write_cmd_data(0xF0, &cscon_d2, 1);
    tft_write_cmd(0x29); /* DISPON */
    delay(20);

    g_rdid4 = tft_read_rdid4();
}

/* ==================== Gambar Dashboard PID Heater Cell di Layar ST7796S ==================== */
static inline void chart_px(int x, int y, uint16_t color) {
    if (x < 0 || x >= CHART_W || y < 0 || y >= CHART_H) return;
    int off = (y * CHART_W + x) * 2;
    g_chart_buf[off]     = (uint8_t)(color >> 8);
    g_chart_buf[off + 1] = (uint8_t)(color & 0xFF);
}

static void chart_line(int x0, int y0, int x1, int y1, uint16_t color, int thick) {
    int dx = abs(x1 - x0), sx = (x0 < x1) ? 1 : -1;
    int dy = -abs(y1 - y0), sy = (y0 < y1) ? 1 : -1;
    int err = dx + dy;
    while (1) {
        chart_px(x0, y0, color);
        if (thick > 1) {
            chart_px(x0, y0 - 1, color);
            chart_px(x0, y0 + 1, color);
        }
        if (x0 == x1 && y0 == y1) break;
        int e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
    }
}

static int temp_to_chart_y(float temp_c) {
    /* Rentang vertikal suhu: 15 C (bawah) .. 65 C (atas) */
    float frac = clampf((temp_c - 15.0f) / 50.0f, 0.0f, 1.0f);
    return (CHART_H - 3) - (int)lroundf(frac * (float)(CHART_H - 6));
}

static int rh_to_chart_y(float rh_pct) {
    /* Rentang vertikal RH: 0% (bawah) .. 100% (atas) */
    float frac = clampf(rh_pct / 100.0f, 0.0f, 1.0f);
    return (CHART_H - 3) - (int)lroundf(frac * (float)(CHART_H - 6));
}

static void render_chart_plot(void) {
    uint8_t bhi = (uint8_t)(C_BG >> 8), blo = (uint8_t)(C_BG & 0xFF);
    for (int i = 0; i < CHART_W * CHART_H; i++) {
        g_chart_buf[i * 2]     = bhi;
        g_chart_buf[i * 2 + 1] = blo;
    }

    /* Grid horizontal (20, 30, 40, 50, 60 C) */
    for (int t = 20; t <= 60; t += 10) {
        int gy = temp_to_chart_y((float)t);
        for (int x = 0; x < CHART_W; x += 4) {
            chart_px(x, gy, C_GRID);
            chart_px(x + 1, gy, C_GRID);
        }
    }
    for (int x = 28; x < CHART_W; x += 28) {
        for (int y = 0; y < CHART_H; y += 4) {
            chart_px(x, y, C_GRID);
        }
    }

    /* Garis target setpoint aktif (kuning putus-putus) */
    int sp_y = temp_to_chart_y(g_setpoint);
    for (int x = 0; x < CHART_W; x += 6) {
        for (int k = 0; k < 4 && (x + k) < CHART_W; k++) {
            chart_px(x + k, sp_y, C_YELLOW);
        }
    }

    /* Kurva riwayat RH_sel (magenta) dan T_sel (cyan tebal) */
    if (g_hist_count >= 2) {
        for (int i = 1; i < g_hist_count; i++) {
            int x0 = (i - 1) * 2;
            int x1 = i * 2;
            chart_line(x0, rh_to_chart_y(g_hist_rh[i - 1]),
                       x1, rh_to_chart_y(g_hist_rh[i]), C_MAGENTA, 1);
            chart_line(x0, temp_to_chart_y(g_hist_cell[i - 1]),
                       x1, temp_to_chart_y(g_hist_cell[i]), C_CYAN, 2);
        }
    } else if (g_hist_count == 1) {
        int y_c = temp_to_chart_y(g_hist_cell[0]);
        int y_r = rh_to_chart_y(g_hist_rh[0]);
        chart_line(0, y_r, 8, y_r, C_MAGENTA, 1);
        chart_line(0, y_c, 8, y_c, C_CYAN, 2);
    }

    tft_set_window(CHART_X, CHART_Y, CHART_X + CHART_W - 1, CHART_Y + CHART_H - 1);
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, HIGH);
    SPI.writeBytes(g_chart_buf, (uint32_t)(CHART_W * CHART_H * 2));
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void draw_static_chrome(void) {
    tft_fill_rect(0, 0, TFT_W, TFT_H, C_BG);

    /* Header Bar */
    tft_fill_rect(0, 0, TFT_W, 34, C_CARD);
    tft_fill_rect(0, 34, TFT_W, 1, C_BORDER);
    tft_draw_text_bg(12, 10, "PID HEATER CELL + SHT31", C_WHITE, C_CARD, 2, 320);

    /* Kartu Kiri 1: SUHU RUANG SEL AKTUAL */
    tft_fill_rect(10, 44, 198, 72, C_CARD);
    tft_draw_rect(10, 44, 198, 72, C_BORDER);
    tft_draw_text_bg(18, 52, "SUHU RUANG SEL (C)", C_MUTED, C_CARD, 1, 160);

    /* Kartu Kiri 2: TARGET SUHU SEL */
    tft_fill_rect(10, 122, 198, 66, C_CARD);
    tft_draw_rect(10, 122, 198, 66, C_BORDER);
    tft_draw_text_bg(18, 130, "TARGET SUHU SEL (PID)", C_YELLOW, C_CARD, 1, 170);

    /* Kartu Kiri 3: KELEMBAPAN & PWM */
    tft_fill_rect(10, 194, 198, 66, C_CARD);
    tft_draw_rect(10, 194, 198, 66, C_BORDER);
    tft_draw_text_bg(18, 202, "RH SEL & OUTPUT PWM", C_MAGENTA, C_CARD, 1, 175);

    /* Kartu Kanan: GRAFIK TREN REAL-TIME */
    tft_fill_rect(216, 44, 254, 216, C_CARD);
    tft_draw_rect(216, 44, 254, 216, C_BORDER);
    tft_draw_text_bg(224, 51, "TREN:", C_WHITE, C_CARD, 1, 36);
    tft_draw_text_bg(264, 51, "T_SEL", C_CYAN, C_CARD, 1, 36);
    tft_draw_text_bg(308, 51, "RH%", C_MAGENTA, C_CARD, 1, 28);
    tft_draw_text_bg(344, 51, "TARGET", C_YELLOW, C_CARD, 1, 44);

    for (int t = 20; t <= 60; t += 10) {
        char lbl[8];
        snprintf(lbl, sizeof(lbl), "%2d", t);
        int ly = CHART_Y + temp_to_chart_y((float)t) - 3;
        tft_draw_text_bg(222, ly, lbl, C_MUTED, C_CARD, 1, 16);
    }
    tft_draw_rect(CHART_X - 1, CHART_Y - 1, CHART_W + 2, CHART_H + 2, C_BORDER);

    /* Footer Bar */
    tft_fill_rect(10, 268, 460, 44, C_CARD);
    tft_draw_rect(10, 268, 460, 44, C_BORDER);
}

static void refresh_dynamic_ui(void) {
    char buf[96];

    uint16_t badge_bg = C_GREEN;
    const char *badge_txt = "PID ON";
    if (!g_trip_safe) {
        badge_bg = C_RED;
        badge_txt = "F5 TRIP";
    } else if (!g_temp_ok && !g_rh_ok) {
        badge_bg = C_RED;
        badge_txt = "NO SENS";
    } else if (!g_pid_enabled) {
        badge_bg = C_BORDER;
        badge_txt = "PID OFF";
    } else if (g_stable) {
        badge_bg = C_BLUE;
        badge_txt = "STABIL";
    }
    tft_fill_rect(376, 6, 94, 22, badge_bg);
    tft_draw_text_bg(386, 10, badge_txt, C_WHITE, badge_bg, 2, 82);

    uint16_t cell_col = g_stable ? C_GREEN : C_CYAN;
    snprintf(buf, sizeof(buf), "%5.1f C", g_t_cell);
    tft_draw_text_bg(18, 66, buf, cell_col, C_CARD, 3, 180);
    snprintf(buf, sizeof(buf), "ERR: %+5.2f C | SHT:%s", g_error, g_rh_ok ? "OK" : "ERR");
    tft_draw_text_bg(18, 99, buf, (fabsf(g_error) <= 0.5f) ? C_GREEN : C_MUTED, C_CARD, 1, 182);

    snprintf(buf, sizeof(buf), "%5.1f C", g_setpoint);
    tft_draw_text_bg(18, 144, buf, C_YELLOW, C_CARD, 3, 180);
    snprintf(buf, sizeof(buf), "MAX SEL: %.0f C | REL:%s", g_t_cell_max, g_relay_on ? "ON " : "OFF");
    tft_draw_text_bg(18, 174, buf, C_MUTED, C_CARD, 1, 182);

    snprintf(buf, sizeof(buf), "RH:%4.1f%%   PWM:%3.0f%%", g_rh_cell, g_duty * 100.0f);
    tft_draw_text_bg(18, 217, buf, (g_rh_cell < 50.0f) ? C_GREEN : C_WHITE, C_CARD, 1, 182);

    int bar_x = 18, bar_y = 234, bar_w = 180, bar_h = 16;
    int fill_w = (int)lroundf(clampf(g_duty, 0.0f, 1.0f) * (float)bar_w);
    uint16_t bar_col = (g_duty > 0.75f) ? C_RED : ((g_duty > 0.25f) ? C_ORANGE : C_GREEN);
    if (fill_w > 0) tft_fill_rect(bar_x, bar_y, fill_w, bar_h, bar_col);
    if (fill_w < bar_w) tft_fill_rect(bar_x + fill_w, bar_y, bar_w - fill_w, bar_h, C_DARKBAR);
    tft_draw_rect(bar_x, bar_y, bar_w, bar_h, C_BORDER);

    render_chart_plot();

    snprintf(buf, sizeof(buf), "KP:%5.1f  KI:%4.2f  KD:%5.1f  |  t=%lus  ID:0x%04X",
             g_kp, g_ki, g_kd, (unsigned long)g_tick, (unsigned)g_rdid4);
    tft_draw_text_bg(18, 276, buf, C_CYAN, C_CARD, 1, 444);

    snprintf(buf, sizeof(buf), "P:%+6.1f  I:%+6.1f  D:%+6.1f  OUT:%3.0f%%  F5:%s",
             g_term_p, g_term_i, g_term_d, g_duty * 100.0f, g_trip_safe ? "AMAN" : "TRIP!");
    tft_draw_text_bg(18, 294, buf, C_WHITE, C_CARD, 1, 444);
}

/* ==================== Sensor DS18B20 & SHT31 ==================== */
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

/* ==================== Parser Perintah Serial UART0 ==================== */
static void process_serial_commands(void) {
    bool changed = false;
    while (Serial.available() > 0) {
        String line = Serial.readStringUntil('\n');
        const char *s = line.c_str();
        if (!s || !s[0]) continue;

        float v1 = 0.0f, v2 = 0.0f, v3 = 0.0f;
        int flag = 0;
        if (sscanf(s, "SET %f", &v1) == 1 || sscanf(s, "set %f", &v1) == 1) {
            g_setpoint = clampf(v1, 25.0f, 55.0f);
            g_error = g_setpoint - g_t_cell;
            g_stable = (fabsf(g_error) <= 0.4f && g_pid_enabled);
            changed = true;
            Serial.printf("[PID-CELL] Target suhu sel diubah -> %.1f C\n", g_setpoint);
        } else if (sscanf(s, "PID %f %f %f", &v1, &v2, &v3) == 3 ||
                   sscanf(s, "pid %f %f %f", &v1, &v2, &v3) == 3) {
            g_kp = clampf(v1, 0.0f, 120.0f);
            g_ki = clampf(v2, 0.0f, 10.0f);
            g_kd = clampf(v3, 0.0f, 300.0f);
            g_integral = clampf(g_integral, -40.0f, 80.0f);
            changed = true;
            Serial.printf("[PID-CELL] Parameter PID -> Kp=%.2f, Ki=%.2f, Kd=%.1f\n", g_kp, g_ki, g_kd);
        } else if (sscanf(s, "PMAX %f", &v1) == 1 || sscanf(s, "pmax %f", &v1) == 1) {
            g_t_cell_max = clampf(v1, 35.0f, 65.0f);
            changed = true;
            Serial.printf("[PID-CELL] Batas suhu sel -> %.1f C\n", g_t_cell_max);
        } else if (sscanf(s, "RUN %d", &flag) == 1 || sscanf(s, "run %d", &flag) == 1) {
            g_pid_enabled = (flag != 0);
            if (!g_pid_enabled) {
                g_integral = 0.0f;
                g_duty = 0.0f;
                g_relay_on = false;
                digitalWrite(PIN_RELAY_CELL, LOW);
                ledcWrite(PIN_HEATER_CELL, 0);
            }
            changed = true;
            Serial.printf("[PID-CELL] Kontroler PID Sel -> %s\n", g_pid_enabled ? "AKTIF" : "MATI");
        }
    }
    if (changed) {
        refresh_dynamic_ui();
    }
}

#ifndef ARDUINO_ARCH_ESP32
extern "C" void fw_process_serial_now(void) {
    process_serial_commands();
}
#endif

/* ==================== Telemetri JSON untuk Simulator Web ==================== */
static const char *current_state_name(void) {
    if (!g_trip_safe) return "CELL_F5_TRIP";
    if (!g_temp_ok && !g_rh_ok) return "CELL_ERR_SENS";
    if (!g_pid_enabled) return "CELL_PID_OFF";
    if (g_stable) return "CELL_STABIL";
    return "CELL_HEAT";
}

static int append_hist_array(char *out, int max_len, const float *arr, int count, int decimals) {
    int pos = 0;
    if (pos < max_len) out[pos++] = '[';
    int stride = (count > 56) ? 2 : 1;
    bool first = true;
    for (int i = 0; i < count; i += stride) {
        if (!first && pos < max_len - 1) out[pos++] = ',';
        first = false;
        int w = snprintf(out + pos, (size_t)(max_len - pos), "%.*f", decimals, arr[i]);
        if (w < 0) break;
        pos += (w < max_len - pos) ? w : (max_len - pos - 1);
    }
    if (count > 1 && ((count - 1) % stride) != 0) {
        if (!first && pos < max_len - 1) out[pos++] = ',';
        int w = snprintf(out + pos, (size_t)(max_len - pos), "%.*f", decimals, arr[count - 1]);
        if (w > 0) pos += (w < max_len - pos) ? w : (max_len - pos - 1);
    }
    if (pos < max_len - 1) out[pos++] = ']';
    out[pos] = '\0';
    return pos;
}

extern "C" int fw_get_status_json(char *buf, int buf_len) {
    char hc[512], hr[512], hs[512], hu[384];
    append_hist_array(hc, (int)sizeof(hc), g_hist_cell, g_hist_count, 1);
    append_hist_array(hr, (int)sizeof(hr), g_hist_rh,   g_hist_count, 1);
    append_hist_array(hs, (int)sizeof(hs), g_hist_sp,   g_hist_count, 1);
    append_hist_array(hu, (int)sizeof(hu), g_hist_pwm,  g_hist_count, 0);

    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"PID_CELL_TFT\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"pid\":{\"role\":\"cell\",\"enabled\":%s,\"setpoint\":%.2f,\"kp\":%.3f,\"ki\":%.3f,\"kd\":%.2f,"
        "\"t_plate_max\":%.1f,\"p\":%.2f,\"i\":%.2f,\"d\":%.2f,\"error\":%.2f,"
        "\"out_pct\":%.1f,\"stable\":%s,\"relay\":%s,"
        "\"hist\":{\"m\":%s,\"p\":%s,\"s\":%s,\"u\":%s}},"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":%s,\"rh_valid\":%s,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":%s,\"t_milk\":0,\"t_plate\":0,\"t_cell\":%.2f,"
        "\"rh_hs\":0,\"rh_cell\":%.1f,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":0,\"cell\":%.3f,\"pump\":0,\"v1\":0,\"v2\":0},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":0,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        current_state_name(),
        g_pid_enabled ? 1 : 0,
        (unsigned long)g_tick,
        (unsigned long)g_tick,
        g_trip_safe ? "" : "F5_TRIP",
        g_pid_enabled ? "true" : "false",
        g_setpoint,
        g_kp,
        g_ki,
        g_kd,
        g_t_cell_max,
        g_term_p,
        g_term_i,
        g_term_d,
        g_error,
        g_duty * 100.0f,
        g_stable ? "true" : "false",
        g_relay_on ? "true" : "false",
        hc, hr, hs, hu,
        g_temp_ok ? "true" : "false",
        g_rh_ok ? "true" : "false",
        g_trip_safe ? "true" : "false",
        g_t_cell,
        g_rh_cell,
        g_duty
    );
}

/* ==================== setup() & loop() Arduino-ESP32 ==================== */
void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_RELAY_CELL, OUTPUT);
    pinMode(PIN_TRIP_SAFE, INPUT_PULLUP);
    pinMode(PIN_BTN_PID, INPUT_PULLUP);

    digitalWrite(PIN_RELAY_CELL, LOW);
    ledcAttach(PIN_HEATER_CELL, PWM_FREQ_HZ, PWM_RES_BITS);
    ledcWrite(PIN_HEATER_CELL, 0);

    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 100000);
    onewire_bus_config_t ow_cfg = { .bus_gpio_num = (gpio_num_t)PIN_ONEWIRE_DQ };
    onewire_new_bus_rmt(&ow_cfg, &g_ow);

    g_pid_enabled = true;
    g_setpoint = 36.0f;
    g_kp = 18.0f;
    g_ki = 0.45f;
    g_kd = 35.0f;
    g_t_cell_max = 55.0f;

    g_t_cell = 22.0f;
    g_rh_cell = 78.0f;
    g_prev_t_cell = 22.0f;
    g_integral = 0.0f;
    g_term_p = 0.0f;
    g_term_i = 0.0f;
    g_term_d = 0.0f;
    g_error = g_setpoint - g_t_cell;
    g_duty = 0.0f;
    g_relay_on = false;
    g_trip_safe = true;
    g_temp_ok = true;
    g_rh_ok = true;
    g_stable = false;
    g_prev_btn = HIGH;
    g_tick = 0;
    g_hist_count = 0;

    float tc = 22.0f, ts = 22.0f, rh = 78.0f;
    g_temp_ok = read_ds18b20_cell(&tc);
    g_rh_ok = read_sht31_cell(&ts, &rh);
    if (g_temp_ok) { g_t_cell = tc; g_prev_t_cell = tc; }
    else if (g_rh_ok) { g_t_cell = ts; g_prev_t_cell = ts; }
    if (g_rh_ok) { g_rh_cell = rh; }
    g_error = g_setpoint - g_t_cell;

    g_hist_cell[0] = g_t_cell;
    g_hist_rh[0] = g_rh_cell;
    g_hist_sp[0] = g_setpoint;
    g_hist_pwm[0] = 0.0f;
    g_hist_count = 1;

    tft_init_st7796s();
    draw_static_chrome();
    refresh_dynamic_ui();

    Serial.printf("[PID-CELL] ST7796S RDID4=0x%04X siap! Target sel=%.1f C (Kp=%.1f Ki=%.2f Kd=%.1f) | SHT31=%s\n",
                  (unsigned)g_rdid4, g_setpoint, g_kp, g_ki, g_kd, g_rh_ok ? "OK" : "NACK");
    Serial.println("[PID-CELL] Gunakan panel kanan untuk mengatur Target Suhu Sel / Preset PID & pantau grafik T_sel + RH_sel.");
}

void loop() {
    delay(1000);
    g_tick++;

    process_serial_commands();

    int btn = digitalRead(PIN_BTN_PID);
    if (g_prev_btn == HIGH && btn == LOW) {
        g_pid_enabled = !g_pid_enabled;
        if (!g_pid_enabled) g_integral = 0.0f;
        Serial.printf("[PID-CELL] Tombol PID ditekan -> %s\n", g_pid_enabled ? "AKTIF" : "MATI");
    }
    g_prev_btn = btn;

    float tc = g_t_cell, ts = g_t_cell, rh = g_rh_cell;
    g_temp_ok = read_ds18b20_cell(&tc);
    g_rh_ok = read_sht31_cell(&ts, &rh);
    if (g_temp_ok) g_t_cell = tc;
    else if (g_rh_ok) g_t_cell = ts;
    if (g_rh_ok) g_rh_cell = rh;
    g_trip_safe = (digitalRead(PIN_TRIP_SAFE) == LOW);

    g_error = g_setpoint - g_t_cell;
    float d_meas = g_t_cell - g_prev_t_cell;
    g_prev_t_cell = g_t_cell;

    g_relay_on = (g_pid_enabled && g_trip_safe && (g_temp_ok || g_rh_ok));
    float out_pct = 0.0f;

    if (g_relay_on) {
        g_term_p = g_kp * g_error;
        g_term_d = -g_kd * d_meas;

        float raw_no_i = g_term_p + (g_ki * g_integral) + g_term_d;
        bool sat_hi = (raw_no_i >= 100.0f && g_error > 0.0f);
        bool sat_lo = (raw_no_i <= 0.0f && g_error < 0.0f);
        if (!sat_hi && !sat_lo && fabsf(g_error) < 6.0f && g_t_cell < g_t_cell_max) {
            g_integral = clampf(g_integral + g_error * 1.0f, -60.0f, 120.0f);
        }
        g_term_i = clampf(g_ki * g_integral, -20.0f, 60.0f);

        out_pct = clampf(g_term_p + g_term_i + g_term_d, 0.0f, 100.0f);

        if (g_t_cell >= g_t_cell_max) {
            out_pct = 0.0f;
        } else if (g_t_cell > (g_t_cell_max - 3.0f)) {
            float scale = (g_t_cell_max - g_t_cell) / 3.0f;
            out_pct *= clampf(scale, 0.0f, 1.0f);
        }
    } else {
        g_term_p = 0.0f;
        g_term_i = 0.0f;
        g_term_d = 0.0f;
        g_integral = 0.0f;
    }

    g_duty = out_pct / 100.0f;
    g_stable = (g_relay_on && fabsf(g_error) <= 0.4f && fabsf(d_meas) <= 0.15f);

    digitalWrite(PIN_RELAY_CELL, g_relay_on ? HIGH : LOW);
    ledcWrite(PIN_HEATER_CELL, (uint32_t)lroundf(g_duty * (float)PWM_MAX_DUTY));
    digitalWrite(LED_BUILTIN, (g_duty > 0.05f) ? HIGH : LOW);

    if (g_hist_count < HIST_LEN) {
        g_hist_cell[g_hist_count] = g_t_cell;
        g_hist_rh[g_hist_count] = g_rh_cell;
        g_hist_sp[g_hist_count] = g_setpoint;
        g_hist_pwm[g_hist_count] = out_pct;
        g_hist_count++;
    } else {
        memmove(g_hist_cell, g_hist_cell + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_rh, g_hist_rh + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_sp, g_hist_sp + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_pwm, g_hist_pwm + 1, sizeof(float) * (HIST_LEN - 1));
        g_hist_cell[HIST_LEN - 1] = g_t_cell;
        g_hist_rh[HIST_LEN - 1] = g_rh_cell;
        g_hist_sp[HIST_LEN - 1] = g_setpoint;
        g_hist_pwm[HIST_LEN - 1] = out_pct;
    }

    refresh_dynamic_ui();

    if (!g_temp_ok && !g_rh_ok) {
        Serial.println("[PID-CELL] GALAT: Sensor DS18B20 & SHT31 tidak terbaca -> heater sel dimatikan!");
    } else if (!g_trip_safe) {
        Serial.printf("[PID-CELL] F5 TRIP! T_sel=%.2f C | RH_sel=%.1f%% -> PWM=0%%\n", g_t_cell, g_rh_cell);
    } else {
        Serial.printf("[PID-CELL] %s | SP=%4.1f C | T_sel=%5.2f C | RH_sel=%4.1f%% | PWM=%3.0f%% (P=%+.1f I=%+.1f D=%+.1f)\n",
                      current_state_name(), g_setpoint, g_t_cell, g_rh_cell, out_pct, g_term_p, g_term_i, g_term_d);
    }
}
