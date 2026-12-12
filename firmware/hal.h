/*
 * hal.h - Hardware Abstraction Layer tingkat ESP32 (ESP-IDF style)
 * Proyek  : TA2627.01.001 - Skrining Mutu Setoran Susu Mentah (E-Nose 4 Kanal Konsep C)
 * Pinout  : Mengikuti peta pin utama ESP32 dan alamat I2C/ADC sistem e-nose.
 *
 * Arsitektur:
 *   - Seluruh modul driver (sensor.c, actuator.c, ui_panel.c, web_client.c, fsm.c, main.c)
 *     HANYA memanggil fungsi di hal.h (GPIO, LEDC PWM, I2C raw bytes, 1-Wire scratchpad, HTTP).
 *   - Pada simulasi SIL / Wokwi lokal : ditautkan dengan hal_sim.c (terhubung ke netlist Python).
 *   - Pada perangkat keras ESP32 TA II: cukup ganti hal_sim.c dengan hal_esp32.c (ESP-IDF).
 */
#ifndef HAL_H
#define HAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* ==================== Peta Pin ESP32 DevKit V1 (E-Nose 4 Kanal) ==================== */
#define ESP32_GPIO_MAX          39

#define PIN_I2C_SDA             21  /* I2C0 SDA 100 kHz sisi 3,3 V */
#define PIN_I2C_SCL             22  /* I2C0 SCL 100 kHz sisi 3,3 V */
#define PIN_ONEWIRE_DQ          4   /* 1-Wire 3,3 V, pull-up eksternal 4,7 kOhm (3x DS18B20) */
#define PIN_HEATER_PLATE        25  /* LEDC PWM MOSFET pelat pemanas (via relai izin F5) */
#define PIN_HEATER_CELL         26  /* LEDC PWM MOSFET pemanas sel sensor (via relai izin F5) */
#define PIN_PUMP                27  /* Pompa diafragma udara (aktif HIGH) */
#define PIN_VALVE_V1            17  /* Katup AirTAC V1 udara bersih / bilas (aktif HIGH) */
#define PIN_VALVE_V2            23  /* Katup AirTAC V2 gas cawan / paparan (aktif HIGH) */
#define PIN_LED_GREEN           13  /* LED Hijau  - Baik (eksklusif) */
#define PIN_LED_YELLOW          14  /* LED Kuning - Marjinal (eksklusif) */
#define PIN_LED_RED             16  /* LED Merah  - Buruk (eksklusif) */
#define PIN_BTN_START           32  /* Tombol Mulai   (NO ke GND, pull-up eksternal 10 kOhm) */
#define PIN_BTN_BACK            33  /* Tombol Kembali (NO ke GND, pull-up eksternal 10 kOhm) */
#define PIN_BTN_UP              34  /* Tombol Atas    (input-only, pull-up eksternal 10 kOhm) */
#define PIN_BTN_DOWN            35  /* Tombol Bawah   (input-only, pull-up eksternal 10 kOhm) */
#define PIN_LID_SAFE            18  /* Sakelar tutup reed (aktif rendah: 0=aman, 1=terbuka/putus) */
#define PIN_TRIP_SAFE           19  /* Sinyal izin pengaman F5 (aktif rendah: 0=aman, 1=trip/putus) */

/* ==================== Alamat I2C 7-bit (E-Nose 4 Kanal) ==================== */
#define I2C_PORT_0              0
#define I2C_CLK_100KHZ          100000U

#define I2C_ADDR_ADS1115_1      0x48  /* ADDR=GND: A0=MQ-135, A1=MQ-3B, A2=Vref 5V */
#define I2C_ADDR_ADS1115_2      0x49  /* ADDR=VDD: A0=TGS2602, A1=TGS2620 */
#define I2C_ADDR_SHT31_HS       0x44  /* SHT31 headspace di atas cawan susu */
#define I2C_ADDR_SHT31_CELL     0x45  /* SHT31 ruang sel sensor */
#define I2C_ADDR_LCD_PCF8574    0x27  /* LCD 20x4 (lewat level shifter BSS138) */
#define I2C_ADDR_RTC_DS3231     0x68  /* RTC DS3231 sisi 3,3 V */

/* ==================== Kanal LEDC PWM ESP32 ==================== */
#define LEDC_CH_HEATER_PLATE    0
#define LEDC_CH_HEATER_CELL     1
#define LEDC_PWM_FREQ_HZ        1000U
#define LEDC_PWM_RES_BITS       10    /* Resolusi 10-bit: 0..1023 */
#define LEDC_PWM_MAX_DUTY       1023U

/* ==================== Kode Status HAL (mirip esp_err_t) ==================== */
typedef enum {
    HAL_OK = 0,
    HAL_ERR_INVALID_PIN = -1,
    HAL_ERR_INPUT_ONLY = -2,
    HAL_ERR_NO_INTERNAL_PU = -3,
    HAL_ERR_I2C_NACK = -4,
    HAL_ERR_BUS_DISCONNECTED = -5,
    HAL_ERR_TIMEOUT = -6,
    HAL_ERR_HTTP = -7
} HalErr;

typedef enum {
    HAL_GPIO_INPUT = 0,
    HAL_GPIO_OUTPUT = 1
} HalGpioMode;

typedef enum {
    HAL_PULL_NONE = 0,
    HAL_PULL_UP = 1,
    HAL_PULL_DOWN = 2
} HalPullMode;

/* ==================== 1. GPIO (mirip driver/gpio.h) ==================== */
/* Memeriksa batasan perangkat keras asli ESP32 (GPIO34-39 input-only & tanpa pull-up internal) */
HalErr hal_gpio_config(int gpio_num, HalGpioMode mode, HalPullMode pull);
HalErr hal_gpio_set_level(int gpio_num, int level);
int    hal_gpio_get_level(int gpio_num);

/* ==================== 2. LEDC PWM (mirip driver/ledc.h) ==================== */
HalErr hal_ledc_setup(int channel, int gpio_num, uint32_t freq_hz, int resolution_bits);
HalErr hal_ledc_set_duty(int channel, uint32_t duty);

/* ==================== 3. I2C Master Raw Byte (mirip driver/i2c.h) ==================== */
HalErr hal_i2c_init(int port, int sda_gpio, int scl_gpio, uint32_t clk_hz);
HalErr hal_i2c_write(int port, uint8_t addr_7bit, const uint8_t *tx, size_t tx_len);
HalErr hal_i2c_read(int port, uint8_t addr_7bit, uint8_t *rx, size_t rx_len);
HalErr hal_i2c_write_read(
    int port,
    uint8_t addr_7bit,
    const uint8_t *tx,
    size_t tx_len,
    uint8_t *rx,
    size_t rx_len
);

/* ==================== 4. 1-Wire Bus DS18B20 (GPIO4) ==================== */
HalErr hal_onewire_init(int gpio_num);
int    hal_onewire_reset(int gpio_num); /* 1 = presence pulse terdeteksi, 0 = bus putus */
HalErr hal_onewire_read_scratchpad(int gpio_num, int device_index, uint8_t scratchpad[9]);

/* ==================== 5. Waktu, Wi-Fi/HTTP & Serial Log ==================== */
uint64_t hal_millis(void);
void     hal_log(const char *tag, const char *fmt, ...);

/* Mengembalikan kode status HTTP (mis. 200, 401, 403) atau <0 bila jaringan/web putus */
int hal_http_post(
    const char *path,
    const char *json_body,
    char *resp_buf,
    size_t resp_max
);

/* ==================== Antarmuka Pengikatan Simulator (Khusus hal_sim.c) ==================== */
#ifdef HAL_SIM_BUILD
typedef struct {
    void (*gpio_config)(int gpio_num, int mode, int pull);
    void (*gpio_write)(int gpio_num, int level);
    int  (*gpio_read)(int gpio_num);
    void (*ledc_setup)(int channel, int gpio_num, uint32_t freq_hz, int res_bits);
    void (*ledc_set_duty)(int channel, uint32_t duty);
    int  (*i2c_init)(int port, int sda_gpio, int scl_gpio, uint32_t clk_hz);
    int  (*i2c_transfer)(
        int port,
        uint8_t addr_7bit,
        const uint8_t *tx,
        int tx_len,
        uint8_t *rx,
        int rx_len
    );
    int  (*onewire_reset)(int gpio_num);
    int  (*onewire_read_scratchpad)(int gpio_num, int device_index, uint8_t *scratchpad_9);
    uint64_t (*millis)(void);
    void (*log_msg)(const char *tag, const char *msg);
    int  (*http_post)(const char *path, const char *json_body, char *resp_buf, int resp_max);
    int  (*spi_init)(int host, int sck_gpio, int miso_gpio, int mosi_gpio, int cs_gpio, uint32_t clk_hz);
    int  (*spi_transfer)(int host, const uint8_t *tx, uint8_t *rx, int len);
} HalSimCallbacks;

void hal_sim_bind(const HalSimCallbacks *callbacks);
#endif

#endif /* HAL_H */
