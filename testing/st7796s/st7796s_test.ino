/*
 * st7796s_test.ino - Uji Layar TFT 4.0" Sitronix ST7796S (480x320, 4-Line SPI)
 *                    dengan 2 Layar (Foto image/cat.jpg <-> Video videos/nyan_cat.mp4)
 *
 * Menggunakan sintaks resmi Arduino-ESP32 (<Arduino.h>, <SPI.h>) sehingga dapat langsung
 * dijalankan di simulator web lokal maupun di-upload ke ESP32-WROOM-32E-N8 fisik.
 *
 * Koneksi Pin:
 *   - SCK  : GPIO18  | MISO : GPIO19 (baca RDID4 0x7796) | MOSI : GPIO23
 *   - CS   : GPIO5   | RST  : GPIO17 | DC : GPIO16 | LED : GPIO4
 *   - Tombol GANTI Layar : GPIO15 (NO ke GND, INPUT_PULLUP)
 */
#include <Arduino.h>
#include <SPI.h>
#include <stdio.h>
#include <string.h>
#include "cat_image.h"
#include "nyan_video.h"

#define PIN_TFT_SCK     18
#define PIN_TFT_MISO    19
#define PIN_TFT_MOSI    23
#define PIN_TFT_CS      5
#define PIN_TFT_RST     17
#define PIN_TFT_DC      16
#define PIN_TFT_LED     4
#define PIN_BTN_SWITCH  15

#define TFT_W           480
#define TFT_H           320

/* Warna RGB565 */
#define C_BG            0x08A3  /* Navy gelap #0F172A */
#define C_CARD          0x18E5  /* Slate gelap #1E293B */
#define C_BORDER        0x39E9  /* Abu biru #334155 */
#define C_WHITE         0xFFFF
#define C_MUTED         0x94B2
#define C_CYAN          0x3E7F
#define C_GREEN         0x262B
#define C_YELLOW        0xFE60
#define C_RED           0xF9A6
#define C_BLUE          0x3B9F
#define C_MAGENTA       0xE2BF
#define C_BLACK         0x0000

/* Font bitmap 5x7 ASCII ringkas */
static void get_glyph_5x7(char c, uint8_t cols[5]) {
    if (c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
    static const uint8_t SPACE[5] = {0x00, 0x00, 0x00, 0x00, 0x00};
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
        case '_': { const uint8_t g[5]={0x40,0x40,0x40,0x40,0x40}; memcpy(cols,g,5); break; }
        case '/': { const uint8_t g[5]={0x20,0x10,0x08,0x04,0x02}; memcpy(cols,g,5); break; }
        case '|': { const uint8_t g[5]={0x00,0x00,0x7F,0x00,0x00}; memcpy(cols,g,5); break; }
        case '>': { const uint8_t g[5]={0x41,0x22,0x14,0x08,0x00}; memcpy(cols,g,5); break; }
        case '(': { const uint8_t g[5]={0x00,0x1C,0x22,0x41,0x00}; memcpy(cols,g,5); break; }
        case ')': { const uint8_t g[5]={0x00,0x41,0x22,0x1C,0x00}; memcpy(cols,g,5); break; }
        default: break;
    }
}

/* ==================== Driver 4-Line SPI ST7796S (Sesuai Datasheet V1.0) ==================== */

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

static uint16_t tft_read_id4(void) {
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.transfer(0xD3); /* RDID4 -> [dummy, 0x00, 0x77, 0x96] */
    digitalWrite(PIN_TFT_DC, HIGH);
    (void)SPI.transfer(0x00);
    (void)SPI.transfer(0x00);
    uint8_t hi = SPI.transfer(0x00);
    uint8_t lo = SPI.transfer(0x00);
    digitalWrite(PIN_TFT_CS, HIGH);
    return (uint16_t)(((uint16_t)hi << 8) | lo);
}

static void tft_set_window(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
    uint8_t caset[4] = { (uint8_t)(x0 >> 8), (uint8_t)(x0 & 0xFF), (uint8_t)(x1 >> 8), (uint8_t)(x1 & 0xFF) };
    uint8_t raset[4] = { (uint8_t)(y0 >> 8), (uint8_t)(y0 & 0xFF), (uint8_t)(y1 >> 8), (uint8_t)(y1 & 0xFF) };
    tft_write_cmd_data(0x2A, caset, 4); /* CASET */
    tft_write_cmd_data(0x2B, raset, 4); /* RASET */
}

static void tft_fill_rect(int x, int y, int w, int h, uint16_t color) {
    if (w <= 0 || h <= 0) return;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > TFT_W) w = TFT_W - x;
    if (y + h > TFT_H) h = TFT_H - y;
    if (w <= 0 || h <= 0) return;

    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + w - 1), (uint16_t)(y + h - 1));
    uint8_t px[2] = { (uint8_t)(color >> 8), (uint8_t)(color & 0xFF) };
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(0x2C); /* RAMWR */
    digitalWrite(PIN_TFT_DC, HIGH);
    SPI.writePattern(px, 2, (uint32_t)w * (uint32_t)h);
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_draw_bitmap_rgb565(int x, int y, int w, int h, const uint16_t *rgb565) {
    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + w - 1), (uint16_t)(y + h - 1));
    static uint8_t row_buf[TFT_W * 2];
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(0x2C); /* RAMWR */
    digitalWrite(PIN_TFT_DC, HIGH);
    for (int row = 0; row < h; row++) {
        const uint16_t *src = rgb565 + row * w;
        for (int col = 0; col < w; col++) {
            uint16_t v = src[col];
            row_buf[col * 2]     = (uint8_t)(v >> 8);
            row_buf[col * 2 + 1] = (uint8_t)(v & 0xFF);
        }
        SPI.writeBytes(row_buf, (uint32_t)w * 2U);
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

/* Menampilkan frame video RGB565 dengan upscale 3x (160x96 -> 480x288 layar penuh) */
static void tft_draw_video_frame_3x(int x, int y, int src_w, int src_h, const uint16_t *rgb565) {
    int dst_w = src_w * 3;
    int dst_h = src_h * 3;
    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + dst_w - 1), (uint16_t)(y + dst_h - 1));
    static uint8_t row_buf[TFT_W * 2];
    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(0x2C); /* RAMWR */
    digitalWrite(PIN_TFT_DC, HIGH);
    for (int row = 0; row < src_h; row++) {
        const uint16_t *src = rgb565 + row * src_w;
        for (int col = 0; col < src_w; col++) {
            uint8_t hi = (uint8_t)(src[col] >> 8);
            uint8_t lo = (uint8_t)(src[col] & 0xFF);
            int o = col * 6;
            row_buf[o]     = hi; row_buf[o + 1] = lo;
            row_buf[o + 2] = hi; row_buf[o + 3] = lo;
            row_buf[o + 4] = hi; row_buf[o + 5] = lo;
        }
        /* Kirim baris yang sama 3 kali untuk skala vertikal 3x tajam (pixel-art) */
        SPI.writeBytes(row_buf, (uint32_t)dst_w * 2U);
        SPI.writeBytes(row_buf, (uint32_t)dst_w * 2U);
        SPI.writeBytes(row_buf, (uint32_t)dst_w * 2U);
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_draw_text(int x, int y, const char *txt, uint16_t fg, uint16_t bg, int scale) {
    if (!txt || scale < 1) return;
    int len = (int)strlen(txt);
    int char_w = 6 * scale;
    int char_h = 7 * scale;
    int total_w = len * char_w;
    if (total_w <= 0 || x >= TFT_W || y >= TFT_H) return;
    if (x + total_w > TFT_W) total_w = TFT_W - x;
    if (y + char_h > TFT_H) char_h = TFT_H - y;

    tft_set_window((uint16_t)x, (uint16_t)y, (uint16_t)(x + total_w - 1), (uint16_t)(y + char_h - 1));
    static uint8_t line_buf[TFT_W * 2];

    digitalWrite(PIN_TFT_CS, LOW);
    digitalWrite(PIN_TFT_DC, LOW);
    SPI.write(0x2C); /* RAMWR */
    digitalWrite(PIN_TFT_DC, HIGH);

    for (int py = 0; py < char_h; py++) {
        int gy = py / scale;
        for (int px = 0; px < total_w; px++) {
            int ci = px / char_w;
            int gx = (px % char_w) / scale;
            bool on = false;
            if (ci < len && gx < 5) {
                uint8_t cols[5];
                get_glyph_5x7(txt[ci], cols);
                on = ((cols[gx] >> gy) & 0x01) != 0;
            }
            uint16_t c = on ? fg : bg;
            line_buf[px * 2]     = (uint8_t)(c >> 8);
            line_buf[px * 2 + 1] = (uint8_t)(c & 0xFF);
        }
        SPI.writeBytes(line_buf, (uint32_t)total_w * 2U);
    }
    digitalWrite(PIN_TFT_CS, HIGH);
}

static void tft_init_st7796s(void) {
    digitalWrite(PIN_TFT_RST, LOW);
    delay(20);
    digitalWrite(PIN_TFT_RST, HIGH);
    delay(50);

    tft_write_cmd(0x01); /* SWRESET */
    delay(120);
    tft_write_cmd(0x11); /* SLPOUT */
    delay(120);

    /* Buka Command Table 2 via CSCON (0xF0: 0xC3, 0x96) */
    const uint8_t unlock1[1] = { 0xC3 };
    const uint8_t unlock2[1] = { 0x96 };
    tft_write_cmd_data(0xF0, unlock1, 1);
    tft_write_cmd_data(0xF0, unlock2, 1);

    const uint8_t dic[1] = { 0x01 };
    const uint8_t doca[8] = { 0x40, 0x8A, 0x00, 0x00, 0x29, 0x19, 0xA5, 0x33 };
    const uint8_t frm1[2] = { 0xA0, 0x10 };
    tft_write_cmd_data(0xB4, dic, 1);
    tft_write_cmd_data(0xE8, doca, 8);
    tft_write_cmd_data(0xB1, frm1, 2);

    /* Kunci kembali Command Table 2 */
    const uint8_t lock1[1] = { 0x3C };
    const uint8_t lock2[1] = { 0x69 };
    tft_write_cmd_data(0xF0, lock1, 1);
    tft_write_cmd_data(0xF0, lock2, 1);

    const uint8_t madctl[1] = { 0x20 }; /* MV=1 lanskap 480x320, RGB */
    tft_write_cmd_data(0x36, madctl, 1);

    const uint8_t colmod[1] = { 0x55 }; /* 16-bit RGB565 */
    tft_write_cmd_data(0x3A, colmod, 1);

    tft_write_cmd(0x13); /* NORON */
    tft_write_cmd(0x20); /* INVOFF */
    tft_write_cmd(0x29); /* DISPON */
}

/* ==================== State 2 Layar (Foto cat.jpg <-> Video nyan_cat.mp4) ==================== */

static uint32_t g_tick = 0;
static uint16_t g_ic_id4 = 0;
static int      g_screen_mode = 0; /* 0 = Foto image/cat.jpg, 1 = Video videos/nyan_cat.mp4 */
static int      g_vid_frame = 0;
static int      g_prev_btn = HIGH;

static void render_screen_cat(void) {
    tft_fill_rect(0, 0, TFT_W, TFT_H, C_BG);
    tft_fill_rect(0, 0, TFT_W, 28, C_CARD);
    tft_fill_rect(0, 28, TFT_W, 2, C_CYAN);
    tft_draw_text(10, 8, "LAYAR 1/2: IMAGE/CAT.JPG (480X320)", C_WHITE, C_CARD, 2);

    tft_fill_rect(8, 34, CAT_IMG_W + 4, CAT_IMG_H + 4, C_BORDER);
    tft_draw_bitmap_rgb565(10, 36, CAT_IMG_W, CAT_IMG_H, CAT_IMG_RGB565);

    tft_fill_rect(300, 34, 172, 282, C_CARD);
    tft_draw_text(312, 46, "SITRONIX ST7796S", C_CYAN, C_CARD, 1);
    tft_fill_rect(310, 58, 152, 1, C_BORDER);

    char id_buf[32];
    snprintf(id_buf, sizeof(id_buf), "ID4 : 0x%04X", g_ic_id4);
    tft_draw_text(312, 68,  id_buf,              C_GREEN,  C_CARD, 1);
    tft_draw_text(312, 84,  "RES : 480x320",     C_WHITE,  C_CARD, 1);
    tft_draw_text(312, 100, "FMT : RGB565",      C_WHITE,  C_CARD, 1);
    tft_draw_text(312, 116, "FILE: CAT.JPG",     C_YELLOW, C_CARD, 1);
    tft_draw_text(312, 132, "BTN : GANTI->MP4",  C_CYAN,   C_CARD, 1);

    tft_draw_text(312, 156, "UJI WARNA RGB565:", C_MUTED, C_CARD, 1);
    const uint16_t swatches[8] = {
        C_RED, C_GREEN, C_BLUE, C_YELLOW, C_CYAN, C_MAGENTA, C_WHITE, C_BLACK
    };
    for (int i = 0; i < 8; i++) {
        int sx = 312 + (i % 4) * 38;
        int sy = 170 + (i / 4) * 28;
        tft_fill_rect(sx, sy, 32, 22, swatches[i]);
    }

    tft_fill_rect(310, 238, 152, 66, C_BG);
    tft_draw_text(320, 248, "MODE  : FOTO", C_GREEN, C_BG, 1);
    char tbuf[24];
    snprintf(tbuf, sizeof(tbuf), "TICK  :%5luS", (unsigned long)g_tick);
    tft_draw_text(320, 268, tbuf, C_WHITE, C_BG, 1);
    tft_draw_text(320, 286, "KLIK BTN GANTI", C_MUTED, C_BG, 1);
}

static void render_screen_nyan_header(void) {
    tft_fill_rect(0, 0, TFT_W, 28, C_CARD);
    tft_fill_rect(0, 28, TFT_W, 2, C_MAGENTA);
    tft_draw_text(10, 8, "LAYAR 2/2: NYAN_CAT.MP4", C_YELLOW, C_CARD, 2);
}

static void render_screen_nyan_frame(int frame_idx) {
    char fbuf[20];
    snprintf(fbuf, sizeof(fbuf), "F:%02d/%02d", frame_idx + 1, NYAN_VID_FRAMES);
    tft_draw_text(378, 8, fbuf, C_CYAN, C_CARD, 2);
    /* Gambar frame 160x96 upscale 3x -> 480x288 tepat di y=30..317 */
    tft_draw_video_frame_3x(0, 30, NYAN_VID_W, NYAN_VID_H, NYAN_VID_RGB565[frame_idx]);
    tft_fill_rect(0, 318, TFT_W, 2, C_CARD);
}

/* Status JSON khusus agar UI web tahu apakah sedang mode FOTO atau VIDEO_NYAN */
extern "C" int fw_get_status_json(char *buf, int buf_len) {
    const char *st = (g_screen_mode == 1) ? "VIDEO_NYAN" : "IMG_CAT";
    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"Arduino-ESP32\",\"state\":\"%s\","
        "\"sub_phase\":%d,\"phase_elapsed_s\":%lu,\"cycle_elapsed_s\":%lu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"\","
        "\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"ST7796S\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":false,\"rh_valid\":false,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":true,\"t_milk\":0,\"t_plate\":0,\"t_cell\":0,"
        "\"rh_hs\":0,\"rh_cell\":0,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":0,\"cell\":0,\"pump\":0,\"v1\":0,\"v2\":0},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":0,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        st,
        g_vid_frame,
        (unsigned long)g_tick,
        (unsigned long)g_tick
    );
}

void setup() {
    Serial.begin(115200);
    pinMode(LED_BUILTIN, OUTPUT);
    pinMode(PIN_TFT_CS, OUTPUT);
    pinMode(PIN_TFT_DC, OUTPUT);
    pinMode(PIN_TFT_RST, OUTPUT);
    pinMode(PIN_TFT_LED, OUTPUT);
    pinMode(PIN_BTN_SWITCH, INPUT_PULLUP);

    digitalWrite(PIN_TFT_CS, HIGH);
    digitalWrite(PIN_TFT_DC, HIGH);
    digitalWrite(PIN_TFT_RST, HIGH);
    digitalWrite(PIN_TFT_LED, HIGH);

    SPI.begin(PIN_TFT_SCK, PIN_TFT_MISO, PIN_TFT_MOSI, PIN_TFT_CS);
    SPI.beginTransaction(SPISettings(15000000U, MSBFIRST, SPI_MODE0));

    tft_init_st7796s();
    g_ic_id4 = tft_read_id4();
    g_screen_mode = 0;
    g_vid_frame = 0;
    g_tick = 0;
    g_prev_btn = HIGH;

    Serial.printf("[TFT] Init ST7796S 480x320 RGB565 selesai | RDID4=0x%04X (%s)\n",
                  g_ic_id4, (g_ic_id4 == 0x7796) ? "Sitronix ST7796S OK" : "MISO tidak terbaca");

    render_screen_cat();
    Serial.println("[TFT] Layar 1 aktif: image/cat.jpg | Klik tombol biru GANTI di kanvas (atau ketik 'ganti') untuk video nyan_cat.mp4!");
}

void loop() {
    delay(1000);
    g_tick++;
    int led_lvl = (g_tick & 1U) ? HIGH : LOW;
    digitalWrite(LED_BUILTIN, led_lvl);

    /* Deteksi penekanan tombol fisik GANTI pada GPIO15 (falling edge HIGH -> LOW) */
    int btn_now = digitalRead(PIN_BTN_SWITCH);
    if (g_prev_btn == HIGH && btn_now == LOW) {
        g_screen_mode = (g_screen_mode == 0) ? 1 : 0;
        if (g_screen_mode == 1) {
            g_vid_frame = 0;
            render_screen_nyan_header();
            render_screen_nyan_frame(g_vid_frame);
            Serial.printf("[TFT] Tombol GANTI ditekan -> Layar 2: Video videos/nyan_cat.mp4 (%d frame RGB565 480x288)\n",
                          NYAN_VID_FRAMES);
        } else {
            render_screen_cat();
            Serial.println("[TFT] Tombol GANTI ditekan -> Layar 1: Foto image/cat.jpg (280x280 RGB565)");
        }
        g_prev_btn = btn_now;
        return;
    }
    g_prev_btn = btn_now;

    if (g_screen_mode == 0) {
        char tbuf[24];
        snprintf(tbuf, sizeof(tbuf), "TICK  :%5luS", (unsigned long)g_tick);
        tft_draw_text(320, 268, tbuf, C_WHITE, C_BG, 1);
        tft_fill_rect(444, 246, 10, 10, led_lvl ? C_GREEN : C_BORDER);
    } else {
        g_vid_frame = (g_vid_frame + 1) % NYAN_VID_FRAMES;
        render_screen_nyan_frame(g_vid_frame);
        if (g_vid_frame == 0 || g_vid_frame == 12) {
            Serial.printf("[TFT] Video nyan_cat.mp4 berjalan -> frame %d/%d\n",
                          g_vid_frame + 1, NYAN_VID_FRAMES);
        }
    }
}
