/*
 * testing/ml_4sensor/ml_4sensor_test.ino
 * Uji Machine Learning Real-Time pada 4 Sensor Bau (Arduino-ESP32)
 *
 * Perangkat keras yang dibaca secara nyata melalui bus I2C & SPI:
 *   - ADS1115 #1 (0x48): AIN0 = MQ-135 (NH3/Tol/VOC), AIN1 = MQ-3B (Etanol)
 *   - ADS1115 #2 (0x49): AIN0 = TGS2602 (H2S/NH3/VOC), AIN1 = TGS2620 (Etanol/VOC)
 *   - SHT31      (0x45): Suhu & Kelembapan aktual ruang sensor
 *   - TFT ST7796S (VSPI): Dasbor 480x320 RGB565 menampilkan 4 bar sensor + hasil ML live
 *
 * Inferensi Machine Learning:
 *   Mengirim payload fitur JSON ke endpoint `/api/v1/ml_infer` lewat HTTPClient.
 *   Pada simulator, endpoint ini otomatis menjalankan model plug-in aktif di folder
 *   `testing/ml_4sensor/` (atau `testing/ml_4sensor/models/`) yang bisa diganti kapan saja.
 */
#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <HTTPClient.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ==================== Pemetaan Pin ==================== */
#define PIN_SDA          21
#define PIN_SCL          22

#define PIN_TFT_SCK      18
#define PIN_TFT_MISO     19
#define PIN_TFT_MOSI     23
#define PIN_TFT_CS       5
#define PIN_TFT_RST      17
#define PIN_TFT_DC       16
#define PIN_TFT_LED      15

#define ADS1_ADDR        0x48
#define ADS2_ADDR        0x49

#define TFT_W            480
#define TFT_H            320

/* Konstanta rangkaian pembagi: Rb = 7,87 kOhm + pembagi 15k/22k ke ADS1115 */
static const float VC_VOLT      = 5.0f;
static const float RL_KOHM      = 7.87f;
static const float DIVIDER_GAIN = 22.0f / 37.0f;
static const float R0_NOM[4]    = { 44.0f, 38.0f, 35.0f, 52.5f };

/* Warna RGB565 */
#define C_BG             0x08A3  /* #0F172A */
#define C_CARD           0x18E5  /* #1E293B */
#define C_BORDER         0x31C9  /* #334155 */
#define C_DARKBAR        0x10A4
#define C_WHITE          0xFFFF
#define C_MUTED          0x94B2
#define C_CYAN           0x3E7F
#define C_GREEN          0x262B
#define C_YELLOW         0xFE60
#define C_ORANGE         0xFD20
#define C_RED            0xF9A6
#define C_BLUE           0x3B9F
#define C_PURPLE         0xA2DF

/* ==================== State Sensor & Inferensi ML ==================== */
static uint16_t g_rdid4 = 0;
static uint32_t g_tick = 0;

static float g_v_adc[4] = {0.0f, 0.0f, 0.0f, 0.0f};
static float g_rs[4]    = {44.0f, 38.0f, 35.0f, 52.5f};
static float g_y[4]     = {0.0f, 0.0f, 0.0f, 0.0f};
static float g_t_cell   = 22.0f;
static float g_rh_cell  = 78.0f;
static bool  g_gas_ok   = false;
static bool  g_sht_ok   = false;
static bool  g_ml_ok    = false;

static int   g_pred_id = 0;
static char  g_pred_name[32] = "MENUNGGU";
static char  g_model_name[48] = "Memuat...";
static char  g_model_arch[24] = "-";
static float g_conf = 0.0f;
static float g_latency_ms = 0.0f;
static float g_probs[4] = {0.25f, 0.25f, 0.25f, 0.25f};
static char  g_class_names[4][16] = {"BERSIH", "BAIK", "MARJINAL", "BURUK"};

static float clampf(float v, float lo, float hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

/* ==================== Font 5x7 & Driver ST7796S ==================== */
static void get_glyph_5x7(char c, uint8_t cols[5]) {
    if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
    memset(cols, 0, 5);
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
        case '.': { const uint8_t g[5]={0x00,0x60,0x60,0x00,0x00}; memcpy(cols,g,5); break; }
        case ':': { const uint8_t g[5]={0x00,0x36,0x36,0x00,0x00}; memcpy(cols,g,5); break; }
        case '-': { const uint8_t g[5]={0x08,0x08,0x08,0x08,0x08}; memcpy(cols,g,5); break; }
        case '+': { const uint8_t g[5]={0x08,0x08,0x3E,0x08,0x08}; memcpy(cols,g,5); break; }
        case '/': { const uint8_t g[5]={0x20,0x10,0x08,0x04,0x02}; memcpy(cols,g,5); break; }
        case '%': { const uint8_t g[5]={0x23,0x13,0x08,0x64,0x62}; memcpy(cols,g,5); break; }
        case '=': { const uint8_t g[5]={0x14,0x14,0x14,0x14,0x14}; memcpy(cols,g,5); break; }
        case '(': { const uint8_t g[5]={0x00,0x1C,0x22,0x41,0x00}; memcpy(cols,g,5); break; }
        case ')': { const uint8_t g[5]={0x00,0x41,0x22,0x1C,0x00}; memcpy(cols,g,5); break; }
        case '_': { const uint8_t g[5]={0x40,0x40,0x40,0x40,0x40}; memcpy(cols,g,5); break; }
        default: break;
    }
}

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
    uint8_t ca[4] = {(uint8_t)(x0 >> 8), (uint8_t)(x0 & 0xFF), (uint8_t)(x1 >> 8), (uint8_t)(x1 & 0xFF)};
    uint8_t ra[4] = {(uint8_t)(y0 >> 8), (uint8_t)(y0 & 0xFF), (uint8_t)(y1 >> 8), (uint8_t)(y1 & 0xFF)};
    tft_write_cmd_data(0x2A, ca, 4);
    tft_write_cmd_data(0x2B, ra, 4);
    tft_write_cmd(0x2C);
}

static void tft_fill_rect(int x, int y, int w, int h, uint16_t color) {
    if (w <= 0 || h <= 0) return;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > TFT_W) w = TFT_W - x;
    if (y + h > TFT_H) h = TFT_H - y;
    if (w <= 0 || h <= 0) return;

    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + w - 1), (uint16_t)(y + h - 1));
    static uint8_t chunk[2048];
    uint8_t hi = (uint8_t)(color >> 8), lo = (uint8_t)(color & 0xFF);
    int total = w * h;
    int fill_n = (total < 1024) ? total : 1024;
    for (int i = 0; i < fill_n; i++) {
        chunk[i * 2] = hi;
        chunk[i * 2 + 1] = lo;
    }
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, HIGH);
    while (total > 0) {
        int batch = (total < 1024) ? total : 1024;
        SPI.writeBytes(chunk, (uint32_t)(batch * 2));
        total -= batch;
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_draw_box(int x, int y, int w, int h, uint16_t bg, uint16_t border) {
    tft_fill_rect(x, y, w, h, bg);
    tft_fill_rect(x, y, w, 1, border);
    tft_fill_rect(x, y + h - 1, w, 1, border);
    tft_fill_rect(x, y, 1, h, border);
    tft_fill_rect(x + w - 1, y, 1, h, border);
}

static void tft_draw_text(int x, int y, const char *s, uint16_t fg, uint16_t bg, int scale) {
    if (!s || !*s) return;
    int len = (int)strlen(s);
    int char_w = 6 * scale;
    int total_w = len * char_w;
    int total_h = 7 * scale;
    static uint8_t tbuf[460 * 28 * 2];
    if (total_w > 460) {
        len = 460 / char_w;
        total_w = len * char_w;
    }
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

static void tft_draw_bar(int x, int y, int w, int h, float frac, uint16_t fg, uint16_t bg) {
    frac = clampf(frac, 0.0f, 1.0f);
    int fw = (int)lroundf((float)w * frac);
    if (fw > 0) tft_fill_rect(x, y, fw, h, fg);
    if (fw < w) tft_fill_rect(x + fw, y, w - fw, h, bg);
}

static uint16_t tft_read_rdid4(void) {
    uint8_t tx[4] = {0, 0, 0, 0};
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

    uint8_t cs1 = 0xC3; tft_write_cmd_data(0xF0, &cs1, 1);
    uint8_t cs2 = 0x96; tft_write_cmd_data(0xF0, &cs2, 1);
    uint8_t mad = 0x20; tft_write_cmd_data(0x36, &mad, 1); /* Landscape 480x320 RGB */
    uint8_t col = 0x55; tft_write_cmd_data(0x3A, &col, 1); /* RGB565 */
    uint8_t d1  = 0x3C; tft_write_cmd_data(0xF0, &d1, 1);
    uint8_t d2  = 0x69; tft_write_cmd_data(0xF0, &d2, 1);
    tft_write_cmd(0x29); /* DISPON */
    delay(20);

    g_rdid4 = tft_read_rdid4();
}

/* ==================== Driver I2C: ADS1115 & SHT31 ==================== */
static bool ads1115_read_ch(uint8_t addr, uint8_t ch, int16_t *out_raw) {
    uint8_t mux_hi = (uint8_t)(0xC3 | ((ch & 0x03) << 4)); /* Single-shot, +/-4.096V */
    Wire.beginTransmission(addr);
    Wire.write(0x01);
    Wire.write(mux_hi);
    Wire.write(0x83);
    if (Wire.endTransmission(true) != 0) return false;

    Wire.beginTransmission(addr);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) return false;

    if (Wire.requestFrom(addr, (size_t)2) != 2) return false;
    uint8_t msb = (uint8_t)Wire.read();
    uint8_t lsb = (uint8_t)Wire.read();
    *out_raw = (int16_t)((msb << 8) | lsb);
    return true;
}

static bool sht31_try_read(uint8_t addr, float *out_t, float *out_rh) {
    Wire.beginTransmission(addr);
    Wire.write(0x2C);
    Wire.write(0x06);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(addr, (size_t)6) != 6) return false;
    uint8_t b[6];
    for (int i = 0; i < 6; i++) b[i] = (uint8_t)Wire.read();
    uint16_t raw_t  = (uint16_t)((b[0] << 8) | b[1]);
    uint16_t raw_rh = (uint16_t)((b[3] << 8) | b[4]);
    *out_t  = -45.0f + 175.0f * ((float)raw_t / 65535.0f);
    *out_rh = 100.0f * ((float)raw_rh / 65535.0f);
    return true;
}

/* ==================== Parser JSON Ringkas untuk Respons ML ==================== */
static bool json_extract_float(const char *js, const char *key, float *out) {
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\":", key);
    const char *p = strstr(js, pat);
    if (!p) return false;
    p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    *out = (float)atof(p);
    return true;
}

static bool json_extract_str(const char *js, const char *key, char *out, size_t max_len) {
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\":", key);
    const char *p = strstr(js, pat);
    if (!p) return false;
    p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    if (*p != '"') return false;
    p++;
    size_t i = 0;
    while (*p && *p != '"' && i + 1 < max_len) {
        out[i++] = *p++;
    }
    out[i] = '\0';
    return true;
}

static void json_extract_probs(const char *js, float out_probs[4]) {
    const char *p = strstr(js, "\"probs\":");
    if (!p) return;
    p = strchr(p, '[');
    if (!p) return;
    p++;
    for (int i = 0; i < 4; i++) {
        while (*p == ' ' || *p == ',') p++;
        if (!*p || *p == ']') break;
        char *endp = nullptr;
        out_probs[i] = strtof(p, &endp);
        if (endp == p) break;
        p = endp;
    }
}

/* ==================== Render UI TFT ST7796S ==================== */
static uint16_t class_color(int cid) {
    switch (cid) {
        case 0: return C_CYAN;    /* Bersih */
        case 1: return C_GREEN;   /* Baik */
        case 2: return C_YELLOW;  /* Marjinal */
        case 3: return C_RED;     /* Buruk */
        default: return C_PURPLE;
    }
}

static void draw_static_layout(void) {
    tft_fill_rect(0, 0, TFT_W, TFT_H, C_BG);
    /* Header */
    tft_fill_rect(0, 0, TFT_W, 42, C_CARD);
    tft_fill_rect(0, 42, TFT_W, 2, C_BLUE);
    tft_draw_text(12, 8,  "ML 4-SENSOR BAU (E-NOSE)", C_WHITE, C_CARD, 2);
    tft_draw_text(12, 28, "MQ135  MQ3B  TGS2602  TGS2620 + SHT31", C_MUTED, C_CARD, 1);

    /* Kartu kiri: 4 Sensor Bau */
    tft_draw_box(12, 54, 224, 212, C_CARD, C_BORDER);
    tft_draw_text(22, 62, "PEMBACAAN 4 SENSOR (RS / Y%)", C_CYAN, C_CARD, 1);

    /* Kartu kanan: Hasil Klasifikasi ML */
    tft_draw_box(246, 54, 222, 212, C_CARD, C_BORDER);
    tft_draw_text(256, 62, "PREDIKSI MACHINE LEARNING", C_YELLOW, C_CARD, 1);

    /* Footer */
    tft_draw_box(12, 274, 456, 36, C_CARD, C_BORDER);
}

static void refresh_dynamic_ui(void) {
    char buf[96];

    /* Waktu di kanan header */
    snprintf(buf, sizeof(buf), "T=%4lus", (unsigned long)g_tick);
    tft_draw_text(384, 12, buf, C_CYAN, C_CARD, 2);

    /* Kiri: 4 sensor bar */
    static const char *SNAMES[4] = {"MQ-135 ", "MQ-3B  ", "TGS2602", "TGS2620"};
    static const uint16_t SCOLS[4] = {C_CYAN, C_GREEN, C_ORANGE, C_PURPLE};
    for (int i = 0; i < 4; i++) {
        int ry = 82 + i * 38;
        int y_pct = (int)lroundf(clampf(g_y[i], 0.0f, 1.0f) * 100.0f);
        snprintf(buf, sizeof(buf), "%s %5.1fk  Y=%3d%%", SNAMES[i], g_rs[i], y_pct);
        tft_draw_text(22, ry, buf, C_WHITE, C_CARD, 1);
        tft_draw_bar(22, ry + 13, 202, 12, clampf(g_y[i], 0.0f, 1.0f), SCOLS[i], C_DARKBAR);
    }

    /* Info SHT31 di bagian bawah kartu kiri */
    snprintf(buf, sizeof(buf), "SHT31: %4.1fC  RH=%4.1f%%  %s",
             g_t_cell, g_rh_cell, g_sht_ok ? "OK " : "DEF");
    tft_draw_text(22, 240, buf, C_MUTED, C_CARD, 1);

    /* Kanan: Lencana kelas prediksi besar */
    uint16_t col = g_ml_ok ? class_color(g_pred_id) : C_RED;
    tft_draw_box(256, 78, 202, 54, C_BG, col);
    snprintf(buf, sizeof(buf), "%-10.10s", g_ml_ok ? g_pred_name : "ERROR");
    tft_draw_text(266, 86, buf, col, C_BG, 2);
    snprintf(buf, sizeof(buf), "CONF:%5.1f%%  %.2fMS ", g_conf * 100.0f, g_latency_ms);
    tft_draw_text(266, 114, buf, C_WHITE, C_BG, 1);

    /* Kanan: 4 probabilitas kelas */
    for (int c = 0; c < 4; c++) {
        int py = 142 + c * 28;
        int pct = (int)lroundf(clampf(g_probs[c], 0.0f, 1.0f) * 100.0f);
        snprintf(buf, sizeof(buf), "%-8.8s %3d%%", g_class_names[c], pct);
        tft_draw_text(256, py, buf, (c == g_pred_id && g_ml_ok) ? class_color(c) : C_MUTED, C_CARD, 1);
        tft_draw_bar(256, py + 11, 202, 9, g_probs[c], class_color(c), C_DARKBAR);
    }

    /* Footer: nama model aktif */
    snprintf(buf, sizeof(buf), "MODEL: %-36.36s", g_model_name);
    tft_draw_text(22, 282, buf, C_WHITE, C_CARD, 1);
    snprintf(buf, sizeof(buf), "ARCH: %-14.14s | ADS:%s | RDID4:0X%04X",
             g_model_arch, g_gas_ok ? "OK " : "ERR", g_rdid4);
    tft_draw_text(22, 296, buf, C_MUTED, C_CARD, 1);
}

/* ==================== Ekspor Status JSON untuk Panel Web ==================== */
extern "C" int fw_get_status_json(char *buf, int buf_len) {
    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"last_class\":%d,\"last_class_name\":\"%s\","
        "\"last_source\":\"ML_PLUGGABLE\",\"last_model_ver\":\"%s\","
        "\"probs\":[%.4f,%.4f,%.4f,%.4f],\"purge_dev_pct\":0,"
        "\"sensor\":{\"rs\":[%.2f,%.2f,%.2f,%.2f],\"v_adc\":[%.3f,%.3f,%.3f,%.3f],"
        "\"y\":[%.4f,%.4f,%.4f,%.4f],\"t_milk\":%.2f,\"t_plate\":%.2f,\"t_cell\":%.2f,"
        "\"rh_hs\":%.1f,\"rh_cell\":%.1f,\"gas_valid\":%s,\"temp_valid\":true,"
        "\"rh_valid\":%s,\"lid_safe\":true,\"trip_safe\":true},"
        "\"ml\":{\"ok\":%s,\"class_id\":%d,\"class_name\":\"%s\",\"confidence\":%.4f,"
        "\"latency_ms\":%.3f,\"model_name\":\"%s\",\"architecture\":\"%s\","
        "\"probs\":[%.4f,%.4f,%.4f,%.4f],\"rdid4\":\"0x%04X\"}}",
        g_ml_ok ? g_pred_name : "ML_ERR",
        g_pred_id,
        (unsigned long)g_tick,
        (unsigned long)g_tick,
        g_gas_ok ? "" : "ADS1115_NACK",
        g_pred_id,
        g_pred_name,
        g_model_arch,
        g_probs[0], g_probs[1], g_probs[2], g_probs[3],
        g_rs[0], g_rs[1], g_rs[2], g_rs[3],
        g_v_adc[0], g_v_adc[1], g_v_adc[2], g_v_adc[3],
        g_y[0], g_y[1], g_y[2], g_y[3],
        g_t_cell, g_t_cell, g_t_cell,
        g_rh_cell, g_rh_cell,
        g_gas_ok ? "true" : "false",
        g_sht_ok ? "true" : "false",
        g_ml_ok ? "true" : "false",
        g_pred_id,
        g_pred_name,
        g_conf,
        g_latency_ms,
        g_model_name,
        g_model_arch,
        g_probs[0], g_probs[1], g_probs[2], g_probs[3],
        g_rdid4
    );
}

/* ==================== Setup & Loop Arduino-ESP32 ==================== */
void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, LOW);

    Wire.begin(PIN_SDA, PIN_SCL, 100000U);
    tft_init_st7796s();
    draw_static_layout();
    refresh_dynamic_ui();

    Serial.printf("[ML-4S] Siap! ADS1115 (0x48/0x49) + SHT31 (0x45) + TFT ST7796S (RDID4=0x%04X)\n", g_rdid4);
    Serial.println("[ML-4S] Inferensi plug-in aktif -> taruh/ganti file model di testing/ml_4sensor/");
}

void loop() {
    delay(1000);
    g_tick++;

    /* 1. Baca 4 kanal ADC dari 2 chip ADS1115 */
    int16_t raw[4] = {0, 0, 0, 0};
    bool ok0 = ads1115_read_ch(ADS1_ADDR, 0, &raw[0]); /* MQ-135 */
    bool ok1 = ads1115_read_ch(ADS1_ADDR, 1, &raw[1]); /* MQ-3B */
    bool ok2 = ads1115_read_ch(ADS2_ADDR, 0, &raw[2]); /* TGS2602 */
    bool ok3 = ads1115_read_ch(ADS2_ADDR, 1, &raw[3]); /* TGS2620 */
    g_gas_ok = ok0 && ok1 && ok2 && ok3;

    for (int i = 0; i < 4; i++) {
        float v_adc = ((float)raw[i] * 4.096f) / 32768.0f;
        if (v_adc < 0.0f) v_adc = 0.0f;
        g_v_adc[i] = v_adc;
        if (v_adc > 0.01f) {
            float v_rl = v_adc / DIVIDER_GAIN;
            if (v_rl > VC_VOLT - 0.02f) v_rl = VC_VOLT - 0.02f;
            g_rs[i] = RL_KOHM * (VC_VOLT - v_rl) / v_rl;
        } else {
            g_rs[i] = R0_NOM[i];
        }
        g_y[i] = clampf((R0_NOM[i] - g_rs[i]) / R0_NOM[i], -0.25f, 0.995f);
    }

    /* 2. Baca suhu & kelembapan aktual dari SHT31 */
    float tc = 22.0f, rh = 78.0f;
    g_sht_ok = sht31_try_read(0x45, &tc, &rh) || sht31_try_read(0x44, &tc, &rh);
    g_t_cell = tc;
    g_rh_cell = rh;

    /* 3. Kirim fitur 4 sensor ke mesin ML plug-in (/api/v1/ml_infer) */
    char req[512];
    snprintf(
        req, sizeof(req),
        "{\"rs_kohm\":[%.3f,%.3f,%.3f,%.3f],\"r0_kohm\":[%.1f,%.1f,%.1f,%.1f],"
        "\"v_adc\":[%.4f,%.4f,%.4f,%.4f],\"t_cell_c\":%.2f,\"rh_cell_pct\":%.2f,"
        "\"gas_valid\":%s,\"sht_valid\":%s}",
        g_rs[0], g_rs[1], g_rs[2], g_rs[3],
        R0_NOM[0], R0_NOM[1], R0_NOM[2], R0_NOM[3],
        g_v_adc[0], g_v_adc[1], g_v_adc[2], g_v_adc[3],
        g_t_cell, g_rh_cell,
        g_gas_ok ? "true" : "false",
        g_sht_ok ? "true" : "false"
    );

    HTTPClient http;
    http.begin("/api/v1/ml_infer");
    http.setTimeout(2000);
    int code = http.POST(req);
    if (code == 200) {
        String body = http.getString();
        const char *js = body.c_str();
        float cid_f = 0.0f;
        g_ml_ok = (strstr(js, "\"ok\": true") != nullptr || strstr(js, "\"ok\":true") != nullptr);
        if (json_extract_float(js, "class_id", &cid_f)) g_pred_id = (int)lroundf(cid_f);
        json_extract_str(js, "class_name", g_pred_name, sizeof(g_pred_name));
        json_extract_str(js, "model_name", g_model_name, sizeof(g_model_name));
        json_extract_str(js, "architecture", g_model_arch, sizeof(g_model_arch));
        json_extract_float(js, "confidence", &g_conf);
        json_extract_float(js, "latency_ms", &g_latency_ms);
        json_extract_probs(js, g_probs);
    } else {
        g_ml_ok = false;
        snprintf(g_pred_name, sizeof(g_pred_name), "HTTP_%d", code);
    }
    http.end();

    digitalWrite(LED_BUILTIN, (g_tick % 2) ? HIGH : LOW);
    refresh_dynamic_ui();

    /* 4. Log telemetri ringkas ke Serial Monitor */
    if (!g_gas_ok) {
        Serial.printf("[ML-4S] #%03lu GALAT: ADS1115 (0x48/0x49) NACK - cek kabel I2C & 3V3!\n", (unsigned long)g_tick);
    } else {
        Serial.printf(
            "[ML-4S] #%03lu Rs=[%4.1f, %4.1f, %4.1f, %4.1f]k | %4.1fC %2.0f%% -> Pred: %-8s (%5.1f%%) | %s\n",
            (unsigned long)g_tick, g_rs[0], g_rs[1], g_rs[2], g_rs[3],
            g_t_cell, g_rh_cell, g_pred_name, g_conf * 100.0f, g_model_name
        );
    }
}
