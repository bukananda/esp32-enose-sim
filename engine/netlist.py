#!/usr/bin/env python3
"""
netlist.py - Mesin Penyelesaian Netlist Listrik & Emulator Bus Byte-Level ala Wokwi

Membaca diagram.json (parts + connections pin-ke-pin), menyusun net listrik nyata dengan
Union-Find, lalu melayani seluruh panggilan HAL dari firmware C ESP32 (GPIO, LEDC PWM,
I2C raw byte untuk ADS1115/SHT31/DS3231/LCD 0x27, serta 1-Wire scratchpad DS18B20).

Prinsip inti:
  Jika kabel dicabut dari diagram.json, komponen benar-benar terputus secara elektrik:
  - Kabel LED dicabut -> LED tetap padam meski ESP32 menyalakan GPIO13.
  - Kabel tutup/trip (GPIO18/19) dicabut -> pull-up membaca 1 -> firmware masuk GALAT.
  - Kabel I2C SDA/SCL (GPIO21/22) atau kabel A0 sensor dicabut -> I2C NACK / ADC 0 V -> GALAT.
  - Kabel 1-Wire (GPIO4) atau 1 probe DS18B20 dicabut -> suhu tak terbaca -> GALAT.
"""

import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.plant_physics import MilkPlant


# ==================== CRC-8 Protokol Asli ====================

def sht31_crc8(b0: int, b1: int) -> int:
    """CRC-8 Sensirion SHT31 (polinomial 0x31, init 0xFF) - persis sensor.c."""
    crc = 0xFF
    for byte in (b0, b1):
        crc ^= byte & 0xFF
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if (crc & 0x80) else ((crc << 1) & 0xFF)
    return crc


def onewire_crc8(data: List[int]) -> int:
    """CRC-8 Dallas/Maxim 1-Wire DS18B20 (polinomial refleksi 0x8C) - persis sensor.c."""
    crc = 0x00
    for byte in data:
        inbyte = byte & 0xFF
        for _ in range(8):
            mix = (crc ^ inbyte) & 0x01
            crc >>= 1
            if mix:
                crc ^= 0x8C
            inbyte >>= 1
    return crc & 0xFF


def bin_to_bcd(val: int) -> int:
    v = max(0, min(99, int(val)))
    return ((v // 10) << 4) | (v % 10)


# ==================== Union-Find Netlist ====================

class _DisjointSet:
    def __init__(self):
        self.parent: Dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


# ==================== Mesin Netlist Listrik ====================

class NetlistEngine:
    """Menyelesaikan topologi kabel diagram.json & menghubungkan HAL C ke MilkPlant."""

    def __init__(self, plant: MilkPlant, diagram: Optional[Dict[str, Any]] = None):
        self.plant = plant
        self.parts: Dict[str, Dict[str, Any]] = {}
        self.connections: List[List[str]] = []
        self.esp32_id: Optional[str] = None

        # Peta pin -> root net, dan root net -> himpunan pin
        self._pin_to_net: Dict[str, str] = {}
        self._net_pins: Dict[str, Set[str]] = {}

        # Status keluaran ESP32 (ditulis oleh HAL C)
        self.gpio_mode: Dict[int, int] = {}    # 0=INPUT, 1=OUTPUT
        self.gpio_pull: Dict[int, int] = {}    # 0=NONE, 1=UP, 2=DOWN
        self.gpio_out: Dict[int, int] = {}     # 0/1
        self.ledc_gpio: Dict[int, int] = {}    # channel -> gpio_num
        self.ledc_duty: Dict[int, float] = {}  # gpio_num -> 0.0..1.0

        # Status I2C master
        self.i2c_sda_gpio: int = 21
        self.i2c_scl_gpio: int = 22
        self._ads_selected_ch: Dict[str, int] = {}  # part_id -> 0..3

        # Status komponen interaktif (diubah oleh pengguna/tes)
        self.pressed_buttons: Set[str] = set()  # label atau part_id tombol yang sedang ditekan
        self.lcd_lines: List[str] = [" " * 20 for _ in range(4)]
        self.lcd_powered: bool = False
        self.rtc_base_epoch: int = 1797080400  # 2026-12-12 13:00:00 UTC

        # Cache pembacaan rangkaian terakhir untuk inspeksi UI/terminal
        self.last_sensor_diag: Dict[str, Dict[str, Any]] = {}

        if diagram is not None:
            self.load_diagram(diagram)

    # ---------- Muat & Selesaikan Topologi Kabel ----------

    def load_diagram(self, diagram: Dict[str, Any]):
        """Memuat ulang daftar parts & connections dari diagram.json lalu membangun netlist."""
        self.parts = {}
        self.esp32_id = None
        for p in diagram.get("parts", []):
            pid = p["id"]
            self.parts[pid] = {
                "id": pid,
                "type": p["type"],
                "top": p.get("top", 0),
                "left": p.get("left", 0),
                "attrs": dict(p.get("attrs", {})),
            }
            if p["type"] == "esp32-wroom-32e" and self.esp32_id is None:
                self.esp32_id = pid

        self.connections = [list(c) for c in diagram.get("connections", []) if len(c) >= 2]
        self._rebuild_nets()

    def _rebuild_nets(self):
        dsu = _DisjointSet()
        # Hubungkan GND internal pada papan ESP32 (GND1 <-> GND2)
        if self.esp32_id:
            dsu.union(f"{self.esp32_id}:GND1", f"{self.esp32_id}:GND2")

        for conn in self.connections:
            p1, p2 = conn[0], conn[1]
            dsu.union(p1, p2)

        self._pin_to_net = {}
        self._net_pins = {}
        for pin in list(dsu.parent.keys()):
            root = dsu.find(pin)
            self._pin_to_net[pin] = root
            self._net_pins.setdefault(root, set()).add(pin)

    def net_of(self, part_id: str, pin_id: str) -> Optional[str]:
        return self._pin_to_net.get(f"{part_id}:{pin_id}")

    def pins_on_net(self, net: Optional[str]) -> Set[str]:
        if net is None:
            return set()
        return self._net_pins.get(net, set())

    def _source_nets(self) -> Dict[str, Set[str]]:
        """Mengumpulkan net catu daya (12V, 5V, 3V3, GND, VREF_DIV) dari PSU & ESP32."""
        rails: Dict[str, Set[str]] = {"12V": set(), "5V": set(), "3V3": set(), "GND": set(), "VREF_DIV": set()}
        for pid, p in self.parts.items():
            t = p["type"]
            if t == "psu-rail":
                for r in ("12V", "5V", "3V3", "GND", "VREF_DIV"):
                    n = self.net_of(pid, r)
                    if n:
                        rails[r].add(n)
            elif t == "esp32-wroom-32e":
                for pin_name, rail_name in (("VIN", "5V"), ("3V3", "3V3"), ("GND1", "GND"), ("GND2", "GND")):
                    n = self.net_of(pid, pin_name)
                    if n:
                        rails[rail_name].add(n)
        return rails

    def _is_on_rail(self, part_id: str, pin_id: str, rail: str, rails: Optional[Dict[str, Set[str]]] = None) -> bool:
        r = rails if rails is not None else self._source_nets()
        n = self.net_of(part_id, pin_id)
        return (n is not None) and (n in r[rail])

    def _esp_gpio_pin_key(self, gpio_num: int) -> Optional[str]:
        if not self.esp32_id:
            return None
        return f"{self.esp32_id}:GPIO{gpio_num}"

    def _connected_esp_gpio(self, part_id: str, pin_id: str) -> Optional[int]:
        """Mencari nomor GPIO ESP32 yang terhubung satu net dengan pin komponen tertentu."""
        if not self.esp32_id:
            return None
        net = self.net_of(part_id, pin_id)
        if not net:
            return None
        prefix = f"{self.esp32_id}:GPIO"
        for pkey in self.pins_on_net(net):
            if pkey.startswith(prefix):
                try:
                    return int(pkey[len(prefix):])
                except ValueError:
                    pass
        return None

    # ---------- Callback HAL: GPIO & LEDC PWM ----------

    def hal_gpio_config(self, gpio_num: int, mode: int, pull: int):
        self.gpio_mode[gpio_num] = mode
        self.gpio_pull[gpio_num] = pull

    def hal_gpio_write(self, gpio_num: int, level: int):
        self.gpio_out[gpio_num] = 1 if level else 0

    def hal_ledc_setup(self, channel: int, gpio_num: int, freq_hz: int, res_bits: int):
        _ = (freq_hz, res_bits)
        self.ledc_gpio[channel] = gpio_num
        self.ledc_duty[gpio_num] = 0.0

    def hal_ledc_set_duty(self, channel: int, duty: int):
        gpio_num = self.ledc_gpio.get(channel)
        if gpio_num is not None:
            self.ledc_duty[gpio_num] = max(0.0, min(1.0, float(duty) / 1023.0))

    def hal_gpio_read(self, gpio_num: int) -> int:
        """Membaca level logika pada pin GPIO ESP32 berdasarkan rangkaian kabel yang tersambung."""
        rails = self._source_nets()

        # Sentinel 100 = pin EN (CHIP_PU) sesuai Datasheet ESP32-WROOM-32 Tabel 6 (V_IL_nRST <= 0,6 V)
        if gpio_num == 100:
            if not self.esp32_id:
                return 1
            en_net = self.net_of(self.esp32_id, "EN")
            if en_net and en_net in rails["GND"]:
                return 0
            return 1

        if self.gpio_mode.get(gpio_num, 0) == 1:
            return self.gpio_out.get(gpio_num, 0)

        pkey = self._esp_gpio_pin_key(gpio_num)
        if not pkey:
            # Jika ESP32 tidak ada / pin tidak diekspos (mis. GPIO0 di DevKit 30-pin), gunakan default Tabel 3
            return 1 if gpio_num in (0, 5, 15) else 0
        net = self._pin_to_net.get(pkey)

        # Default pull internal: Datasheet Tabel 3 (GPIO0/5/15 pull-up; GPIO2/12 pull-down) & tombol G32-35
        pull = self.gpio_pull.get(gpio_num, 0)
        default_high = (pull == 1) or (gpio_num in (0, 5, 15, 32, 33, 34, 35))
        if pull == 2:
            default_high = False
        level = 1 if default_high else 0

        if not net:
            return level

        if net in rails["GND"]:
            return 0
        if net in rails["3V3"] or net in rails["5V"]:
            return 1

        # Cek perangkat sakelar aktif-rendah yang tersambung ke net ini
        for pid, p in self.parts.items():
            t = p["type"]
            if t == "pushbutton":
                if self.net_of(pid, "SIG") == net and self._is_on_rail(pid, "GND", "GND", rails):
                    label = str(p["attrs"].get("label", "")).upper()
                    if pid in self.pressed_buttons or label in self.pressed_buttons:
                        return 0
            elif t == "reed-switch":
                if self.net_of(pid, "SIG") == net and self._is_on_rail(pid, "GND", "GND", rails):
                    # Tutup tertutup -> sakelar menutup ke GND -> level 0 (aman)
                    if self.plant.state.lid_closed:
                        return 0
            elif t == "thermal-trip":
                if self.net_of(pid, "SIG") == net and self._is_on_rail(pid, "GND", "GND", rails):
                    trip_t = float(p["attrs"].get("trip_temp_c", 46.0))
                    # Pengaman normal (tidak trip) -> menarik pin ke GND (0 = aman)
                    if not self.plant.is_thermal_trip_active(trip_t):
                        return 0

        return level

    # ---------- Callback HAL: I2C Byte-Level ----------

    def hal_i2c_init(self, port: int, sda_gpio: int, scl_gpio: int, clk_hz: int) -> int:
        _ = (port, clk_hz)
        self.i2c_sda_gpio = sda_gpio
        self.i2c_scl_gpio = scl_gpio
        return 0

    def _i2c_device_connected(self, pid: str, rails: Dict[str, Set[str]], pwr_pin: str = "VDD", pwr_rail: str = "3V3") -> bool:
        if not self.esp32_id:
            return False
        sda_net = self.net_of(self.esp32_id, f"GPIO{self.i2c_sda_gpio}")
        scl_net = self.net_of(self.esp32_id, f"GPIO{self.i2c_scl_gpio}")
        if not sda_net or not scl_net:
            return False
        has_bus = (self.net_of(pid, "SDA") == sda_net) and (self.net_of(pid, "SCL") == scl_net)
        has_gnd = self._is_on_rail(pid, "GND", "GND", rails)
        has_pwr = self._is_on_rail(pid, pwr_pin, pwr_rail, rails)
        return has_bus and has_gnd and has_pwr

    def _resolve_i2c_addr(self, pid: str, p: Dict[str, Any], rails: Dict[str, Set[str]]) -> int:
        t = p["type"]
        if t == "ads1115":
            if self._is_on_rail(pid, "ADDR", "3V3", rails):
                return 0x49
            if self._is_on_rail(pid, "ADDR", "GND", rails):
                return 0x48
            return int(str(p["attrs"].get("address", "0x48")), 0)
        if t == "sht31":
            if self._is_on_rail(pid, "ADDR", "3V3", rails):
                return 0x45
            if self._is_on_rail(pid, "ADDR", "GND", rails):
                return 0x44
            return int(str(p["attrs"].get("address", "0x44")), 0)
        if t == "ds3231":
            return 0x68
        if t == "lcd2004-i2c":
            return int(str(p["attrs"].get("address", "0x27")), 0)
        return -1

    def _evaluate_analog_pin_voltage(self, net: Optional[str], rails: Dict[str, Set[str]]) -> Optional[float]:
        """Menghitung tegangan analog (V) pada net yang masuk ke pin A0..A3 ADS1115."""
        if not net:
            return None
        if net in rails["VREF_DIV"]:
            return 5.0 * (22.0 / 37.0)  # 2,9730 V (pembagi 15k/22k dari rel 5V)
        if net in rails["GND"]:
            return 0.0

        # Cari sensor gas MOS yang pin keluarannya tersambung ke net ini
        for pid, p in self.parts.items():
            t = p["type"]
            if t in ("mq135", "mq3b"):
                if self.net_of(pid, "OUT") == net:
                    vh_ok = self._is_on_rail(pid, "VH", "5V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                    vc_ok = self._is_on_rail(pid, "VC", "5V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                    rl = float(p["attrs"].get("rl_kohm", 7.87))
                    res = self.plant.get_sensor_object(t).read_circuit(
                        rl_kohm=rl,
                        vc_v=5.0 if vc_ok else 0.0,
                        vh_v=5.0 if vh_ok else 0.0,
                        with_noise=True,
                    )
                    self.last_sensor_diag[pid] = res
                    return res["v_adc_v"]
            elif t in ("tgs2602", "tgs2620"):
                out_net = self.net_of(pid, "P2_OUT")
                vc_net = self.net_of(pid, "P3_VC")
                if out_net == net or vc_net == net:
                    # Cek polaritas Figaro: Pin 3 harus ke 5V, Pin 2 ke ADC/RL (bukan terbalik!)
                    reversed_pol = (vc_net == net) and self._is_on_rail(pid, "P2_OUT", "5V", rails)
                    vh_ok = self._is_on_rail(pid, "P1_H", "5V", rails) and self._is_on_rail(pid, "P4_GND", "GND", rails)
                    vc_ok = (self._is_on_rail(pid, "P3_VC", "5V", rails) or reversed_pol) and self._is_on_rail(pid, "P4_GND", "GND", rails)
                    rl = float(p["attrs"].get("rl_kohm", 7.87))
                    res = self.plant.get_sensor_object(t).read_circuit(
                        rl_kohm=rl,
                        vc_v=5.0 if vc_ok else 0.0,
                        vh_v=5.0 if vh_ok else 0.0,
                        with_noise=True,
                        polarity_reversed=reversed_pol,
                    )
                    self.last_sensor_diag[pid] = res
                    return res["v_adc_v"]
        return None

    def hal_i2c_transfer(
        self,
        port: int,
        addr_7bit: int,
        tx_bytes: bytes,
        rx_len: int,
        sim_elapsed_s: int = 0,
    ) -> Tuple[int, bytes]:
        """Menjalankan transaksi I2C byte-level ke perangkat slave yang benar-benar terhubung."""
        _ = port
        rails = self._source_nets()

        for pid, p in self.parts.items():
            t = p["type"]
            if t not in ("ads1115", "sht31", "ds3231", "lcd2004-i2c"):
                continue

            pwr_pin = "VCC" if t == "lcd2004-i2c" else "VDD"
            pwr_rail = "5V" if t == "lcd2004-i2c" else "3V3"
            if not self._i2c_device_connected(pid, rails, pwr_pin=pwr_pin, pwr_rail=pwr_rail):
                continue

            dev_addr = self._resolve_i2c_addr(pid, p, rails)
            if dev_addr != addr_7bit:
                continue

            # 1. ADS1115 (0x48 / 0x49)
            if t == "ads1115":
                if len(tx_bytes) >= 3 and tx_bytes[0] == 0x01:
                    mux = (tx_bytes[1] >> 4) & 0x07
                    ch = max(0, min(3, mux - 4))
                    self._ads_selected_ch[pid] = ch
                    return (0, b"")
                if len(tx_bytes) >= 1 and tx_bytes[0] == 0x00 and rx_len == 2:
                    ch = self._ads_selected_ch.get(pid, 0)
                    vin = self._evaluate_analog_pin_voltage(self.net_of(pid, f"A{ch}"), rails)
                    chip = self.plant.ads1 if dev_addr == 0x48 else self.plant.ads2
                    rd = chip.read_channel(ch, vin, vdd_v=3.3, i2c_connected=True, with_noise=True)
                    raw = int(rd["raw_16bit"]) & 0xFFFF
                    return (0, bytes([(raw >> 8) & 0xFF, raw & 0xFF]))
                return (0, bytes(rx_len))

            # 2. SHT31 (0x44 / 0x45)
            if t == "sht31":
                if len(tx_bytes) >= 2 and tx_bytes[0] == 0x2C and tx_bytes[1] == 0x06 and rx_len == 6:
                    role = str(p["attrs"].get("role", "headspace" if dev_addr == 0x44 else "cell"))
                    rd = self.plant.read_sht31_by_role(role, vdd_v=3.3, i2c_connected=True)
                    rt = int(rd["raw_t"]) & 0xFFFF
                    rh = int(rd["raw_rh"]) & 0xFFFF
                    t0, t1 = (rt >> 8) & 0xFF, rt & 0xFF
                    h0, h1 = (rh >> 8) & 0xFF, rh & 0xFF
                    payload = bytes([t0, t1, sht31_crc8(t0, t1), h0, h1, sht31_crc8(h0, h1)])
                    return (0, payload)
                return (-4, b"")

            # 3. RTC DS3231 (0x68)
            if t == "ds3231":
                if len(tx_bytes) >= 1 and tx_bytes[0] == 0x00 and rx_len == 7:
                    dt = datetime.datetime.fromtimestamp(self.rtc_base_epoch + sim_elapsed_s, tz=datetime.timezone.utc)
                    payload = bytes([
                        bin_to_bcd(dt.second),
                        bin_to_bcd(dt.minute),
                        bin_to_bcd(dt.hour),
                        bin_to_bcd(dt.isoweekday()),
                        bin_to_bcd(dt.day),
                        bin_to_bcd(dt.month),
                        bin_to_bcd(dt.year - 2000),
                    ])
                    return (0, payload)
                return (-4, b"")

            # 4. LCD 20x4 PCF8574T (0x27)
            if t == "lcd2004-i2c":
                self.lcd_powered = True
                if len(tx_bytes) >= 2 and tx_bytes[0] == 0xFE and tx_bytes[1] == 0x01:
                    self.lcd_lines = [" " * 20 for _ in range(4)]
                elif len(tx_bytes) >= 21 and (tx_bytes[0] & 0x80):
                    row = tx_bytes[0] & 0x03
                    txt = tx_bytes[1:21].decode("ascii", errors="replace").ljust(20)[:20]
                    self.lcd_lines[row] = txt
                return (0, b"")

        # Tidak ada perangkat I2C yang merespons alamat ini -> NACK
        if addr_7bit == 0x27:
            self.lcd_powered = False
            self.lcd_lines = [" " * 20 for _ in range(4)]
        return (-4, b"")

    # ---------- Callback HAL: 1-Wire Bus DS18B20 ----------

    def _connected_ds18b20(self, gpio_num: int) -> Dict[int, Dict[str, Any]]:
        """Mengembalikan peta {index: part} untuk probe DS18B20 yang terhubung penuh ke GPIO4."""
        res: Dict[int, Dict[str, Any]] = {}
        if not self.esp32_id:
            return res
        dq_net = self.net_of(self.esp32_id, f"GPIO{gpio_num}")
        if not dq_net:
            return res
        rails = self._source_nets()
        for pid, p in self.parts.items():
            if p["type"] != "ds18b20":
                continue
            if (
                self.net_of(pid, "DQ") == dq_net
                and self._is_on_rail(pid, "VDD", "3V3", rails)
                and self._is_on_rail(pid, "GND", "GND", rails)
            ):
                idx = int(p["attrs"].get("index", 0))
                res[idx] = p
        return res

    def hal_onewire_reset(self, gpio_num: int) -> int:
        return 1 if len(self._connected_ds18b20(gpio_num)) > 0 else 0

    def hal_onewire_read_scratchpad(self, gpio_num: int, device_index: int) -> Tuple[int, bytes]:
        probes = self._connected_ds18b20(gpio_num)
        if device_index not in probes:
            return (-5, bytes(9))
        p = probes[device_index]
        role = str(p["attrs"].get("role", ["milk", "plate", "cell"][device_index % 3]))
        rd = self.plant.read_ds18b20_by_role(role, vdd_v=3.3, bus_connected=True)
        raw = int(rd["raw_12bit"]) & 0xFFFF
        sp = [raw & 0xFF, (raw >> 8) & 0xFF, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10]
        sp.append(onewire_crc8(sp))
        return (0, bytes(sp))

    # ---------- Resolusi Aktuator & Visual Komponen (Untuk Plant & Web Wokwi) ----------

    def resolve_physical_outputs(self) -> Dict[str, Any]:
        """
        Membaca kondisi aktual seluruh aktuator, LED, dan pemanas sensor MOS
        BERDASARKAN kabel yang benar-benar terpasang di netlist.
        """
        rails = self._source_nets()

        plate_duty = 0.0
        cell_duty = 0.0
        pump_on = False
        v1_on = False
        v2_on = False
        trip_temp_c = 46.0
        leds: Dict[str, Dict[str, Any]] = {}
        sensor_vh: Dict[str, float] = {"mq135": 0.0, "mq3b": 0.0, "tgs2602": 0.0, "tgs2620": 0.0}
        actuators_view: Dict[str, Dict[str, Any]] = {}

        for pid, p in self.parts.items():
            t = p["type"]
            if t == "led":
                g = self._connected_esp_gpio(pid, "A")
                gnd_ok = self._is_on_rail(pid, "C", "GND", rails)
                lit = (g is not None) and gnd_ok and (self.gpio_out.get(g, 0) == 1)
                leds[pid] = {
                    "label": p["attrs"].get("label", pid),
                    "color": p["attrs"].get("color", "green"),
                    "gpio": g,
                    "wired": (g is not None) and gnd_ok,
                    "lit": lit,
                }
            elif t == "air-pump":
                g = self._connected_esp_gpio(pid, "CTRL")
                pwr_ok = self._is_on_rail(pid, "12V", "12V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                on = (g is not None) and pwr_ok and (self.gpio_out.get(g, 0) == 1)
                pump_on = pump_on or on
                actuators_view[pid] = {"type": t, "wired": (g is not None) and pwr_ok, "on": on}
            elif t == "solenoid-valve":
                g = self._connected_esp_gpio(pid, "CTRL")
                pwr_ok = self._is_on_rail(pid, "12V", "12V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                on = (g is not None) and pwr_ok and (self.gpio_out.get(g, 0) == 1)
                role = str(p["attrs"].get("role", "v1")).lower()
                if role == "v1":
                    v1_on = v1_on or on
                else:
                    v2_on = v2_on or on
                actuators_view[pid] = {"type": t, "role": role, "wired": (g is not None) and pwr_ok, "on": on}
            elif t == "heater-mosfet":
                g = self._connected_esp_gpio(pid, "PWM")
                pwr_ok = self._is_on_rail(pid, "12V", "12V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                duty = self.ledc_duty.get(g, 0.0) if ((g is not None) and pwr_ok) else 0.0
                role = str(p["attrs"].get("role", "plate")).lower()
                if role == "plate":
                    plate_duty = max(plate_duty, duty)
                else:
                    cell_duty = max(cell_duty, duty)
                actuators_view[pid] = {"type": t, "role": role, "wired": (g is not None) and pwr_ok, "duty": round(duty, 3)}
            elif t == "thermal-trip":
                trip_temp_c = float(p["attrs"].get("trip_temp_c", 46.0))
            elif t in ("mq135", "mq3b"):
                if self._is_on_rail(pid, "VH", "5V", rails) and self._is_on_rail(pid, "GND", "GND", rails):
                    sensor_vh[t] = 5.0
            elif t in ("tgs2602", "tgs2620"):
                if self._is_on_rail(pid, "P1_H", "5V", rails) and self._is_on_rail(pid, "P4_GND", "GND", rails):
                    sensor_vh[t] = 5.0

        return {
            "plate_duty": plate_duty,
            "cell_duty": cell_duty,
            "pump_on": pump_on,
            "v1_on": v1_on,
            "v2_on": v2_on,
            "trip_temp_c": trip_temp_c,
            "sensor_vh": sensor_vh,
            "leds": leds,
            "actuators": actuators_view,
            "lcd_powered": self.lcd_powered,
            "lcd_lines": list(self.lcd_lines),
            "esp32_d2_led": (self.gpio_out.get(2, 0) == 1),
        }
