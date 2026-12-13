/*
 * pid_tft_test.ino - Uji Kontroler PID Suhu Susu + Layar TFT 4.0" ST7796S (Arduino-ESP32)
 *
 * Menggunakan 100% sintaks resmi Arduino-ESP32 (<Arduino.h>, <SPI.h>, "onewire_bus.h")
 * dengan kontroler PID diskret (Proportional + Integral Anti-Windup + Derivative-on-Measurement),
 * tampilan grafik tren real-time di TFT ST7796S 480x320 RGB565, serta konfigurasi suhu target
 * secara live lewat UART Serial (dan panel konfigurasi kanan di kanvas web).
 *
 * Koneksi Pin (ESP32-WROOM-32E-N8):
 *   - TFT ST7796S (4-Line VSPI):
 *       SCK=GPIO18, MISO=GPIO19 (RDID4=0x7796), MOSI=GPIO23, CS=GPIO5,
 *       RST=GPIO17, DC=GPIO16, LED=GPIO15, VCC=3V3, GND=GND
 *   - Heater Plate & Relai Seri:
 *       PWM=GPIO25 (LEDC 10-bit @ 1 kHz), RELAI_IN=GPIO26 (COM-NO seri dari PSU 12V)
 *   - Sensor Suhu 1-Wire DS18B20:
 *       DQ=GPIO4 (index 0 = T_susu, index 1 = T_pelat)
 *   - Pengaman & Tombol:
 *       TRIP_F5=GPIO33 (aktif rendah = AMAN), Tombol PID ON/OFF=GPIO32 (INPUT_PULLUP)
 *
 * Perintah Serial (UART0 115200 baud):
 *   SET <suhu_C>           -> ubah target suhu susu (25.0 - 65.0 C)
 *   PID <kp> <ki> <kd>     -> ubah konstanta PID
 *   PMAX <suhu_C>          -> ubah batas pengaman suhu pelat (40.0 - 75.0 C)
 *   RUN <1|0>              -> aktifkan / matikan kontroler PID
 */
#include <Arduino.h>
#include <SPI.h>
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

#define PIN_HEATER_PLATE  25
#define PIN_RELAY_HEATER  26
#define PIN_ONEWIRE_DQ    4
#define PIN_TRIP_SAFE     33
#define PIN_BTN_PID       32

#define PWM_FREQ_HZ       1000U
#define PWM_RES_BITS      10
#define PWM_MAX_DUTY      1023U

#define TFT_W             480
#define TFT_H             320

/* Warna RGB565 (tema gelap kontras tinggi) */
#define C_BG              0x08A3  /* #0F172A */
#define C_CARD            0x18E5  /* #1E293B */
#define C_BORDER          0x31C9  /* #334155 */
#define C_GRID            0x2126  /* #222B3A */
#define C_WHITE           0xFFFF
#define C_MUTED           0x94B2
#define C_CYAN            0x3E7F  /* Kurva Suhu Susu */
#define C_GREEN           0x262B  /* Status Stabil / ON */
#define C_YELLOW          0xFE60  /* Target Setpoint */
#define C_ORANGE          0xFD20  /* Kurva Suhu Pelat */
#define C_RED             0xF9A6  /* Peringatan / Trip F5 */
#define C_BLUE            0x3B9F
#define C_DARKBAR         0x10A4

/* ==================== State Kontroler PID & Grafik ==================== */
static onewire_bus_handle_t g_ow = nullptr;
static uint16_t g_rdid4 = 0;

static bool     g_pid_enabled = true;
static float    g_setpoint = 40.0f;
static float    g_kp = 16.0f;
static float    g_ki = 0.25f;
static float    g_kd = 160.0f;
static float    g_t_plate_max = 70.0f;

static float    g_t_milk = 22.0f;
static float    g_t_plate = 22.0f;
static float    g_prev_t_milk = 22.0f;
static float    g_integral = 0.0f;
static float    g_term_p = 0.0f;
static float    g_term_i = 0.0f;
static float    g_term_d = 0.0f;
static float    g_error = 18.0f;
static float    g_duty = 0.0f;
static bool     g_relay_on = false;
static bool     g_trip_safe = true;
static bool     g_temp_ok = true;
static bool     g_stable = false;
static int      g_prev_btn = HIGH;
static uint32_t g_tick = 0;

/* Riwayat grafik tren (112 titik terakhir = ~2 menit) */
#define HIST_LEN 112
static float    g_hist_milk[HIST_LEN];
static float    g_hist_plate[HIST_LEN];
static float    g_hist_sp[HIST_LEN];
static float    g_hist_pwm[HIST_LEN];
static int      g_hist_count = 0;

/* Framebuffer kecil untuk area plot grafik (224 x 180 px = 80 KB, 1 kali SPI transfer!) */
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

    /* Render seluruh strip teks dalam 1 buffer kecil -> 1 kali SPI transfer */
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

/* ==================== Gambar Dashboard PID di Layar ST7796S ==================== */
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
    /* Rentang grafik vertikal: 15 C (bawah) .. 75 C (atas) */
    float frac = clampf((temp_c - 15.0f) / 60.0f, 0.0f, 1.0f);
    return (CHART_H - 3) - (int)lroundf(frac * (float)(CHART_H - 6));
}

static void render_chart_plot(void) {
    /* Bersihkan latar grafik */
    uint8_t bhi = (uint8_t)(C_BG >> 8), blo = (uint8_t)(C_BG & 0xFF);
    for (int i = 0; i < CHART_W * CHART_H; i++) {
        g_chart_buf[i * 2]     = bhi;
        g_chart_buf[i * 2 + 1] = blo;
    }

    /* Garis grid horizontal (20, 30, 40, 50, 60, 70 C) */
    for (int t = 20; t <= 70; t += 10) {
        int gy = temp_to_chart_y((float)t);
        for (int x = 0; x < CHART_W; x += 4) {
            chart_px(x, gy, C_GRID);
            chart_px(x + 1, gy, C_GRID);
        }
    }
    /* Garis grid vertikal tiap 28 px */
    for (int x = 28; x < CHART_W; x += 28) {
        for (int y = 0; y < CHART_H; y += 4) {
            chart_px(x, y, C_GRID);
        }
    }

    /* Garis target setpoint aktif (kuning putus-putus penuh) */
    int sp_y = temp_to_chart_y(g_setpoint);
    for (int x = 0; x < CHART_W; x += 6) {
        for (int k = 0; k < 4 && (x + k) < CHART_W; k++) {
            chart_px(x + k, sp_y, C_YELLOW);
        }
    }

    /* Kurva riwayat T_pelat (oranye) dan T_susu (cyan tebal) */
    if (g_hist_count >= 2) {
        for (int i = 1; i < g_hist_count; i++) {
            int x0 = (i - 1) * 2;
            int x1 = i * 2;
            chart_line(x0, temp_to_chart_y(g_hist_plate[i - 1]),
                       x1, temp_to_chart_y(g_hist_plate[i]), C_ORANGE, 1);
            chart_line(x0, temp_to_chart_y(g_hist_milk[i - 1]),
                       x1, temp_to_chart_y(g_hist_milk[i]), C_CYAN, 2);
        }
    } else if (g_hist_count == 1) {
        int y_m = temp_to_chart_y(g_hist_milk[0]);
        int y_p = temp_to_chart_y(g_hist_plate[0]);
        chart_line(0, y_p, 8, y_p, C_ORANGE, 1);
        chart_line(0, y_m, 8, y_m, C_CYAN, 2);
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
    tft_draw_text_bg(12, 10, "PID TEMPERATURE CONTROLLER", C_WHITE, C_CARD, 2, 320);

    /* Kartu Kiri 1: SUHU SUSU AKTUAL */
    tft_fill_rect(10, 44, 198, 72, C_CARD);
    tft_draw_rect(10, 44, 198, 72, C_BORDER);
    tft_draw_text_bg(18, 52, "SUHU SUSU (AKTUAL)", C_MUTED, C_CARD, 1, 160);

    /* Kartu Kiri 2: TARGET SUHU (SETPOINT) */
    tft_fill_rect(10, 122, 198, 66, C_CARD);
    tft_draw_rect(10, 122, 198, 66, C_BORDER);
    tft_draw_text_bg(18, 130, "TARGET SUHU (PID)", C_YELLOW, C_CARD, 1, 160);

    /* Kartu Kiri 3: PELAT & DAYA PWM */
    tft_fill_rect(10, 194, 198, 66, C_CARD);
    tft_draw_rect(10, 194, 198, 66, C_BORDER);
    tft_draw_text_bg(18, 202, "PELAT & OUTPUT PWM", C_ORANGE, C_CARD, 1, 170);

    /* Kartu Kanan: GRAFIK TREN REAL-TIME */
    tft_fill_rect(216, 44, 254, 216, C_CARD);
    tft_draw_rect(216, 44, 254, 216, C_BORDER);
    tft_draw_text_bg(224, 51, "TREN:", C_WHITE, C_CARD, 1, 36);
    tft_draw_text_bg(264, 51, "SUSU", C_CYAN, C_CARD, 1, 30);
    tft_draw_text_bg(304, 51, "PELAT", C_ORANGE, C_CARD, 1, 36);
    tft_draw_text_bg(350, 51, "TARGET", C_YELLOW, C_CARD, 1, 44);

    /* Label Sumbu Y Grafik (70..20 C) */
    for (int t = 20; t <= 70; t += 10) {
        char lbl[8];
        snprintf(lbl, sizeof(lbl), "%2d", t);
        int ly = CHART_Y + temp_to_chart_y((float)t) - 3;
        tft_draw_text_bg(222, ly, lbl, C_MUTED, C_CARD, 1, 16);
    }
    tft_draw_rect(CHART_X - 1, CHART_Y - 1, CHART_W + 2, CHART_H + 2, C_BORDER);

    /* Footer Bar: Parameter PID & Telemetri */
    tft_fill_rect(10, 268, 460, 44, C_CARD);
    tft_draw_rect(10, 268, 460, 44, C_BORDER);
}

static void refresh_dynamic_ui(void) {
    char buf[96];

    /* 1. Badge status kanan atas */
    uint16_t badge_bg = C_GREEN;
    const char *badge_txt = "PID ON";
    if (!g_trip_safe) {
        badge_bg = C_RED;
        badge_txt = "F5 TRIP";
    } else if (!g_temp_ok) {
        badge_bg = C_RED;
        badge_txt = "NO PROBE";
    } else if (!g_pid_enabled) {
        badge_bg = C_BORDER;
        badge_txt = "PID OFF";
    } else if (g_stable) {
        badge_bg = C_BLUE;
        badge_txt = "STABIL";
    }
    tft_fill_rect(376, 6, 94, 22, badge_bg);
    tft_draw_text_bg(386, 10, badge_txt, C_WHITE, badge_bg, 2, 82);

    /* 2. Suhu Susu Aktual */
    uint16_t milk_col = g_stable ? C_GREEN : C_CYAN;
    snprintf(buf, sizeof(buf), "%5.1f C", g_t_milk);
    tft_draw_text_bg(18, 66, buf, milk_col, C_CARD, 3, 180);
    snprintf(buf, sizeof(buf), "ERR: %+5.2f C", g_error);
    tft_draw_text_bg(18, 99, buf, (fabsf(g_error) <= 0.6f) ? C_GREEN : C_MUTED, C_CARD, 1, 170);

    /* 3. Target Suhu Setpoint */
    snprintf(buf, sizeof(buf), "%5.1f C", g_setpoint);
    tft_draw_text_bg(18, 144, buf, C_YELLOW, C_CARD, 3, 180);
    snprintf(buf, sizeof(buf), "MAX PLT: %.0f C | REL:%s", g_t_plate_max, g_relay_on ? "ON " : "OFF");
    tft_draw_text_bg(18, 174, buf, C_MUTED, C_CARD, 1, 182);

    /* 4. Suhu Pelat & Bar PWM */
    snprintf(buf, sizeof(buf), "PLT:%5.1fC  PWM:%3.0f%%", g_t_plate, g_duty * 100.0f);
    tft_draw_text_bg(18, 217, buf, C_WHITE, C_CARD, 1, 182);

    int bar_x = 18, bar_y = 234, bar_w = 180, bar_h = 16;
    int fill_w = (int)lroundf(clampf(g_duty, 0.0f, 1.0f) * (float)bar_w);
    uint16_t bar_col = (g_duty > 0.75f) ? C_RED : ((g_duty > 0.25f) ? C_ORANGE : C_GREEN);
    if (fill_w > 0) tft_fill_rect(bar_x, bar_y, fill_w, bar_h, bar_col);
    if (fill_w < bar_w) tft_fill_rect(bar_x + fill_w, bar_y, bar_w - fill_w, bar_h, C_DARKBAR);
    tft_draw_rect(bar_x, bar_y, bar_w, bar_h, C_BORDER);

    /* 5. Grafik Tren */
    render_chart_plot();

    /* 6. Footer PID Terms */
    snprintf(buf, sizeof(buf), "KP:%5.1f  KI:%4.2f  KD:%5.1f  |  t=%lus  ID:0x%04X",
             g_kp, g_ki, g_kd, (unsigned long)g_tick, (unsigned)g_rdid4);
    tft_draw_text_bg(18, 276, buf, C_CYAN, C_CARD, 1, 444);

    snprintf(buf, sizeof(buf), "P:%+6.1f  I:%+6.1f  D:%+6.1f  OUT:%3.0f%%  F5:%s",
             g_term_p, g_term_i, g_term_d, g_duty * 100.0f, g_trip_safe ? "AMAN" : "TRIP!");
    tft_draw_text_bg(18, 294, buf, C_WHITE, C_CARD, 1, 444);
}

/* ==================== 1-Wire DS18B20 ==================== */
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
            g_setpoint = clampf(v1, 20.0f, 65.0f);
            g_error = g_setpoint - g_t_milk;
            g_stable = (fabsf(g_error) <= 0.5f && g_pid_enabled);
            changed = true;
            Serial.printf("[PID-TFT] Target suhu diubah -> %.1f C\n", g_setpoint);
        } else if (sscanf(s, "PID %f %f %f", &v1, &v2, &v3) == 3 ||
                   sscanf(s, "pid %f %f %f", &v1, &v2, &v3) == 3) {
            g_kp = clampf(v1, 0.0f, 120.0f);
            g_ki = clampf(v2, 0.0f, 10.0f);
            g_kd = clampf(v3, 0.0f, 400.0f);
            g_integral = clampf(g_integral, -40.0f, 60.0f);
            changed = true;
            Serial.printf("[PID-TFT] Parameter PID -> Kp=%.2f, Ki=%.2f, Kd=%.1f\n", g_kp, g_ki, g_kd);
        } else if (sscanf(s, "PMAX %f", &v1) == 1 || sscanf(s, "pmax %f", &v1) == 1) {
            g_t_plate_max = clampf(v1, 35.0f, 75.0f);
            changed = true;
            Serial.printf("[PID-TFT] Batas suhu pelat -> %.1f C\n", g_t_plate_max);
        } else if (sscanf(s, "RUN %d", &flag) == 1 || sscanf(s, "run %d", &flag) == 1) {
            g_pid_enabled = (flag != 0);
            if (!g_pid_enabled) {
                g_integral = 0.0f;
                g_duty = 0.0f;
                g_relay_on = false;
                digitalWrite(PIN_RELAY_HEATER, LOW);
                ledcWrite(PIN_HEATER_PLATE, 0);
            }
            changed = true;
            Serial.printf("[PID-TFT] Kontroler PID -> %s\n", g_pid_enabled ? "AKTIF" : "MATI");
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
    if (!g_trip_safe) return "PID_F5_TRIP";
    if (!g_temp_ok) return "PID_ERR_PROBE";
    if (!g_pid_enabled) return "PID_OFF";
    if (g_stable) return "PID_STABIL";
    return "PID_HEAT";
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
    char hm[512], hp[512], hs[512], hu[384];
    append_hist_array(hm, (int)sizeof(hm), g_hist_milk,  g_hist_count, 1);
    append_hist_array(hp, (int)sizeof(hp), g_hist_plate, g_hist_count, 1);
    append_hist_array(hs, (int)sizeof(hs), g_hist_sp,    g_hist_count, 1);
    append_hist_array(hu, (int)sizeof(hu), g_hist_pwm,   g_hist_count, 0);

    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"PID_TFT\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"pid\":{\"enabled\":%s,\"setpoint\":%.2f,\"kp\":%.3f,\"ki\":%.3f,\"kd\":%.2f,"
        "\"t_plate_max\":%.1f,\"p\":%.2f,\"i\":%.2f,\"d\":%.2f,\"error\":%.2f,"
        "\"out_pct\":%.1f,\"stable\":%s,\"relay\":%s,"
        "\"hist\":{\"m\":%s,\"p\":%s,\"s\":%s,\"u\":%s}},"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":%s,\"rh_valid\":false,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":%s,\"t_milk\":%.2f,\"t_plate\":%.2f,\"t_cell\":0,"
        "\"rh_hs\":0,\"rh_cell\":0,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":%.3f,\"cell\":0,\"pump\":0,\"v1\":0,\"v2\":0},"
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
        g_t_plate_max,
        g_term_p,
        g_term_i,
        g_term_d,
        g_error,
        g_duty * 100.0f,
        g_stable ? "true" : "false",
        g_relay_on ? "true" : "false",
        hm, hp, hs, hu,
        g_temp_ok ? "true" : "false",
        g_trip_safe ? "true" : "false",
        g_t_milk,
        g_t_plate,
        g_duty
    );
}

/* ==================== setup() & loop() Arduino-ESP32 ==================== */
void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_RELAY_HEATER, OUTPUT);
    pinMode(PIN_TRIP_SAFE, INPUT_PULLUP);
    pinMode(PIN_BTN_PID, INPUT_PULLUP);

    digitalWrite(PIN_RELAY_HEATER, LOW);
    ledcAttach(PIN_HEATER_PLATE, PWM_FREQ_HZ, PWM_RES_BITS);
    ledcWrite(PIN_HEATER_PLATE, 0);

    onewire_bus_config_t ow_cfg = { .bus_gpio_num = (gpio_num_t)PIN_ONEWIRE_DQ };
    onewire_new_bus_rmt(&ow_cfg, &g_ow);

    g_pid_enabled = true;
    g_setpoint = 40.0f;
    g_kp = 16.0f;
    g_ki = 0.25f;
    g_kd = 160.0f;
    g_t_plate_max = 70.0f;

    g_t_milk = 22.0f;
    g_t_plate = 22.0f;
    g_prev_t_milk = 22.0f;
    g_integral = 0.0f;
    g_term_p = 0.0f;
    g_term_i = 0.0f;
    g_term_d = 0.0f;
    g_error = g_setpoint - g_t_milk;
    g_duty = 0.0f;
    g_relay_on = false;
    g_trip_safe = true;
    g_temp_ok = true;
    g_stable = false;
    g_prev_btn = HIGH;
    g_tick = 0;
    g_hist_count = 0;

    float tm = 22.0f, tp = 22.0f;
    if (read_ds18b20(0, &tm)) { g_t_milk = tm; g_prev_t_milk = tm; }
    if (read_ds18b20(1, &tp)) { g_t_plate = tp; }
    g_error = g_setpoint - g_t_milk;
    g_hist_milk[0] = g_t_milk;
    g_hist_plate[0] = g_t_plate;
    g_hist_sp[0] = g_setpoint;
    g_hist_pwm[0] = 0.0f;
    g_hist_count = 1;

    tft_init_st7796s();
    draw_static_chrome();
    refresh_dynamic_ui();

    Serial.printf("[PID-TFT] ST7796S RDID4=0x%04X siap! Target awal=%.1f C (Kp=%.1f Ki=%.2f Kd=%.1f)\n",
                  (unsigned)g_rdid4, g_setpoint, g_kp, g_ki, g_kd);
    Serial.println("[PID-TFT] Gunakan panel kanan untuk mengatur Target Suhu / Kp / Ki / Kd secara langsung.");
}

void loop() {
    delay(1000);
    g_tick++;

    /* 1. Proses perintah konfigurasi dari panel kanan / Serial Monitor */
    process_serial_commands();

    /* 2. Deteksi tombol fisik PID ON/OFF (GPIO32) */
    int btn = digitalRead(PIN_BTN_PID);
    if (g_prev_btn == HIGH && btn == LOW) {
        g_pid_enabled = !g_pid_enabled;
        if (!g_pid_enabled) g_integral = 0.0f;
        Serial.printf("[PID-TFT] Tombol PID ditekan -> %s\n", g_pid_enabled ? "AKTIF" : "MATI");
    }
    g_prev_btn = btn;

    /* 3. Baca kedua probe DS18B20 & relai pengaman F5 */
    float tm = g_t_milk, tp = g_t_plate;
    bool ok_m = read_ds18b20(0, &tm);
    bool ok_p = read_ds18b20(1, &tp);
    g_temp_ok = ok_m && ok_p;
    if (ok_m) g_t_milk = tm;
    if (ok_p) g_t_plate = tp;
    g_trip_safe = (digitalRead(PIN_TRIP_SAFE) == LOW);

    /* 4. Hitung kontroler PID diskret (dt = 1.0 s) */
    g_error = g_setpoint - g_t_milk;
    float d_meas = g_t_milk - g_prev_t_milk; /* Derivative-on-measurement (bebas derivative kick) */
    g_prev_t_milk = g_t_milk;

    g_relay_on = (g_pid_enabled && g_trip_safe && g_temp_ok);
    float out_pct = 0.0f;

    if (g_relay_on) {
        g_term_p = g_kp * g_error;
        g_term_d = -g_kd * d_meas;

        float raw_no_i = g_term_p + (g_ki * g_integral) + g_term_d;
        bool sat_hi = (raw_no_i >= 100.0f && g_error > 0.0f);
        bool sat_lo = (raw_no_i <= 0.0f && g_error < 0.0f);
        if (!sat_hi && !sat_lo && fabsf(g_error) < 5.0f && g_t_plate < g_t_plate_max) {
            g_integral = clampf(g_integral + g_error * 1.0f, -60.0f, 120.0f);
        }
        g_term_i = clampf(g_ki * g_integral, -25.0f, 55.0f);

        out_pct = clampf(g_term_p + g_term_i + g_term_d, 0.0f, 100.0f);

        /* Batas pengaman suhu pelat sebelum mencapai F5 trip */
        if (g_t_plate >= g_t_plate_max) {
            out_pct = 0.0f;
        } else if (g_t_plate > (g_t_plate_max - 4.0f)) {
            float scale = (g_t_plate_max - g_t_plate) / 4.0f;
            out_pct *= clampf(scale, 0.0f, 1.0f);
        }
    } else {
        g_term_p = 0.0f;
        g_term_i = 0.0f;
        g_term_d = 0.0f;
        g_integral = 0.0f;
    }

    g_duty = out_pct / 100.0f;
    g_stable = (g_relay_on && fabsf(g_error) <= 0.5f && fabsf(d_meas) <= 0.15f);

    digitalWrite(PIN_RELAY_HEATER, g_relay_on ? HIGH : LOW);
    ledcWrite(PIN_HEATER_PLATE, (uint32_t)lroundf(g_duty * (float)PWM_MAX_DUTY));
    digitalWrite(LED_BUILTIN, (g_duty > 0.05f) ? HIGH : LOW);

    /* 5. Simpan riwayat untuk grafik tren */
    if (g_hist_count < HIST_LEN) {
        g_hist_milk[g_hist_count] = g_t_milk;
        g_hist_plate[g_hist_count] = g_t_plate;
        g_hist_sp[g_hist_count] = g_setpoint;
        g_hist_pwm[g_hist_count] = out_pct;
        g_hist_count++;
    } else {
        memmove(g_hist_milk, g_hist_milk + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_plate, g_hist_plate + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_sp, g_hist_sp + 1, sizeof(float) * (HIST_LEN - 1));
        memmove(g_hist_pwm, g_hist_pwm + 1, sizeof(float) * (HIST_LEN - 1));
        g_hist_milk[HIST_LEN - 1] = g_t_milk;
        g_hist_plate[HIST_LEN - 1] = g_t_plate;
        g_hist_sp[HIST_LEN - 1] = g_setpoint;
        g_hist_pwm[HIST_LEN - 1] = out_pct;
    }

    /* 6. Perbarui tampilan ST7796S secara cepat */
    refresh_dynamic_ui();

    /* 7. Log ringkas ke Serial Monitor */
    if (!g_temp_ok) {
        Serial.println("[PID-TFT] GALAT: Probe DS18B20 (GPIO4) putus -> heater dimatikan!");
    } else if (!g_trip_safe) {
        Serial.printf("[PID-TFT] F5 TRIP! T_pelat=%.2f C | T_susu=%.2f C -> PWM=0%%\n", g_t_plate, g_t_milk);
    } else {
        Serial.printf("[PID-TFT] %s | SP=%4.1f C | T_susu=%5.2f C | T_plt=%5.2f C | PWM=%3.0f%% (P=%+.1f I=%+.1f D=%+.1f)\n",
                      current_state_name(), g_setpoint, g_t_milk, g_t_plate, out_pct, g_term_p, g_term_i, g_term_d);
    }
}
