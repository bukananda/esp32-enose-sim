/*
 * board_pins.h - Peta Pin & Alamat Periferal ESP32-WROOM-32E-N8 (E-Nose 4 Kanal)
 * Gaya Arduino-ESP32 (siap langsung dipakai di Arduino IDE / PlatformIO maupun simulator).
 */
#ifndef BOARD_PINS_H
#define BOARD_PINS_H

#include <Arduino.h>

/* ==================== Peta Pin ESP32 DevKit V1 (E-Nose 4 Kanal) ==================== */
#define PIN_I2C_SDA             21  /* I2C0 SDA 100 kHz sisi 3,3 V */
#define PIN_I2C_SCL             22  /* I2C0 SCL 100 kHz sisi 3,3 V */
#define I2C_CLOCK_HZ            100000U

#define PIN_ONEWIRE_DQ          4   /* 1-Wire 3,3 V, pull-up eksternal 4,7 kOhm (3x DS18B20) */

#define PIN_HEATER_PLATE        25  /* PWM MOSFET pelat pemanas (via relai pengaman F5) */
#define PIN_HEATER_CELL         26  /* PWM MOSFET pemanas sel sensor (via relai pengaman F5) */
#define PIN_PUMP                27  /* Pompa diafragma udara (aktif HIGH) */
#define PIN_VALVE_V1            17  /* Katup AirTAC V1 udara bersih / bilas */
#define PIN_VALVE_V2            23  /* Katup AirTAC V2 gas cawan / paparan */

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
#define ADDR_ADS1115_1          0x48  /* ADDR=GND: A0=MQ-135, A1=MQ-3B, A2=Vref 5V */
#define ADDR_ADS1115_2          0x49  /* ADDR=VDD: A0=TGS2602, A1=TGS2620 */
#define ADDR_SHT31_HS           0x44  /* SHT31 headspace di atas cawan susu */
#define ADDR_SHT31_CELL         0x45  /* SHT31 ruang sel sensor */
#define ADDR_LCD_PCF8574        0x27  /* LCD 20x4 (lewat level shifter BSS138) */
#define ADDR_RTC_DS3231         0x68  /* RTC DS3231 sisi 3,3 V */

/* ==================== Konfigurasi PWM Pemanas (10-bit @ 1 kHz) ==================== */
#define HEATER_PWM_FREQ_HZ      1000U
#define HEATER_PWM_RES_BITS     10
#define HEATER_PWM_MAX_DUTY     1023U

/* ==================== Endpoint Server Web (Skema 2) ==================== */
#define WEB_SERVER_BASE_URL     "http://127.0.0.1:8765"

#endif /* BOARD_PINS_H */
