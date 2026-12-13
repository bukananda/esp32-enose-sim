# Simulasi ESP32 - Platform Digital Twin Electronic Nose Mutu Susu Mentah

Platform web simulasi dan *digital twin* serta firmware **ESP32-WROOM-32E-N8** untuk perangkat *electronic nose* 4 kanal sensor gas MOS guna skrining mutu susu mentah.

Firmware ditulis menggunakan sintaks resmi **Arduino-ESP32** (`setup()`, `loop()`, `Wire`, `HTTPClient`, `Serial`, `pinMode`, `digitalWrite`, `ledcAttach`, `ledcWrite`) yang berjalan di atas lapisan kompatibilitas **ESP-IDF v5.x** dan aturan perangkat keras **Datasheet ESP32-WROOM-32 V2.9**. Dengan arsitektur ini, kode firmware yang sama dapat diverifikasi di simulator lokal terlebih dahulu sebelum di-upload langsung ke papan ESP32 fisik.

---

## Fitur Saat Ini

- **Kanvas Pengkabelan Interaktif (Web SVG):**
  - Katalog 19 komponen elektronik: `ESP32-WROOM-32E-N8` (visual PCB detail lengkap dengan LED `PWR` merah & `D2` biru aktif), catu daya `12V/5V/3.3V/Vref`, 4 sensor gas MOS (`MQ-135`, `MQ-3B`, `TGS2602`, `TGS2620`), `2x ADS1115`, `2x SHT31`, `3x DS18B20`, `DS3231`, `LCD 20x4 I2C`, `TFT LCD 4.0" ST7796S (320x480 SPI)` dengan render framebuffer langsung, LED, tombol tekan, sakelar tutup reed, relai trip panas `F5`, pemanas pelat/sel, pompa udara, dan katup `AirTAC V1/V2`.
  - Routing kabel ortogonal dengan *waypoint* manual, geser segmen tengah, multi-seleksi kotak (*marquee*), Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), menu klik kanan ala Draw.io, serta simpan/muat `diagram.json`.
  - **Netlist Fisik Nyata:** mencabut kabel daya, GND, I2C (`SDA`/`SCL`), SPI (`SCK`/`MOSI`/`MISO`/`CS`/`DC`/`RST`/`LED`), 1-Wire (`DQ`), tutup reed, atau relai trip benar-benar memicu kondisi galat/NACK/layar padam/sinyal 0 V di firmware ESP32.
- **Model Komponen Berbasis Datasheet Resmi (`component/`):**
  - **Layar TFT (`component/display/`):** `Sitronix ST7796S` (Datasheet V1.0, 2014/11) - emulator register penuh Command Table 1 & Command Table 2 (termasuk gerbang `CSCON 0xF0`), identifikasi silikon `RDID4 0xD3 -> 0x7796`, framebuffer `320x480` GRAM, antarmuka 4-Line SPI (`CSX`/`DCX`/`SCL`/`SDA`/`SDO`), rotasi `MADCTL` (`MY`/`MX`/`MV`/`BGR`), format warna 16/18/24-bit (`COLMOD`), mode 8-warna (`IDMON`), inversi (`INVON`), model arus & daya, serta ekspor frame PNG murni Python.
  - **Sensor (`component/sensors/`):** 4 sensor gas MOS (`Winsen MQ135 v1.4`, `Winsen MQ-3B v1.5`, `Figaro TGS2602`, `Figaro TGS2620`) mencakup kurva log-log `Rs/R0 vs ppm`, *cross-sensitivity* multi-gas berbasis penjumlahan konduktansi, koreksi suhu & kelembapan 2D (*bilinear*), dinamika respons naik & pemulihan dua tahap, pembagi `Rb = 7,87 kOhm` + `15k/22k`, serta kuantisasi `ADS1115` 16-bit, dilengkapi `DS18B20` (1-Wire + CRC-8 Dallas), `SHT31` (I2C + CRC-8), dan `DS3231` (I2C BCD).
- **Panel Konfigurasi Lingkungan (Kiri Atas Kanvas):**
  - Mode aliran pneumatik (mengikuti pompa + katup `V2` + tutup cawan) dan mode `Paparan Langsung` (untuk uji sensor satuan).
  - Preset cepat (`Bersih`, `Baik`, `Marjinal`, `Buruk`, `Kustom`), slider 5 gas udara (`NH3`, `Etanol`, `H2S`, `VOC`, `Toluena` dalam `ppm`), suhu ruang, suhu susu, kelembapan (`RH %`), serta tombol tutup cawan, trip `F5`, dan jaringan web daring/luring.
- **Serial Monitor 115200 Baud & Tab Testing Modular:**
  - Log boot ROM ESP32, keluaran `Serial.print/printf`, dan CLI interaktif (`help`, `status`, `sensor`, `mulai`, `kembali`, `atas`, `bawah`, `step <n>`, `susu`, `tutup`, `trip`, `web`, `reset`).
  - Auto-discovery modul uji di folder `testing/*/` (tersedia `blink`, `mq135` dengan kompensasi SHT31 untuk kelembapan Bandung `>= 70% RH` pada `NH3` & `Toluena`, serta `st7796s` untuk uji layar TFT 4.0" 480x320 RGB565 + gambar `image/cat.jpg`).
- **Firmware Utama Lengkap (`firmware/`):**
  - Mesin keadaan 7 state + `GALAT` (`SIAP` -> `PILIH_KODE` -> `PERIKSA_SUHU` -> `BACA_PAPARAN` -> `INFERENSI_SIMPAN` -> `BILAS` -> `BERSIHKAN`), ekstraksi 25 fitur, inferensi daring HTTP dengan *fallback* model Regresi Logistik lokal, dan antrean luring ring-buffer 64 catatan + CRC-16 CCITT.

## Rencana Pengembangan Platform Web

- **Visualisasi 3D Interaktif:** tampilan 3D bodi alat, ruang sampel susu, jalur pneumatik, dan tata letak komponen elektronik di dalamnya.
- **Dasbor Metrik Machine Learning:** visualisasi fitur 4 sensor gas, probabilitas kelas (`Baik` / `Marjinal` / `Buruk`), *confusion matrix*, akurasi validasi, serta riwayat pengujian.
- **Modul Uji Sensor Tambahan:** uji satuan `MQ-3B`, `TGS2602`, `TGS2620`, `DS18B20`, dan `SHT31` di tab `Testing`.

---

## Arsitektur Sistem

```
+-------------------------------------------------------------------+
|  Sketch & Modul Firmware (Arduino-ESP32: .ino / .cpp)             |
|  firmware/  |  testing/blink/  |  testing/mq135/  |  testing/st7796s/
+-------------------------------------------------------------------+
                                 |
                                 v
+-------------------------------------------------------------------+
|  Lapisan Kompatibilitas ESP-IDF v5.x + Datasheet WROOM-32 V2.9    |
|  esp_idf_sim/ (Arduino.h, Wire.h, SPI.h, HTTPClient.h,            |
|  driver/gpio, ledc, i2c_master, spi_master, onewire_bus)          |
+-------------------------------------------------------------------+
                                 | ctypes (.so)
                                 v
+-------------------------------------------------------------------+
|  Mesin Simulasi Python (engine/ + component/)                     |
|  Netlist Union-Find -> Fisika Termal & Gas -> Sensor & TFT GRAM   |
+-------------------------------------------------------------------+
                                 | HTTP JSON API
                                 v
+-------------------------------------------------------------------+
|  Platform Web Interaktif (web/server.py + web/index.html)         |
|  Kanvas Pengkabelan + Panel Lingkungan + Serial Monitor + Testing |
+-------------------------------------------------------------------+
```

---

## Struktur Direktori

```
simulasi_esp32/
├── component/
│   ├── actuators/
│   │   ├── __init__.py         # Ekspor paket modul aktuator
│   │   ├── heater_cell.py      # Model fisika termal & anti-kondensasi ruang sel sensor
│   │   ├── heater_plate.py     # Model fisika listrik & perpindahan panas pelat -> susu
│   │   └── relay.py            # Model relai daya SPDT & relai pengaman panas F5
│   ├── display/
│   │   ├── __init__.py         # Ekspor paket modul layar
│   │   └── st7796s.py          # Model Sitronix ST7796S V1.0 (320x480 TFT, SPI, GRAM)
│   ├── power/
│   │   ├── __init__.py         # Ekspor paket modul sumber daya
│   │   └── psu.py              # Model catu daya multi-rel 12V/5V/3,3V + Vref, droop & CC/OCP
│   └── sensors/
│       ├── base_mos.py         # Kelas dasar fisika sensor MOS (SnO2)
│       ├── mq135.py            # Model Winsen MQ-135 v1.4
│       ├── mq3b.py             # Model Winsen MQ-3B v1.5
│       ├── tgs2602.py          # Model Figaro TGS2602
│       ├── tgs2620.py          # Model Figaro TGS2620
│       ├── ads1115.py          # Model ADC 16-bit ADS1115
│       ├── ds18b20.py          # Model probe suhu 1-Wire DS18B20
│       └── sht31.py            # Model sensor suhu & RH I2C SHT31
├── diagrams/
│   └── milk_enose_full.json    # Preset rangkaian lengkap (29 komponen, 90 kabel)
├── engine/
│   ├── components.py           # Katalog 19 komponen & peta pin fisik
│   ├── esp32_runtime.py        # Jembatan ctypes Python <-> shared library firmware (.so)
│   ├── netlist.py              # Solver topologi kabel (Union-Find) & protokol I2C/SPI/1-Wire/GPIO
│   └── plant_physics.py        # Model termal 4-node, aliran gas headspace, & 7 objek sensor
├── esp_idf_sim/
│   ├── include/                # Header Arduino-ESP32 & ESP-IDF v5.x (Arduino.h, Wire.h, SPI.h, dll.)
│   └── src/                    # Runtime deterministik ESP32 & titik masuk setup()/loop()
├── firmware/
│   ├── milk_enose.ino          # Sketch utama sistem 4 sensor gas (Arduino-ESP32)
│   ├── board_pins.h            # Peta pin ESP32 & alamat I2C
│   ├── sensor.cpp / .h         # Driver ADS1115 x2, DS18B20 x3, SHT31 x2, DS3231, reed, F5
│   ├── actuator.cpp / .h       # Driver PWM pemanas (LEDC), pompa, dan katup V1/V2
│   ├── ui_panel.cpp / .h       # Driver LCD 20x4 (0x27), 3 LED indikator, & 4 tombol
│   ├── gas_features.cpp / .h   # Ekstraksi 20 fitur gas + 5 kovariat
│   ├── fallback_model.cpp / .h # Model Regresi Logistik lokal (float32)
│   ├── web_client.cpp / .h     # Klien HTTP (inferensi & kirim catatan)
│   ├── offline_queue.cpp / .h  # Ring buffer 64 catatan + CRC-16 CCITT
│   ├── fsm.cpp / .h            # Mesin keadaan 7 state + GALAT
│   └── Makefile                # Build libesp32_fw.so
├── image/
│   └── cat.jpg                 # Aset gambar uji untuk modul testing/st7796s
├── testing/
│   ├── blink/                  # Uji blink sederhana (blink.ino + diagram.json)
│   ├── heater_cell/            # Uji fisika Heater Cell & anti-kondensasi (PSU DC + Relai + SHT31 + F5)
│   ├── heater_plate/           # Uji fisika Heater Plate -> Susu (PSU DC + Relai + DS18B20 + F5)
│   ├── mq135/                  # Uji MQ-135 + ADS1115 + SHT31 Bandung >=70% RH (NH3 & Toluena)
│   ├── pid_tft/                # Uji PID Heater Plate + grafik tren TFT ST7796S + panel target suhu kanan
│   └── st7796s/                # Uji TFT 4.0" ST7796S SPI + tombol GANTI (cat.jpg <-> nyan_cat.mp4)
├── videos/
│   └── nyan_cat.mp4            # Aset video uji (dikonversi ke frame RGB565 untuk testing/st7796s)
├── web/
│   ├── index.html              # Antarmuka kanvas web, panel Lingkungan, & Serial Monitor
│   └── server.py               # Server HTTP lokal (tanpa dependensi eksternal)
└── test_tahap2.py              # Suite 5 pengujian terpadu otomatis
```

---

## Prasyarat

Proyek ini tidak memerlukan paket Python tambahan (cukup pustaka standar Python 3):

- **Linux** (direkomendasikan)
- `gcc`, `g++` (C++17), dan `make`
- `python3` (>= 3.9)

---

## Cara Build & Menjalankan

### 1. Kompilasi Firmware Utama & Modul Testing

Jalankan dari dalam direktori `simulasi_esp32/`:

```bash
make -C firmware clean all
make -C testing/blink clean all
make -C testing/heater_cell clean all
make -C testing/heater_plate clean all
make -C testing/mq135 clean all
make -C testing/pid_tft clean all
make -C testing/st7796s clean all
```

Seluruh target dikompilasi dengan `-Wall -Wextra -Werror` dan menghasilkan file `.so` lokal (`libesp32_fw.so`, `libblink_fw.so`, `libheater_cell_fw.so`, `libheater_plate_fw.so`, `libmq135_fw.so`, `libpid_tft_fw.so`, `libst7796s_fw.so`).

### 2. Jalankan Pengujian Terpadu (Opsional tapi Dianjurkan)

```bash
python3 test_tahap2.py
```

Pengujian ini memverifikasi 5 skenario otomatis:
1. Siklus penuh 7 state untuk susu `baik` (daring), `marjinal` (daring), dan `buruk` (luring + pemulihan antrean CRC-16).
2. Cabut kabel LED indikator hijau (`GPIO13`).
3. Cabut kabel sakelar tutup reed (`GPIO18`) -> masuk state `GALAT: TUTUP`.
4. Cabut kabel I2C `SDA` pada `ADS1115 #1` (`GPIO21`) -> masuk state `GALAT: SENSOR ADC`.
5. Cabut kabel 1-Wire `DS18B20` (`GPIO4`) -> masuk state `GALAT: SENSOR SUHU`.

Anda juga dapat menguji masing-masing model sensor dan layar secara mandiri:

```bash
python3 component/sensors/mq135.py
python3 component/sensors/mq3b.py
python3 component/sensors/tgs2602.py
python3 component/sensors/tgs2620.py
python3 component/display/st7796s.py
python3 component/actuators/heater_cell.py
python3 component/actuators/heater_plate.py
python3 component/actuators/relay.py
python3 component/power/psu.py
```

### 3. Jalankan Web Simulator

```bash
python3 web/server.py 8765
```

Lalu buka browser ke:

```
http://127.0.0.1:8765
```

---

## Panduan Singkat Penggunaan Web Simulator

- **Navigasi & Seleksi Kanvas:**
  - **Klik kiri** pada komponen/kabel untuk memilih; seret area kosong dengan klik kiri untuk *marquee multi-select* (`Shift` untuk tambah/kurangi seleksi, `Ctrl+A` pilih semua).
  - **Klik tengah (tombol scroll) + seret** untuk menggeser kanvas (*pan*); **scroll** untuk *zoom*.
  - **Klik kanan** membuka menu konteks (`Delete`, `Cut`, `Copy`, `Paste`, `Copy as Image`, `Copy as SVG`, `Duplicate`, `Lock/Unlock`).
  - `Ctrl+Z` / `Ctrl+Y` untuk Undo dan Redo.
- **Pengkabelan:**
  - Klik satu pin untuk mulai menarik kabel, klik ruang kosong untuk menambah *waypoint* (`Backspace` membatalkan *waypoint* terakhir), lalu klik pin tujuan.
  - Seret segmen tengah kabel yang sudah ada untuk menggeser jalur; klik ganda segmen kabel untuk menambahkan belokan baru.
- **Rangkaian Lengkap & Tab Testing:**
  - Muat preset rangkaian lengkap (29 komponen, 90 kabel), lalu klik **`Jalankan`** atau ketik perintah di Serial Monitor (`status`, `sensor`, `mulai`, `step 30`, `susu buruk`, dll.).
  - Klik **`Testing ▾`** untuk berpindah ke modul uji mandiri seperti **`Blink LED`** atau **`Uji Sensor MQ-135 + SHT31 Bandung`**.
- **Panel Lingkungan (Kiri Atas):**
  - Klik chip **`Lingkungan`** untuk mengatur mode gas, preset udara/susu, slider `NH3`, `Etanol`, `H2S`, `VOC`, `Toluena`, suhu ruang/susu, kelembapan (`RH %`), tutup cawan, trip `F5`, dan status server web.

---

## Menambah Modul Uji Baru di `testing/`

Server web mendeteksi modul uji secara otomatis. Cukup buat folder baru `testing/<nama_uji>/` berisi:

1. `<nama_uji>.ino` - sketch Arduino-ESP32 (`setup()` dan `loop()`).
2. `diagram.json` - rangkaian komponen dan kabel.
3. `meta.json` - metadata (`id`, `name`, `description`, `lib`, dan opsional `default_env`).
4. `Makefile` - mengompilasi ke `lib<nama_uji>_fw.so` (dapat menyalin pola dari `testing/blink/Makefile` atau `testing/mq135/Makefile`).

---

## Implementasi ke ESP32 Fisik

File sketch di `firmware/` (beserta modul `.cpp`/`.h`), `testing/blink/blink.ino`, dan `testing/mq135/mq135_test.ino` menggunakan API standar **Arduino-ESP32** (`Arduino.h`, `Wire.h`, `HTTPClient.h`). Untuk menanam ke papan **ESP32-WROOM-32E-N8** nyata:

1. Buka sketch di **Arduino IDE** (dengan *board package* `esp32` v3.x) atau **PlatformIO**.
2. Pilih board **ESP32 Dev Module** (`8 MB Flash`) dan port serial yang sesuai.
3. Untuk firmware utama, tambahkan inisialisasi koneksi `WiFi.begin(...)` pada `setup()` serta sesuaikan `WEB_SERVER_BASE_URL` di `firmware/board_pins.h` dengan alamat IP server lokal.
4. Kompilasi dan upload ke papan ESP32.
