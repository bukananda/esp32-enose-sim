# Simulasi ESP32 - Platform Digital Twin Electronic Nose Mutu Susu Mentah

Platform web simulasi dan *digital twin* serta firmware **ESP32-WROOM-32E-N8** untuk perangkat *electronic nose* 4 kanal sensor gas MOS guna skrining mutu susu mentah.

Firmware ditulis menggunakan sintaks resmi **Arduino-ESP32** (`setup()`, `loop()`, `Wire`, `SPI`, `HTTPClient`, `Serial`, `pinMode`, `digitalWrite`, `ledcAttach`, `ledcWrite`) yang berjalan di atas lapisan kompatibilitas **ESP-IDF v5.x** dan aturan perangkat keras **Datasheet ESP32-WROOM-32 V2.9**. Dengan arsitektur ini, kode firmware yang sama dapat diverifikasi di simulator lokal terlebih dahulu sebelum di-upload langsung ke papan ESP32 fisik.

---

## Fitur Saat Ini

- **Kanvas Pengkabelan Interaktif (Web SVG):**
  - Katalog lengkap komponen elektronik: `ESP32-WROOM-32E-N8` (visual PCB detail lengkap dengan LED `PWR` merah & `D2` biru aktif), catu daya multi-rel (`12V/5V/3.3V/Vref`), **Sumber Daya DC** (dapat diatur tegangan, arus maks, resistansi internal & mode CC/OCP), **Relai Daya SPDT**, 4 sensor gas MOS (`MQ-135`, `MQ-3B`, `TGS2602`, `TGS2620`), `2x ADS1115`, `2x SHT31`, `3x DS18B20`, `DS3231`, `LCD 20x4 I2C`, `TFT LCD 4.0" ST7796S (320x480 SPI)` dengan render framebuffer langsung, LED, tombol tekan, sakelar tutup reed, relai trip panas `F5`, pemanas pelat/sel, pompa udara 12V, dan katup solenoid `AirTAC V1/V2`.
  - **Pengkabelan & Transformasi Nyaman:** seluruh segmen kabel (termasuk segmen ujung dekat pin) dapat digeser langsung, titik *waypoint* biru dapat diseret bebas, klik ganda kabel merapikan jalur otomatis (`Clear Waypoints`), klik kanan kabel menyediakan **`Add Waypoint`**, **`Remove Waypoint`**, dan **`Clear Waypoints`**, palet warna toolbar langsung mengubah warna kabel terpilih, serta **`Rotate` (`Ctrl+R`)** & **`Flip` (`Ctrl+F`)** pada komponen dengan teks tetap tegak, multi-seleksi *marquee*, dan Undo/Redo (`Ctrl+Z` / `Ctrl+Y`).
  - **Inspektor Komponen Klik Kiri:** klik komponen daya/aktuator (`PSU DC`, `Relai`, `Heater Plate`, `Heater Cell`, `Pompa Udara`, `Katup Solenoid`, `Trip F5`) untuk mengatur parameter fisika secara real-time; panel otomatis tertutup saat komponen dihapus.
  - **Netlist Fisik Nyata:** mencabut kabel daya, GND, I2C (`SDA`/`SCL`), SPI (`SCK`/`MOSI`/`MISO`/`CS`/`DC`/`RST`/`LED`), 1-Wire (`DQ`), tutup reed, atau relai trip benar-benar memicu kondisi galat/NACK/layar padam/sinyal 0 V di firmware ESP32.
- **Model Komponen Berbasis Datasheet & Fisika Nyata (`component/`):**
  - **Aktuator & Daya (`component/actuators/`, `component/power/`):** `PowerSupply` (droop resistansi internal + proteksi CC/OCP), `ThermalSafetyRelay` & `PowerRelay`, `HeaterPlate` (perpindahan panas konduksi-konveksi ke sampel susu), `HeaterCell` (pemanasan & anti-kondensasi ruang sensor), `AirPump` (kurva P-Q pompa diafragma 12V, arus naik saat beban balik/buntu *dead-head*), dan `SolenoidValve` (koil 12V 7W NC/NO, histeresis tarik/lepas, *self-heating*, orifis aliran).
  - **Layar TFT (`component/display/`):** `Sitronix ST7796S` (Datasheet V1.0, 2014/11) - emulator register penuh Command Table 1 & 2 (`CSCON 0xF0`), identifikasi silikon `RDID4 0xD3 -> 0x7796`, framebuffer `320x480` GRAM, 4-Line SPI, `MADCTL`, `COLMOD`, `IDMON`, `INVON`, model arus/daya, serta ekspor PNG murni Python.
  - **Sensor (`component/sensors/`):** 4 sensor gas MOS (`Winsen MQ135 v1.4`, `Winsen MQ-3B v1.5`, `Figaro TGS2602`, `Figaro TGS2620`) dengan kurva log-log `Rs/R0 vs ppm`, *cross-sensitivity* multi-gas berbasis konduktansi, kompensasi suhu & kelembapan 2D (*bilinear*), dinamika respons naik & pemulihan dua tahap, pembagi `Rb = 7,87 kOhm` + `15k/22k`, dan kuantisasi `ADS1115` 16-bit, ditambah `DS18B20`, `SHT31`, dan `DS3231`.
- **Panel Konfigurasi Lingkungan Real-Time (Kiri Atas Kanvas):**
  - Kartu indikator **Kondisi Aktual (Sel & Susu)** (8 bar live: `NH3`, `Etanol`, `H2S`, `VOC`, `Toluena`, `Suhu Susu`, `Suhu Ruang Sel`, `Kelembapan Sel` + status aliran pneumatik `SAMPLING V2` / `BILAS V1` / `BUNTU` / `DIAM`).
  - Input terpisah untuk **Sumber Gas Sampel** (preset `Bersih`, `Baik`, `Marjinal`, `Buruk`, `Kustom` + 5 slider `ppm`), **Suhu Awal & Udara Luar**, mode `Aliran Pneumatik` vs `Paparan Langsung`, serta tombol tutup cawan, trip `F5`, dan jaringan web daring/luring.
- **Uji Machine Learning 4 Sensor Bau Pluggable (`testing/ml_4sensor/`):**
  - Mendukung penggantian model secara fleksibel cukup dengan menaruh file model ke folder `testing/ml_4sensor/` (atau `testing/ml_4sensor/models/`) maupun lewat tombol **`+ Unggah Model`** di browser tanpa restart server.
  - Mendukung format **`.tflite` (TensorFlow Lite FlatBuffers `TFL3`)**, **`.json`** (`mlp`, `logistic_regression`, `random_forest`, `decision_tree`, `knn`), **`.py`** (skrip plugin kustom), **`.pkl` / `.joblib`** (`scikit-learn`), dan **`.onnx`**.
  - Dilengkapi interpreter & writer **TensorFlow Lite (`TFL3`) murni Python** (`engine/tflite_pure.py`, otomatis memakai `ai_edge_litert` / `tflite_runtime` / `tensorflow.lite` bila terpasang) plus ekspor header C array byte siap-flash untuk **TFLite Micro di ESP32 fisik**.
  - **Generator Dataset 5 Tahap Noise Realistis (`dataset_generator.py`) & Pelatihan Ulang dari Web:** mengatur jumlah sampel (`160 - 8.000` sampel), preset noise (`Bersih`, `Realistis`, `Berat` mencakup *boundary overlap* log-normal, *cross-interference*, respons transien `65-100%`, drift $R_0$, serta noise ADC/ripple & jitter SHT31), dan epoch lalu melatih ulang `MLP`, `Logistic Regression`, dan `TFLite` secara langsung sambil memperbarui **Akurasi Uji, Macro-F1, dan Confusion Matrix 4x4**.
- **Serial Monitor 115200 Baud, Auto-Compile Hot-Reload & 9 Modul Testing:**
  - **Auto-Compile & Hot-Reload:** edit file `.ino` / `.cpp` / `.h` lalu klik `Reset` / `Jalankan` (atau ketik `build` di Serial Monitor) -> server otomatis menjalankan `make clean all` dan memuat biner `.so` baru ke RAM tanpa restart `server.py`.
  - **Auto-Discovery 9 Modul Testing (`testing/*/`):** `blink`, `heater_cell`, `heater_plate`, `ml_4sensor`, `mq135`, `pid_cell_tft`, `pid_tft`, `pneumatic`, dan `st7796s` (termasuk panel kanan collapsible khusus mode PID dengan grafik tren live & preset tuning, serta panel uji ML 4 sensor bau).
- **Firmware Utama Lengkap (`firmware/`):**
  - Mesin keadaan 7 state + `GALAT` (`SIAP` -> `PILIH_KODE` -> `PERIKSA_SUHU` -> `BACA_PAPARAN` -> `INFERENSI_SIMPAN` -> `BILAS` -> `BERSIHKAN`), ekstraksi 25 fitur, inferensi daring HTTP dengan *fallback* model Regresi Logistik lokal, dan antrean luring ring-buffer 64 catatan + CRC-16 CCITT.

## Rencana Pengembangan Platform Web

- **Visualisasi 3D Interaktif:** tampilan 3D bodi alat, ruang sampel susu, jalur pneumatik, dan tata letak komponen elektronik di dalamnya.
- **Modul Uji Sensor Tambahan:** uji satuan `MQ-3B`, `TGS2602`, `TGS2620`, `DS18B20`, dan `SHT31` di tab `Testing`.

---

## Arsitektur Sistem

```
+----------------------------------------------------------------------+
|  Sketch & Modul Firmware (Arduino-ESP32: .ino / .cpp)                |
|  firmware/  |  testing/{blink,mq135,st7796s,heater_*,pid_*,pneu,ml}  |
+----------------------------------------------------------------------+
                                  |
                                  v
+----------------------------------------------------------------------+
|  Lapisan Kompatibilitas ESP-IDF v5.x + Datasheet WROOM-32 V2.9       |
|  esp_idf_sim/ (Arduino.h, Wire.h, SPI.h, HTTPClient.h,               |
|  driver/gpio, ledc, i2c_master, spi_master, onewire_bus)             |
+----------------------------------------------------------------------+
                                  | ctypes (.so + auto hot-reload)
                                  v
+----------------------------------------------------------------------+
|  Mesin Simulasi & Inferensi ML Python (engine/ + component/)         |
|  Netlist Union-Find -> Fisika Termal/Pneumatik/Gas -> TFT & ML TFL3  |
+----------------------------------------------------------------------+
                                  | HTTP JSON API
                                  v
+----------------------------------------------------------------------+
|  Platform Web Interaktif (web/server.py + web/index.html)            |
|  Kanvas + Lingkungan + Inspektor + Panel PID/ML + Serial Monitor     |
+----------------------------------------------------------------------+
```

---

## Struktur Direktori

```
simulasi_esp32/
├── component/
│   ├── actuators/
│   │   ├── __init__.py               # Ekspor paket modul aktuator
│   │   ├── air_pump.py               # Model fisika pompa udara diafragma 12V (kurva P-Q, dead-head)
│   │   ├── heater_cell.py            # Model fisika termal & anti-kondensasi ruang sel sensor
│   │   ├── heater_plate.py           # Model fisika listrik & perpindahan panas pelat -> susu
│   │   ├── relay.py                  # Model relai daya SPDT & relai pengaman panas F5
│   │   └── solenoid_valve.py         # Model katup solenoid 2/2-way 12V 7W (koil, self-heating, orifis)
│   ├── display/
│   │   ├── __init__.py               # Ekspor paket modul layar
│   │   └── st7796s.py                # Model Sitronix ST7796S V1.0 (320x480 TFT, SPI, GRAM)
│   ├── power/
│   │   ├── __init__.py               # Ekspor paket modul sumber daya
│   │   └── psu.py                    # Model catu daya multi-rel & PSU DC (droop, CC/OCP)
│   └── sensors/
│       ├── base_mos.py               # Kelas dasar fisika sensor MOS (SnO2)
│       ├── mq135.py                  # Model Winsen MQ-135 v1.4
│       ├── mq3b.py                   # Model Winsen MQ-3B v1.5
│       ├── tgs2602.py                # Model Figaro TGS2602
│       ├── tgs2620.py                # Model Figaro TGS2620
│       ├── ads1115.py                # Model ADC 16-bit ADS1115
│       ├── ds18b20.py                # Model probe suhu 1-Wire DS18B20
│       └── sht31.py                  # Model sensor suhu & RH I2C SHT31
├── diagrams/
│   └── milk_enose_full.json          # Preset rangkaian lengkap (29 komponen, 90 kabel)
├── engine/
│   ├── components.py                 # Katalog komponen & peta pin fisik
│   ├── esp32_runtime.py              # Jembatan ctypes Python <-> shared library firmware (.so)
│   ├── ml_runner.py                  # Mesin inferensi ML plug-in (.tflite, .json, .py, .pkl, .onnx)
│   ├── netlist.py                    # Solver topologi kabel (Union-Find) & protokol I2C/SPI/1-Wire/GPIO
│   ├── plant_physics.py              # Model termal 4-node, pneumatik, gas headspace, & objek sensor
│   └── tflite_pure.py                # Parser, interpreter, & writer FlatBuffers TFLite (TFL3) murni Python
├── esp_idf_sim/
│   ├── include/                      # Header Arduino-ESP32 & ESP-IDF v5.x (Arduino.h, Wire.h, SPI.h, dll.)
│   └── src/                          # Runtime deterministik ESP32 & titik masuk setup()/loop()
├── firmware/
│   ├── milk_enose.ino                # Sketch utama sistem 4 sensor gas (Arduino-ESP32)
│   ├── board_pins.h                  # Peta pin ESP32 & alamat I2C
│   ├── sensor.cpp / .h               # Driver ADS1115 x2, DS18B20 x3, SHT31 x2, DS3231, reed, F5
│   ├── actuator.cpp / .h             # Driver PWM pemanas (LEDC), pompa, dan katup V1/V2
│   ├── ui_panel.cpp / .h             # Driver LCD 20x4 (0x27), 3 LED indikator, & 4 tombol
│   ├── gas_features.cpp / .h         # Ekstraksi 20 fitur gas + 5 kovariat
│   ├── fallback_model.cpp / .h       # Model Regresi Logistik lokal (float32)
│   ├── web_client.cpp / .h           # Klien HTTP (inferensi & kirim catatan)
│   ├── offline_queue.cpp / .h        # Ring buffer 64 catatan + CRC-16 CCITT
│   ├── fsm.cpp / .h                  # Mesin keadaan 7 state + GALAT
│   └── Makefile                      # Build libesp32_fw.so
├── image/
│   └── cat.jpg                       # Aset gambar uji untuk modul testing/st7796s
├── testing/
│   ├── blink/                        # Uji blink sederhana (blink.ino + diagram.json)
│   ├── heater_cell/                  # Uji fisika Heater Cell & anti-kondensasi (PSU DC + Relai + SHT31 + F5)
│   ├── heater_plate/                 # Uji fisika Heater Plate -> Susu (PSU DC + Relai + DS18B20 + F5)
│   ├── ml_4sensor/                   # Uji ML 4 sensor bau + model plug-in (.json, .tflite, .py) & generator 5-noise
│   │   ├── ml_4sensor_test.ino       # Firmware uji 4 sensor + ADS1115 x2 + SHT31 + TFT ST7796S
│   │   ├── dataset_generator.py      # Generator dataset modular 5 tahap noise realistis
│   │   ├── train_model.py            # Pelatihan & ekspor MLP JSON + LogReg + TFLite (.tflite + .h)
│   │   ├── export_tflite_keras.py    # Skrip pelatihan & konversi resmi Keras -> .tflite
│   │   ├── default_enose_mlp.json    # Model MLP utama terlatih (preset realistic)
│   │   ├── README_MODEL.md           # Panduan format fitur & cara mengganti file model ML
│   │   └── models/                   # Folder drop-in model (.tflite, .json, .py, .pkl, .joblib, .onnx)
│   ├── mq135/                        # Uji MQ-135 + ADS1115 + SHT31 Bandung >=70% RH (NH3 & Toluena)
│   ├── pid_cell_tft/                 # Uji PID Heater Cell + SHT31 + grafik T_sel/RH% di TFT ST7796S & panel kanan
│   ├── pid_tft/                      # Uji PID Heater Plate + grafik tren TFT ST7796S + panel target suhu kanan
│   ├── pneumatic/                    # Uji fisika pompa udara 12V + katup solenoid V1/V2 + relai + MQ-135
│   └── st7796s/                      # Uji TFT 4.0" ST7796S SPI + tombol GANTI (cat.jpg <-> nyan_cat.mp4)
├── videos/
│   └── nyan_cat.mp4                  # Aset video uji (dikonversi ke frame RGB565 untuk testing/st7796s)
├── web/
│   ├── index.html                    # Antarmuka kanvas web, panel Lingkungan, PID, ML, & Serial Monitor
│   └── server.py                     # Server HTTP lokal + API simulasi, auto-compile, & ML plug-in
└── test_tahap2.py                    # Suite 5 pengujian terpadu otomatis
```

---

## Prasyarat

Proyek ini tidak memerlukan paket Python tambahan (cukup pustaka standar Python 3):

- **Linux** (direkomendasikan)
- `gcc`, `g++` (C++17), dan `make`
- `python3` (>= 3.9)
- *(Opsional)* `tensorflow` / `tflite-runtime` / `scikit-learn` / `onnxruntime` hanya jika ingin memuat model biner eksternal kompleks selain `.json` / `.tflite` (`TFL3` bawaan) / `.py`.

---

## Cara Build & Menjalankan

### 1. Kompilasi Firmware Utama & Modul Testing

Jalankan dari dalam direktori `simulasi_esp32/` (catatan: `web/server.py` juga otomatis mengompilasi ulang modul yang belum dibangun atau baru diedit):

```bash
make -C firmware clean all
make -C testing/blink clean all
make -C testing/heater_cell clean all
make -C testing/heater_plate clean all
make -C testing/ml_4sensor clean all
make -C testing/mq135 clean all
make -C testing/pid_cell_tft clean all
make -C testing/pid_tft clean all
make -C testing/pneumatic clean all
make -C testing/st7796s clean all
```

Seluruh target dikompilasi dengan `-Wall -Wextra -Werror` dan menghasilkan file `.so` lokal (`libesp32_fw.so`, `libblink_fw.so`, `libheater_cell_fw.so`, `libheater_plate_fw.so`, `libml_4sensor_fw.so`, `libmq135_fw.so`, `libpid_cell_tft_fw.so`, `libpid_tft_fw.so`, `libpneumatic_fw.so`, `libst7796s_fw.so`).

### 2. Latih Ulang Model ML 4 Sensor (Opsional)

Model bawaan (`default_enose_mlp.json`, `models/enose_logreg_baseline.json`, `models/enose_4sensor_mlp.tflite`) sudah tersedia siap pakai, dan dapat dilatih ulang dari UI web maupun terminal:

```bash
python3 testing/ml_4sensor/train_model.py --noise realistic --samples 600 --epochs 100
```

Opsi `--noise` mendukung `clean`, `realistic` (default: 5 tahap noise), dan `heavy`.

### 3. Jalankan Pengujian Terpadu (Opsional tapi Dianjurkan)

```bash
python3 test_tahap2.py
```

Pengujian ini memverifikasi 5 skenario otomatis:
1. Siklus penuh 7 state untuk susu `baik` (daring), `marjinal` (daring), dan `buruk` (luring + pemulihan antrean CRC-16).
2. Cabut kabel LED indikator hijau (`GPIO13`).
3. Cabut kabel sakelar tutup reed (`GPIO18`) -> masuk state `GALAT: TUTUP`.
4. Cabut kabel I2C `SDA` pada `ADS1115 #1` (`GPIO21`) -> masuk state `GALAT: SENSOR ADC`.
5. Cabut kabel 1-Wire `DS18B20` (`GPIO4`) -> masuk state `GALAT: SENSOR SUHU`.

Anda juga dapat menguji masing-masing model komponen secara mandiri:

```bash
python3 component/sensors/mq135.py
python3 component/sensors/mq3b.py
python3 component/sensors/tgs2602.py
python3 component/sensors/tgs2620.py
python3 component/display/st7796s.py
python3 component/actuators/air_pump.py
python3 component/actuators/heater_cell.py
python3 component/actuators/heater_plate.py
python3 component/actuators/relay.py
python3 component/actuators/solenoid_valve.py
python3 component/power/psu.py
```

### 4. Jalankan Web Simulator

```bash
python3 web/server.py 8765
```

Lalu buka browser ke:

```
http://127.0.0.1:8765
```

---

## Panduan Singkat Penggunaan Web Simulator

- **Navigasi, Seleksi & Transformasi Komponen:**
  - **Klik kiri** pada komponen/kabel untuk memilih (komponen daya/aktuator membuka panel inspektor di kanan); seret area kosong dengan klik kiri untuk *marquee multi-select* (`Shift` tambah/kurangi seleksi, `Ctrl+A` pilih semua).
  - **Klik tengah (scroll) + seret** untuk menggeser kanvas (*pan*); **scroll** untuk *zoom*.
  - **`Ctrl+R` (`Rotate`)** memutar komponen `90°` searah jarum jam dan **`Ctrl+F` (`Flip`)** membalik horizontal; tersedia juga di menu klik kanan bersama `Delete`, `Cut`, `Copy`, `Paste`, `Copy as Image`, `Copy as SVG`, `Duplicate`, dan `Lock/Unlock`.
  - `Ctrl+Z` / `Ctrl+Y` untuk Undo dan Redo.
- **Pengkabelan & Waypoint:**
  - Klik satu pin untuk mulai menarik kabel, klik ruang kosong untuk menambah *waypoint* (`Backspace` membatalkan *waypoint* terakhir), lalu klik pin tujuan.
  - Seret **segmen kabel mana pun** (termasuk segmen pertama & terakhir) atau seret **titik biru waypoint** untuk membentuk jalur ortogonal rapi.
  - **Klik kanan pada kabel/titik biru** untuk `Add Waypoint`, `Remove Waypoint`, atau `Clear Waypoints`; **klik dua kali pada kabel** langsung merapikan jalur otomatis.
  - Pilih satu atau beberapa kabel lalu klik **lingkaran warna di toolbar atas** untuk mengganti warna kabel secara langsung.
- **Tab Testing, Panel PID & Uji ML 4 Sensor Bau:**
  - Klik **`Testing ▾`** untuk berpindah ke 9 modul uji mandiri (seperti `Blink LED`, `Uji Sensor MQ-135`, `Uji PID Heater Plate/Cell`, `Uji Pneumatik`, dan `Uji ML 4 Sensor Bau`).
  - Pada mode **`Uji ML 4 Sensor Bau`**, gunakan panel kanan untuk mengganti model aktif (`.tflite` / `.json` / `.py` / `.pkl` / `.onnx`), mengunggah file model baru, melihat probabilitas kelas & metrik **Confusion Matrix 4x4**, serta mengatur jumlah dataset + preset 5 noise lalu klik **`Latih Ulang Model`**.
- **Panel Lingkungan (Kiri Atas):**
  - Pantau 8 bar **Kondisi Aktual (Sel & Susu)** secara real-time, lalu ubah mode paparan gas, preset sampel, slider gas `ppm`, suhu ruang/susu, kelembapan (`RH %`), tutup cawan, trip `F5`, atau status server web.

---

## Menambah Modul Uji Baru di `testing/`

Server web mendeteksi modul uji secara otomatis. Cukup buat folder baru `testing/<nama_uji>/` berisi:

1. `<nama_uji>.ino` - sketch Arduino-ESP32 (`setup()` dan `loop()`).
2. `diagram.json` - rangkaian komponen dan kabel.
3. `meta.json` - metadata (`id`, `name`, `description`, `lib`, dan opsional `default_env`).
4. `Makefile` - mengompilasi ke `lib<nama_uji>_fw.so` (dapat menyalin pola dari `testing/blink/Makefile` atau `testing/mq135/Makefile`).

---

## Implementasi ke ESP32 Fisik

File sketch di `firmware/` (beserta modul `.cpp`/`.h`) dan folder `testing/*/*.ino` menggunakan API standar **Arduino-ESP32** (`Arduino.h`, `Wire.h`, `SPI.h`, `HTTPClient.h`). Untuk menanam ke papan **ESP32-WROOM-32E-N8** nyata:

1. Buka sketch di **Arduino IDE** (dengan *board package* `esp32` v3.x) atau **PlatformIO**.
2. Pilih board **ESP32 Dev Module** (`8 MB Flash`) dan port serial yang sesuai.
3. Untuk inferensi ML langsung di chip (Edge AI tanpa server), gunakan header C `testing/ml_4sensor/models/enose_4sensor_mlp_tflite.h` bersama pustaka **TensorFlow Lite for Microcontrollers**.
4. Untuk firmware utama dengan server daring, tambahkan inisialisasi `WiFi.begin(...)` pada `setup()` serta sesuaikan `WEB_SERVER_BASE_URL` di `firmware/board_pins.h` dengan alamat IP server lokal.
5. Kompilasi dan upload ke papan ESP32.
