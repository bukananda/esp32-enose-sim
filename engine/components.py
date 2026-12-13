#!/usr/bin/env python3
"""
components.py - Katalog Komponen Elektronik Virtual ala Wokwi (E-Nose 4 Kanal Konsep C)

Setiap komponen memiliki:
  - type        : pengenal unik di diagram.json
  - name        : nama tampil untuk pengguna
  - category    : kategori di palet komponen web
  - width/height: ukuran kotak visual (px) pada kanvas Wokwi (Tahap 3)
  - pins        : daftar pin fisik dengan posisi relatif (x, y) & tipe sinyal
  - default_attrs: atribut bawaan (mis. warna LED, alamat I2C, peran probe)
"""

from typing import Any, Dict, List

COMPONENT_CATALOG: Dict[str, Dict[str, Any]] = {
    "esp32-wroom-32e": {
        "name": "ESP32-WROOM-32E-N8 (DevKit V1 30-Pin)",
        "category": "Mikrokontroler",
        "width": 170,
        "height": 340,
        "default_attrs": {"mcu": "ESP32-WROOM-32E-N8", "flash_mb": 8, "psram": False},
        "pins": [
            # Sisi kiri (15 pin, atas ke bawah - DevKit V1 30-pin)
            {"id": "EN",     "label": "EN",   "x": 0,   "y": 30,  "kind": "ctrl"},
            {"id": "GPIO36", "label": "VP/36","x": 0,   "y": 50,  "kind": "gpio_in"},
            {"id": "GPIO39", "label": "VN/39","x": 0,   "y": 70,  "kind": "gpio_in"},
            {"id": "GPIO34", "label": "G34",  "x": 0,   "y": 90,  "kind": "gpio_in"},
            {"id": "GPIO35", "label": "G35",  "x": 0,   "y": 110, "kind": "gpio_in"},
            {"id": "GPIO32", "label": "G32",  "x": 0,   "y": 130, "kind": "gpio"},
            {"id": "GPIO33", "label": "G33",  "x": 0,   "y": 150, "kind": "gpio"},
            {"id": "GPIO25", "label": "G25",  "x": 0,   "y": 170, "kind": "gpio"},
            {"id": "GPIO26", "label": "G26",  "x": 0,   "y": 190, "kind": "gpio"},
            {"id": "GPIO27", "label": "G27",  "x": 0,   "y": 210, "kind": "gpio"},
            {"id": "GPIO14", "label": "G14",  "x": 0,   "y": 230, "kind": "gpio"},
            {"id": "GPIO12", "label": "G12",  "x": 0,   "y": 250, "kind": "gpio"},
            {"id": "GPIO13", "label": "G13",  "x": 0,   "y": 270, "kind": "gpio"},
            {"id": "GND1",   "label": "GND",  "x": 0,   "y": 290, "kind": "gnd"},
            {"id": "VIN",    "label": "VIN",  "x": 0,   "y": 310, "kind": "pwr_5v"},
            # Sisi kanan (15 pin, atas ke bawah - DevKit V1 30-pin)
            {"id": "GPIO23", "label": "G23",  "x": 170, "y": 30,  "kind": "gpio"},
            {"id": "GPIO22", "label": "G22",  "x": 170, "y": 50,  "kind": "gpio"},
            {"id": "GPIO1",  "label": "TX0",  "x": 170, "y": 70,  "kind": "gpio"},
            {"id": "GPIO3",  "label": "RX0",  "x": 170, "y": 90,  "kind": "gpio"},
            {"id": "GPIO21", "label": "G21",  "x": 170, "y": 110, "kind": "gpio"},
            {"id": "GPIO19", "label": "G19",  "x": 170, "y": 130, "kind": "gpio"},
            {"id": "GPIO18", "label": "G18",  "x": 170, "y": 150, "kind": "gpio"},
            {"id": "GPIO5",  "label": "G5",   "x": 170, "y": 170, "kind": "gpio"},
            {"id": "GPIO17", "label": "G17",  "x": 170, "y": 190, "kind": "gpio"},
            {"id": "GPIO16", "label": "G16",  "x": 170, "y": 210, "kind": "gpio"},
            {"id": "GPIO4",  "label": "G4",   "x": 170, "y": 230, "kind": "gpio"},
            {"id": "GPIO2",  "label": "G2",   "x": 170, "y": 250, "kind": "gpio"},
            {"id": "GPIO15", "label": "G15",  "x": 170, "y": 270, "kind": "gpio"},
            {"id": "GND2",   "label": "GND",  "x": 170, "y": 290, "kind": "gnd"},
            {"id": "3V3",    "label": "3V3",  "x": 170, "y": 310, "kind": "pwr_3v3"},
        ],
    },
    "dc-psu": {
        "name": "Sumber Daya DC (V+ / GND, Atur V/I/R)",
        "category": "Catu Daya",
        "width": 122,
        "height": 74,
        "default_attrs": {
            "label": "PSU DC",
            "enabled": True,
            "v_set_v": 12.0,
            "i_max_a": 5.0,
            "r_internal_ohm": 0.08,
            "ocp_mode": "cc",
        },
        "pins": [
            {"id": "VPOS", "label": "V+",  "x": 122, "y": 24, "kind": "pwr_12v"},
            {"id": "GND",  "label": "GND", "x": 122, "y": 50, "kind": "gnd"},
        ],
    },
    "psu-rail": {
        "name": "Catu Daya 12V / 5V / 3,3V + Vref",
        "category": "Catu Daya",
        "width": 130,
        "height": 120,
        "default_attrs": {
            "enabled": True,
            "v12_set_v": 12.0,
            "i12_max_a": 5.0,
            "r12_internal_ohm": 0.08,
            "ocp_mode_12v": "cc",
            "v5_set_v": 5.0,
            "i5_max_a": 3.0,
            "r5_internal_ohm": 0.06,
            "v33_set_v": 3.3,
            "i33_max_a": 1.5,
            "r33_internal_ohm": 0.05,
        },
        "pins": [
            {"id": "12V",      "label": "12V",  "x": 130, "y": 22,  "kind": "pwr_12v"},
            {"id": "5V",       "label": "5V",   "x": 130, "y": 44,  "kind": "pwr_5v"},
            {"id": "3V3",      "label": "3V3",  "x": 130, "y": 66,  "kind": "pwr_3v3"},
            {"id": "VREF_DIV", "label": "VREF", "x": 130, "y": 88,  "kind": "analog"},
            {"id": "GND",      "label": "GND",  "x": 130, "y": 108, "kind": "gnd"},
        ],
    },
    "mq135": {
        "name": "Sensor Gas MQ-135 (NH3/VOC, 6-pin)",
        "category": "Sensor Gas",
        "width": 155,
        "height": 84,
        "default_attrs": {"rl_kohm": 7.87},
        "pins": [
            {"id": "VH",  "label": "VH 5V", "x": 0,   "y": 22, "kind": "pwr_5v"},
            {"id": "VC",  "label": "VC 5V", "x": 0,   "y": 44, "kind": "pwr_5v"},
            {"id": "GND", "label": "GND",   "x": 0,   "y": 66, "kind": "gnd"},
            {"id": "OUT", "label": "AOUT",  "x": 155, "y": 44, "kind": "analog"},
        ],
    },
    "mq3b": {
        "name": "Sensor Gas MQ-3B (Etanol, 6-pin)",
        "category": "Sensor Gas",
        "width": 155,
        "height": 84,
        "default_attrs": {"rl_kohm": 7.87},
        "pins": [
            {"id": "VH",  "label": "VH 5V", "x": 0,   "y": 22, "kind": "pwr_5v"},
            {"id": "VC",  "label": "VC 5V", "x": 0,   "y": 44, "kind": "pwr_5v"},
            {"id": "GND", "label": "GND",   "x": 0,   "y": 66, "kind": "gnd"},
            {"id": "OUT", "label": "AOUT",  "x": 155, "y": 44, "kind": "analog"},
        ],
    },
    "tgs2602": {
        "name": "Sensor Gas TGS2602 (H2S/VOC, 4-pin Polar)",
        "category": "Sensor Gas",
        "width": 165,
        "height": 84,
        "default_attrs": {"rl_kohm": 7.87, "polarized": True},
        "pins": [
            {"id": "P1_H",   "label": "1:H+",   "x": 0,   "y": 22, "kind": "pwr_5v"},
            {"id": "P3_VC",  "label": "3:Vc+",  "x": 0,   "y": 44, "kind": "pwr_5v"},
            {"id": "P4_GND", "label": "4:H-",   "x": 0,   "y": 66, "kind": "gnd"},
            {"id": "P2_OUT", "label": "2:OUT-", "x": 165, "y": 44, "kind": "analog"},
        ],
    },
    "tgs2620": {
        "name": "Sensor Gas TGS2620 (Etanol/Pelarut, 4-pin)",
        "category": "Sensor Gas",
        "width": 165,
        "height": 84,
        "default_attrs": {"rl_kohm": 7.87, "polarized": True},
        "pins": [
            {"id": "P1_H",   "label": "1:H+",   "x": 0,   "y": 22, "kind": "pwr_5v"},
            {"id": "P3_VC",  "label": "3:Vc+",  "x": 0,   "y": 44, "kind": "pwr_5v"},
            {"id": "P4_GND", "label": "4:H-",   "x": 0,   "y": 66, "kind": "gnd"},
            {"id": "P2_OUT", "label": "2:OUT-", "x": 165, "y": 44, "kind": "analog"},
        ],
    },
    "ads1115": {
        "name": "ADC 16-bit I2C ADS1115",
        "category": "ADC & Bus",
        "width": 130,
        "height": 116,
        "default_attrs": {"address": "0x48"},
        "pins": [
            {"id": "A0",   "label": "A0",   "x": 0,   "y": 24,  "kind": "analog"},
            {"id": "A1",   "label": "A1",   "x": 0,   "y": 48,  "kind": "analog"},
            {"id": "A2",   "label": "A2",   "x": 0,   "y": 72,  "kind": "analog"},
            {"id": "A3",   "label": "A3",   "x": 0,   "y": 96,  "kind": "analog"},
            {"id": "VDD",  "label": "VDD",  "x": 130, "y": 20,  "kind": "pwr_3v3"},
            {"id": "GND",  "label": "GND",  "x": 130, "y": 40,  "kind": "gnd"},
            {"id": "SDA",  "label": "SDA",  "x": 130, "y": 60,  "kind": "i2c"},
            {"id": "SCL",  "label": "SCL",  "x": 130, "y": 80,  "kind": "i2c"},
            {"id": "ADDR", "label": "ADDR", "x": 130, "y": 100, "kind": "ctrl"},
        ],
    },
    "sht31": {
        "name": "Sensor Suhu & RH SHT31 (I2C)",
        "category": "Sensor Lingkungan",
        "width": 118,
        "height": 96,
        "default_attrs": {"address": "0x44", "role": "headspace"},
        "pins": [
            {"id": "VDD",  "label": "VDD",  "x": 0, "y": 18, "kind": "pwr_3v3"},
            {"id": "GND",  "label": "GND",  "x": 0, "y": 36, "kind": "gnd"},
            {"id": "SDA",  "label": "SDA",  "x": 0, "y": 54, "kind": "i2c"},
            {"id": "SCL",  "label": "SCL",  "x": 0, "y": 72, "kind": "i2c"},
            {"id": "ADDR", "label": "ADDR", "x": 0, "y": 90, "kind": "ctrl"},
        ],
    },
    "ds18b20": {
        "name": "Probe Suhu 1-Wire DS18B20",
        "category": "Sensor Lingkungan",
        "width": 112,
        "height": 68,
        "default_attrs": {"role": "milk", "index": 0},
        "pins": [
            {"id": "VDD", "label": "VDD", "x": 0, "y": 16, "kind": "pwr_3v3"},
            {"id": "DQ",  "label": "DQ",  "x": 0, "y": 34, "kind": "onewire"},
            {"id": "GND", "label": "GND", "x": 0, "y": 52, "kind": "gnd"},
        ],
    },
    "ds3231": {
        "name": "RTC DS3231 (I2C 0x68)",
        "category": "ADC & Bus",
        "width": 112,
        "height": 84,
        "default_attrs": {"address": "0x68"},
        "pins": [
            {"id": "VDD", "label": "VDD", "x": 0, "y": 18, "kind": "pwr_3v3"},
            {"id": "GND", "label": "GND", "x": 0, "y": 38, "kind": "gnd"},
            {"id": "SDA", "label": "SDA", "x": 0, "y": 58, "kind": "i2c"},
            {"id": "SCL", "label": "SCL", "x": 0, "y": 76, "kind": "i2c"},
        ],
    },
    "lcd2004-i2c": {
        "name": "LCD 20x4 I2C (PCF8574T 0x27)",
        "category": "Antarmuka",
        "width": 220,
        "height": 100,
        "default_attrs": {"address": "0x27"},
        "pins": [
            {"id": "VCC", "label": "VCC", "x": 0, "y": 20, "kind": "pwr_5v"},
            {"id": "GND", "label": "GND", "x": 0, "y": 42, "kind": "gnd"},
            {"id": "SDA", "label": "SDA", "x": 0, "y": 64, "kind": "i2c"},
            {"id": "SCL", "label": "SCL", "x": 0, "y": 84, "kind": "i2c"},
        ],
    },
    "tft-st7796s": {
        "name": "TFT LCD 4.0\" ST7796S (320x480 SPI)",
        "category": "Antarmuka",
        "width": 320,
        "height": 200,
        "default_attrs": {"label": "TFT 4.0 ST7796S", "orientation": "landscape"},
        "pins": [
            {"id": "VCC",  "label": "VCC",  "x": 0, "y": 20,  "kind": "pwr_3v3"},
            {"id": "GND",  "label": "GND",  "x": 0, "y": 40,  "kind": "gnd"},
            {"id": "CS",   "label": "CS",   "x": 0, "y": 60,  "kind": "spi"},
            {"id": "RST",  "label": "RST",  "x": 0, "y": 80,  "kind": "ctrl"},
            {"id": "DC",   "label": "DC",   "x": 0, "y": 100, "kind": "ctrl"},
            {"id": "MOSI", "label": "MOSI", "x": 0, "y": 120, "kind": "spi"},
            {"id": "SCK",  "label": "SCK",  "x": 0, "y": 140, "kind": "spi"},
            {"id": "LED",  "label": "LED",  "x": 0, "y": 160, "kind": "pwr_3v3"},
            {"id": "MISO", "label": "MISO", "x": 0, "y": 180, "kind": "spi"},
        ],
    },
    "led": {
        "name": "LED Indikator",
        "category": "Antarmuka",
        "width": 66,
        "height": 54,
        "default_attrs": {"color": "green", "label": "LED"},
        "pins": [
            {"id": "A", "label": "A+", "x": 0,  "y": 18, "kind": "gpio"},
            {"id": "C", "label": "C-", "x": 0,  "y": 38, "kind": "gnd"},
        ],
    },
    "pushbutton": {
        "name": "Tombol Tekan (NO ke GND)",
        "category": "Antarmuka",
        "width": 78,
        "height": 54,
        "default_attrs": {"label": "MULAI"},
        "pins": [
            {"id": "SIG", "label": "SIG", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "GND", "label": "GND", "x": 0, "y": 38, "kind": "gnd"},
        ],
    },
    "reed-switch": {
        "name": "Sakelar Tutup Reed (Aktif Rendah)",
        "category": "Pengaman",
        "width": 116,
        "height": 56,
        "default_attrs": {"label": "TUTUP"},
        "pins": [
            {"id": "SIG", "label": "SIG", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "GND", "label": "GND", "x": 0, "y": 38, "kind": "gnd"},
        ],
    },
    "thermal-trip": {
        "name": "Relai Trip Panas F5 (Independen)",
        "category": "Pengaman",
        "width": 124,
        "height": 56,
        "default_attrs": {
            "label": "TRIP_F5",
            "trip_temp_c": 46.0,
            "hysteresis_c": 3.0,
            "latching": False,
            "contact_r_ohm": 0.06,
            "max_contact_current_a": 10.0,
        },
        "pins": [
            {"id": "SIG", "label": "TRIP", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "GND", "label": "GND",  "x": 0, "y": 38, "kind": "gnd"},
        ],
    },
    "air-pump": {
        "name": "Pompa Udara Diafragma 12V",
        "category": "Aktuator",
        "width": 124,
        "height": 68,
        "default_attrs": {
            "label": "POMPA",
            "rated_voltage_v": 12.0,
            "rated_current_a": 0.35,
            "q_max_lpm": 2.0,
            "p_max_kpa": 60.0,
            "tubing_resistance_kpa_lpm": 12.0,
        },
        "pins": [
            {"id": "CTRL", "label": "CTRL", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "12V",  "label": "12V",  "x": 0, "y": 36, "kind": "pwr_12v"},
            {"id": "GND",  "label": "GND",  "x": 0, "y": 54, "kind": "gnd"},
        ],
    },
    "solenoid-valve": {
        "name": "Katup Solenoid AirTAC 7W",
        "category": "Aktuator",
        "width": 124,
        "height": 68,
        "default_attrs": {
            "label": "V1",
            "role": "v1",
            "rated_voltage_v": 12.0,
            "coil_power_w": 7.0,
            "orifice_mm": 2.5,
            "flow_resistance_kpa_lpm": 8.0,
            "normally_open": False,
        },
        "pins": [
            {"id": "CTRL", "label": "CTRL", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "12V",  "label": "12V",  "x": 0, "y": 36, "kind": "pwr_12v"},
            {"id": "GND",  "label": "GND",  "x": 0, "y": 54, "kind": "gnd"},
        ],
    },
    "power-relay": {
        "name": "Relai Daya 1-Kanal SPDT (COM/NO/NC)",
        "category": "Aktuator",
        "width": 134,
        "height": 78,
        "default_attrs": {
            "label": "RELAI_12V",
            "model": "SRD-05VDC-SL-C",
            "coil_voltage_v": 5.0,
            "coil_resistance_ohm": 70.0,
            "contact_r_ohm": 0.05,
            "max_contact_current_a": 10.0,
            "active_low": False,
        },
        "pins": [
            {"id": "VCC", "label": "VCC", "x": 0,   "y": 18, "kind": "pwr_5v"},
            {"id": "GND", "label": "GND", "x": 0,   "y": 39, "kind": "gnd"},
            {"id": "IN",  "label": "IN",  "x": 0,   "y": 60, "kind": "gpio"},
            {"id": "NO",  "label": "NO",  "x": 134, "y": 18, "kind": "pwr_12v"},
            {"id": "COM", "label": "COM", "x": 134, "y": 39, "kind": "pwr_12v"},
            {"id": "NC",  "label": "NC",  "x": 134, "y": 60, "kind": "pwr_12v"},
        ],
    },
    "heater-mosfet": {
        "name": "Pemanas MOSFET (PWM 12V)",
        "category": "Aktuator",
        "width": 118,
        "height": 64,
        "default_attrs": {
            "label": "PEMANAS",
            "role": "plate",
            "supply_voltage_v": 12.0,
            "resistance_ohm": 3.6,
            "max_current_a": 5.0,
            "surface_area_cm2": 36.0,
            "plate_thickness_mm": 3.0,
            "contact_u_w_m2k": 450.0,
            "efficiency": 0.85,
            "milk_volume_ml": 50.0,
        },
        "pins": [
            {"id": "PWM", "label": "PWM", "x": 0, "y": 18, "kind": "gpio"},
            {"id": "12V", "label": "12V", "x": 0, "y": 36, "kind": "pwr_12v"},
            {"id": "GND", "label": "GND", "x": 0, "y": 54, "kind": "gnd"},
        ],
    },
}


def get_component_spec(comp_type: str) -> Dict[str, Any]:
    if comp_type not in COMPONENT_CATALOG:
        raise KeyError(f"Tipe komponen tidak dikenal: {comp_type}")
    return COMPONENT_CATALOG[comp_type]


def list_catalog() -> List[Dict[str, Any]]:
    return [{"type": k, **v} for k, v in COMPONENT_CATALOG.items()]
