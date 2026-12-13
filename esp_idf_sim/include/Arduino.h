/*
 * Arduino.h - Wrapper Tipis Arduino-ESP32 di atas ESP-IDF v5.x (esp_idf_sim)
 *
 * Memungkinkan sketsa standar Arduino (setup(), loop(), pinMode(), digitalWrite(),
 * digitalRead(), delay(), millis(), Serial.println()) berjalan langsung di simulator
 * dengan penegakan penuh spesifikasi Datasheet ESP32-WROOM-32 V2.9 (GPIO6-11, GPIO34-39,
 * strapping pins, dan pin EN) sekaligus 100% siap di-upload lewat Arduino IDE / PlatformIO.
 */
#ifndef ESP_IDF_SIM_ARDUINO_H
#define ESP_IDF_SIM_ARDUINO_H

#include "driver/gpio.h"
#include "driver/ledc.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef __cplusplus
#include <string>
#endif

#define LOW             0
#define HIGH            1

#define INPUT           0x01
#define OUTPUT          0x03
#define INPUT_PULLUP    0x05
#define INPUT_PULLDOWN  0x09

#ifndef LED_BUILTIN
#define LED_BUILTIN     2  /* LED biru D2 bawaan ESP32-WROOM-32 DevKit V1 */
#endif

static inline void pinMode(uint8_t pin, uint8_t mode) {
    gpio_config_t cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.pin_bit_mask = (pin < 40) ? (1ULL << pin) : 0ULL;
    cfg.intr_type = GPIO_INTR_DISABLE;

    if (mode == OUTPUT) {
        cfg.mode = GPIO_MODE_OUTPUT;
        cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    } else if (mode == INPUT_PULLUP) {
        cfg.mode = GPIO_MODE_INPUT;
        cfg.pull_up_en = GPIO_PULLUP_ENABLE;
        cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    } else if (mode == INPUT_PULLDOWN) {
        cfg.mode = GPIO_MODE_INPUT;
        cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        cfg.pull_down_en = GPIO_PULLDOWN_ENABLE;
    } else {
        cfg.mode = GPIO_MODE_INPUT;
        cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    }
    gpio_config(&cfg);
}

static inline void digitalWrite(uint8_t pin, uint8_t val) {
    gpio_set_level((gpio_num_t)pin, val ? 1U : 0U);
}

static inline int digitalRead(uint8_t pin) {
    return gpio_get_level((gpio_num_t)pin);
}

static inline void delay(uint32_t ms) {
    vTaskDelay(pdMS_TO_TICKS(ms));
}

static inline unsigned long millis(void) {
    return (unsigned long)(esp_timer_get_time() / 1000LL);
}

static inline unsigned long micros(void) {
    return (unsigned long)esp_timer_get_time();
}

#ifdef __cplusplus
/* API PWM resmi arduino-esp32 v3.x (ledcAttach / ledcWrite) */
bool ledcAttach(uint8_t pin, uint32_t freq, uint8_t resolution);
bool ledcWrite(uint8_t pin, uint32_t duty);

/* Wrapper String kompatibel Arduino (berbasis std::string) */
class String {
public:
    String() = default;
    String(const char *s) : s_(s ? s : "") {}
    String(const std::string &s) : s_(s) {}
    const char *c_str() const { return s_.c_str(); }
    size_t length() const { return s_.size(); }
    int indexOf(const char *needle) const {
        if (!needle) return -1;
        size_t pos = s_.find(needle);
        return (pos == std::string::npos) ? -1 : (int)pos;
    }
    String &operator+=(const char *rhs) { if (rhs) s_ += rhs; return *this; }
    String &operator+=(const String &rhs) { s_ += rhs.s_; return *this; }
    friend String operator+(const String &a, const String &b) { return String(a.s_ + b.s_); }
    friend String operator+(const String &a, const char *b) { return String(a.s_ + (b ? b : "")); }
private:
    std::string s_;
};

class HardwareSerialSim {
public:
    void begin(unsigned long baud) {
        baud_ = baud;
        buf_len_ = 0;
        buf_[0] = '\0';
        clear_rx_();
        esp_log_write_sim(ESP_LOG_INFO, "SERIAL", "UART0 aktif pada %lu baud", baud_);
    }

    int available() const {
        return (int)((rx_head_ + RX_CAP - rx_tail_) % RX_CAP);
    }

    int read() {
        if (rx_head_ == rx_tail_) return -1;
        uint8_t b = (uint8_t)rx_buf_[rx_tail_];
        rx_tail_ = (rx_tail_ + 1) % RX_CAP;
        return (int)b;
    }

    String readStringUntil(char terminator) {
        std::string out;
        while (available() > 0) {
            int ch = read();
            if (ch < 0 || (char)ch == terminator) break;
            if ((char)ch != '\r') out.push_back((char)ch);
        }
        return String(out);
    }

    void clear_rx_() {
        rx_head_ = 0;
        rx_tail_ = 0;
    }

    void feed_rx_(const char *s) {
        if (!s) return;
        for (size_t i = 0; s[i] != '\0'; i++) {
            size_t next = (rx_head_ + 1) % RX_CAP;
            if (next == rx_tail_) break; /* penuh */
            rx_buf_[rx_head_] = s[i];
            rx_head_ = next;
        }
    }

    void print(const char *s) {
        if (!s) return;
        append_(s);
    }
    void print(int v) {
        char tmp[32];
        snprintf(tmp, sizeof(tmp), "%d", v);
        append_(tmp);
    }
    void print(unsigned long v) {
        char tmp[32];
        snprintf(tmp, sizeof(tmp), "%lu", v);
        append_(tmp);
    }
    void print(double v, int digits = 2) {
        char tmp[32];
        snprintf(tmp, sizeof(tmp), "%.*f", digits, v);
        append_(tmp);
    }

    void println(const char *s = "") {
        if (s && s[0]) append_(s);
        flush_();
    }
    void println(int v) { print(v); flush_(); }
    void println(unsigned long v) { print(v); flush_(); }
    void println(double v, int digits = 2) { print(v, digits); flush_(); }

    void printf(const char *fmt, ...) {
        char tmp[256];
        va_list ap;
        va_start(ap, fmt);
        vsnprintf(tmp, sizeof(tmp), fmt, ap);
        va_end(ap);
        size_t n = strlen(tmp);
        if (n > 0 && tmp[n - 1] == '\n') {
            tmp[n - 1] = '\0';
            append_(tmp);
            flush_();
        } else {
            append_(tmp);
        }
    }

private:
    static const size_t RX_CAP = 512;
    unsigned long baud_ = 115200;
    char buf_[320] = {0};
    size_t buf_len_ = 0;
    char rx_buf_[RX_CAP] = {0};
    size_t rx_head_ = 0;
    size_t rx_tail_ = 0;

    void append_(const char *s) {
        size_t n = strlen(s);
        size_t avail = (sizeof(buf_) - 1) - buf_len_;
        if (n > avail) n = avail;
        if (n > 0) {
            memcpy(buf_ + buf_len_, s, n);
            buf_len_ += n;
            buf_[buf_len_] = '\0';
        }
    }

    void flush_() {
        esp_log_write_sim(ESP_LOG_INFO, "SERIAL", "%s", buf_);
        buf_len_ = 0;
        buf_[0] = '\0';
    }
};

extern HardwareSerialSim Serial;

void setup(void);
void loop(void);
#endif /* __cplusplus */

#endif /* ESP_IDF_SIM_ARDUINO_H */
