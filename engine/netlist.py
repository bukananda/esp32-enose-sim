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

from component.actuators.relay import PowerRelay
from component.display.st7796s import ST7796SDisplay
from engine.plant_physics import MilkPlant

_ST7796S_READ_CMDS: Dict[int, int] = {
    0x04: 4, 0x09: 5, 0x0A: 1, 0x0B: 1, 0x0C: 1, 0x0D: 1, 0x0E: 1, 0x0F: 1,
    0x52: 1, 0x54: 1, 0x56: 1, 0x5F: 1, 0xD3: 4, 0xDA: 1, 0xDB: 1, 0xDC: 1,
}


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

        # Status SPI master & layar TFT ST7796S
        self.spi_buses: Dict[int, Dict[str, int]] = {}
        self.tft_displays: Dict[str, ST7796SDisplay] = {}
        self._tft_read_queue: Dict[str, bytearray] = {}

        # Status relai daya SPDT 1-kanal di diagram
        self.power_relays: Dict[str, PowerRelay] = {}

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

        # Sinkronkan objek layar TFT ST7796S per komponen di diagram (pertahankan GRAM bila sudah ada)
        active_tft_ids = {pid for pid, p in self.parts.items() if p["type"] == "tft-st7796s"}
        for pid in list(self.tft_displays.keys()):
            if pid not in active_tft_ids:
                del self.tft_displays[pid]
                self._tft_read_queue.pop(pid, None)
        for pid in active_tft_ids:
            if pid not in self.tft_displays:
                self.tft_displays[pid] = ST7796SDisplay()
                self._tft_read_queue[pid] = bytearray()

        # Sinkronkan objek PowerRelay per komponen `power-relay`
        active_relay_ids = {pid for pid, p in self.parts.items() if p["type"] == "power-relay"}
        for pid in list(self.power_relays.keys()):
            if pid not in active_relay_ids:
                del self.power_relays[pid]
        for pid in active_relay_ids:
            if pid not in self.power_relays:
                self.power_relays[pid] = PowerRelay()

        self._sync_tft_power_pins()
        self._sync_actuator_configs()

    def _sync_actuator_configs(self):
        """Menyinkronkan atribut fisik PSU, relai F5, & aktuator dari diagram ke MilkPlant."""
        for p in self.parts.values():
            t = p["type"]
            if t in ("psu-rail", "dc-psu"):
                self.plant.psu.apply_config(p["attrs"])
                if p["attrs"].get("reset_ocp"):
                    self.plant.psu.reset_ocp()
                    p["attrs"].pop("reset_ocp", None)
            elif t == "thermal-trip":
                self.plant.relay_f5.apply_config(p["attrs"])
                if p["attrs"].get("manual_reset_f5"):
                    self.plant.relay_f5.manual_reset(self.plant.state.t_plate_c, self.plant.state.t_cell_c)
                    p["attrs"].pop("manual_reset_f5", None)
            elif t == "power-relay":
                rel = self.power_relays.get(p["id"])
                if rel is not None:
                    rel.apply_config(p["attrs"])
            elif t == "heater-mosfet":
                role = str(p["attrs"].get("role", "plate")).lower()
                phys_cfg = {
                    k: v for k, v in p["attrs"].items()
                    if k not in ("supply_voltage_v", "max_current_a")
                }
                if role == "plate":
                    self.plant.heater_plate.apply_config(phys_cfg)
                else:
                    self.plant.heater_cell.apply_config(phys_cfg)
            elif t == "air-pump":
                self.plant.air_pump.apply_config(p["attrs"])
            elif t == "solenoid-valve":
                role = str(p["attrs"].get("role", "v1")).lower()
                if role == "v1":
                    self.plant.valve_v1.apply_config(p["attrs"])
                else:
                    self.plant.valve_v2.apply_config(p["attrs"])

        # Segarkan telemetri PSU -> F5 -> HeaterPlate & HeaterCell agar langsung mutakhir saat diedit
        v12_cur = self.plant.psu.spec.v12_set_v if (self.plant.psu.spec.enabled and not self.plant.psu.ocp_latched_12v) else 0.0
        load_i_total = (
            self.plant.heater_plate.last_telemetry.get("i_avg_a", 0.0)
            + self.plant.heater_cell.last_telemetry.get("i_avg_a", 0.0)
        )
        f5_st = self.plant.relay_f5.update(
            t_plate_c=self.plant.state.t_plate_c,
            t_cell_c=self.plant.state.t_cell_c,
            load_current_a=load_i_total,
            supply_12v_v=v12_cur,
        )
        v_out = float(f5_st["v_out_v"]) if f5_st["power_pass_through"] else 0.0
        trip_flag = bool(f5_st["tripped"]) or (not f5_st["power_pass_through"])
        self.plant.heater_plate.spec.supply_voltage_v = v_out
        self.plant.heater_plate.spec.max_current_a = self.plant.psu.spec.i12_max_a
        self.plant.heater_plate._refresh_telemetry(
            duty=self.plant.heater_plate.last_duty,
            t_plate_c=self.plant.state.t_plate_c,
            t_milk_c=self.plant.state.t_milk_c,
            t_amb_c=self.plant.state.t_ambient_c,
            trip_active=trip_flag,
        )
        self.plant.heater_cell.spec.supply_voltage_v = v_out
        self.plant.heater_cell.spec.max_current_a = self.plant.psu.spec.i12_max_a
        self.plant.heater_cell._refresh_telemetry(
            duty=self.plant.heater_cell.last_duty,
            t_cell_c=self.plant.state.t_cell_c,
            t_amb_c=self.plant.state.t_ambient_c,
            t_inlet_c=self.plant.state.t_ambient_c,
            rh_inlet_pct=self.plant.state.env_rh_pct,
            airflow_lpm=0.0,
            trip_active=trip_flag,
        )

    def reset_displays(self):
        """Mereset seluruh layar TFT & LCD pada reboot ESP32."""
        self.spi_buses.clear()
        self._tft_read_queue = {pid: bytearray() for pid in self.tft_displays}
        for disp in self.tft_displays.values():
            disp.gram[:] = bytes(len(disp.gram))
            disp.hw_reset()
        self._sync_tft_power_pins()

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
            elif t == "dc-psu":
                v_net = self.net_of(pid, "VPOS")
                g_net = self.net_of(pid, "GND")
                if g_net:
                    rails["GND"].add(g_net)
                if v_net and bool(p["attrs"].get("enabled", True)):
                    v_set = float(p["attrs"].get("v_set_v", 12.0))
                    # V+ Sumber Daya DC dapat mencatu beban daya (12V) dan juga rel sesuai rentangnya
                    rails["12V"].add(v_net)
                    if 4.2 <= v_set <= 5.6:
                        rails["5V"].add(v_net)
                    elif 2.5 <= v_set <= 3.7:
                        rails["3V3"].add(v_net)
            elif t == "esp32-wroom-32e":
                for pin_name, rail_name in (("VIN", "5V"), ("3V3", "3V3"), ("GND1", "GND"), ("GND2", "GND")):
                    n = self.net_of(pid, pin_name)
                    if n:
                        rails[rail_name].add(n)

        # Propagasi kontak mekanis PowerRelay (COM <-> NO saat energized, COM <-> NC saat de-energized)
        if self.power_relays:
            for _ in range(2):  # 2 pass untuk mendukung relai seri berantai
                for pid, rel in self.power_relays.items():
                    if pid not in self.parts:
                        continue
                    gnd_ok = self._is_on_rail(pid, "GND", "GND", rails)
                    v_coil = 0.0
                    if gnd_ok:
                        if self._is_on_rail(pid, "VCC", "12V", rails):
                            v_coil = float(self.plant.psu.last_telemetry.get("v12_v", self.plant.psu.spec.v12_set_v))
                        elif self._is_on_rail(pid, "VCC", "5V", rails):
                            v_coil = float(self.plant.psu.last_telemetry.get("v5_v", self.plant.psu.spec.v5_set_v))
                        elif self._is_on_rail(pid, "VCC", "3V3", rails):
                            v_coil = float(self.plant.psu.last_telemetry.get("v33_v", self.plant.psu.spec.v33_set_v))

                    in_wired, in_lvl = self._resolve_pin_logic(pid, "IN", rails, default=0)
                    # Jika IN tidak terhubung, koil tidak diaktifkan (sesuai mode active_low/high)
                    if not in_wired:
                        in_lvl = 1 if rel.spec.active_low else 0
                    # Estimasi arus beban relai dari heater_plate atau heater_cell yang terhubung ke kontak NO/NC
                    load_i = 0.0
                    if rel.energized:
                        no_net = self.net_of(pid, "NO")
                        for hpid, hp_part in self.parts.items():
                            if hp_part["type"] == "heater-mosfet" and self.net_of(hpid, "12V") == no_net:
                                hrole = str(hp_part["attrs"].get("role", "plate")).lower()
                                src_tel = self.plant.heater_plate.last_telemetry if hrole == "plate" else self.plant.heater_cell.last_telemetry
                                load_i += float(src_tel.get("i_avg_a", 0.0))
                    rel.update(ctrl_level=in_lvl, coil_supply_v=v_coil, load_current_a=load_i)

                    com_net = self.net_of(pid, "COM")
                    target_pin = "NO" if rel.energized else "NC"
                    dst_net = self.net_of(pid, target_pin)
                    if com_net and dst_net:
                        for rname in ("12V", "5V", "3V3", "GND"):
                            if com_net in rails[rname]:
                                rails[rname].add(dst_net)
                            elif dst_net in rails[rname]:
                                rails[rname].add(com_net)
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
        lvl = 1 if level else 0
        self.gpio_out[gpio_num] = lvl
        if self.tft_displays:
            self._sync_tft_power_pins(changed_gpio=gpio_num)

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
                    if pid in self.pressed_buttons or pid.upper() in self.pressed_buttons or label in self.pressed_buttons:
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
            return float(self.plant.psu.last_telemetry.get("vref_v", 5.0 * (22.0 / 37.0)))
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

    # ---------- Callback HAL: SPI Master & Layar TFT ST7796S ----------

    def _resolve_pin_logic(self, pid: str, pin_id: str, rails: Dict[str, Set[str]], default: int = 0) -> Tuple[bool, int]:
        """Mengembalikan (terhubung, level 0/1) untuk pin kontrol komponen."""
        net = self.net_of(pid, pin_id)
        if not net:
            return (False, default)
        if net in rails["GND"]:
            return (True, 0)
        if net in rails["3V3"] or net in rails["5V"]:
            return (True, 1)
        g = self._connected_esp_gpio(pid, pin_id)
        if g is not None:
            return (True, self.gpio_out.get(g, default))
        return (False, default)

    def _sync_tft_power_pins(self, changed_gpio: Optional[int] = None):
        if not self.tft_displays:
            return
        rails = self._source_nets()
        for pid, disp in self.tft_displays.items():
            if pid not in self.parts:
                continue
            vcc_ok = self._is_on_rail(pid, "VCC", "3V3", rails) or self._is_on_rail(pid, "VCC", "5V", rails)
            gnd_ok = self._is_on_rail(pid, "GND", "GND", rails)
            powered = vcc_ok and gnd_ok

            led_wired, led_lvl = self._resolve_pin_logic(pid, "LED", rails, default=0)
            bl_on = bool(powered and led_wired and led_lvl == 1)

            rst_wired, rst_lvl = self._resolve_pin_logic(pid, "RST", rails, default=1)
            rst_gpio = self._connected_esp_gpio(pid, "RST")

            disp.set_power(
                vdd_v=3.3 if powered else 0.0,
                vddi_v=3.3 if powered else 0.0,
                backlight_on=bl_on,
            )
            if changed_gpio is None or rst_gpio == changed_gpio:
                if rst_wired:
                    if rst_lvl != disp.reset_n:
                        disp.set_reset_pin(rst_lvl)
                else:
                    disp.reset_n = 1

    def hal_spi_init(self, host: int, sck_gpio: int, miso_gpio: int, mosi_gpio: int, cs_gpio: int, clk_hz: int) -> int:
        _ = clk_hz
        self.spi_buses[host] = {
            "sck": sck_gpio,
            "miso": miso_gpio,
            "mosi": mosi_gpio,
            "cs": cs_gpio,
        }
        return 0

    def hal_spi_transfer(self, host: int, tx_bytes: bytes, want_rx: bool = False) -> Tuple[int, bytes]:
        """Menyalurkan transaksi byte 4-Line SPI dari ESP32 ke perangkat slave (ST7796S) di netlist."""
        if not tx_bytes:
            return (0, b"")
        bus = self.spi_buses.get(host, {"sck": 18, "miso": 19, "mosi": 23, "cs": -1})
        if not self.esp32_id or not self.tft_displays:
            return (0, bytes(len(tx_bytes)) if want_rx else b"")

        rails = self._source_nets()
        sck_net = self.net_of(self.esp32_id, f"GPIO{bus['sck']}") if bus["sck"] >= 0 else None
        mosi_net = self.net_of(self.esp32_id, f"GPIO{bus['mosi']}") if bus["mosi"] >= 0 else None
        miso_net = self.net_of(self.esp32_id, f"GPIO{bus['miso']}") if bus["miso"] >= 0 else None

        rx_out = bytearray(len(tx_bytes)) if want_rx else bytearray()

        for pid, disp in self.tft_displays.items():
            if pid not in self.parts:
                continue
            vcc_ok = self._is_on_rail(pid, "VCC", "3V3", rails) or self._is_on_rail(pid, "VCC", "5V", rails)
            gnd_ok = self._is_on_rail(pid, "GND", "GND", rails)
            if not (vcc_ok and gnd_ok):
                continue
            if not sck_net or not mosi_net:
                continue
            if self.net_of(pid, "SCK") != sck_net or self.net_of(pid, "MOSI") != mosi_net:
                continue

            cs_wired, cs_lvl = self._resolve_pin_logic(pid, "CS", rails, default=1)
            if not cs_wired or cs_lvl != 0:
                continue  # CSX HIGH atau tidak terhubung -> ST7796S mengabaikan SCL/SDA

            dc_wired, dc_lvl = self._resolve_pin_logic(pid, "DC", rails, default=0)
            if not dc_wired:
                continue

            rst_wired, rst_lvl = self._resolve_pin_logic(pid, "RST", rails, default=1)
            if rst_wired and rst_lvl == 0:
                continue

            led_wired, led_lvl = self._resolve_pin_logic(pid, "LED", rails, default=0)
            disp.set_power(vdd_v=3.3, vddi_v=3.3, backlight_on=bool(led_wired and led_lvl == 1))

            q = self._tft_read_queue.setdefault(pid, bytearray())
            miso_ok = bool(miso_net and self.net_of(pid, "MISO") == miso_net)

            if dc_lvl == 0:
                q.clear()
                disp.spi_write_bytes(0, tx_bytes, cs_low=True)
                last_cmd = tx_bytes[-1]
                if last_cmd in _ST7796S_READ_CMDS:
                    resp = disp.spi_read_cmd(last_cmd, _ST7796S_READ_CMDS[last_cmd])
                    q.extend(resp)
            else:
                if want_rx and len(q) > 0:
                    if miso_ok:
                        for i in range(len(tx_bytes)):
                            rx_out[i] = q.pop(0) if len(q) > 0 else 0
                    else:
                        for _ in range(min(len(tx_bytes), len(q))):
                            q.pop(0)
                else:
                    disp.spi_write_bytes(1, tx_bytes, cs_low=True)

        return (0, bytes(rx_out) if want_rx else b"")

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
                ap_st = self.plant.air_pump.last_telemetry
                actuators_view[pid] = {
                    "type": t,
                    "wired": (g is not None) and pwr_ok,
                    "on": on,
                    "running": bool(ap_st.get("running", False)) and on,
                    "dead_head": bool(ap_st.get("dead_head", False)) and on,
                    "flow_lpm": ap_st.get("flow_lpm", 0.0) if on else 0.0,
                    "pressure_kpa": ap_st.get("pressure_kpa", 0.0) if on else 0.0,
                    "i_avg_a": ap_st.get("i_avg_a", 0.0) if on else 0.0,
                    "p_elec_w": ap_st.get("p_elec_w", 0.0) if on else 0.0,
                }
            elif t == "solenoid-valve":
                g = self._connected_esp_gpio(pid, "CTRL")
                pwr_ok = self._is_on_rail(pid, "12V", "12V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                on = (g is not None) and pwr_ok and (self.gpio_out.get(g, 0) == 1)
                role = str(p["attrs"].get("role", "v1")).lower()
                if role == "v1":
                    v1_on = v1_on or on
                    v_st = self.plant.valve_v1.last_telemetry
                else:
                    v2_on = v2_on or on
                    v_st = self.plant.valve_v2.last_telemetry
                actuators_view[pid] = {
                    "type": t,
                    "role": role,
                    "wired": (g is not None) and pwr_ok,
                    "on": on,
                    "is_open": bool(v_st.get("is_open", False)),
                    "flow_lpm": v_st.get("flow_lpm", 0.0),
                    "p_coil_w": v_st.get("p_coil_w", 0.0),
                    "t_coil_c": v_st.get("t_coil_c", 22.0),
                }
            elif t == "power-relay":
                rel = self.power_relays.get(p["id"])
                if rel is not None:
                    rel.apply_config(p["attrs"])
            elif t == "heater-mosfet":
                g = self._connected_esp_gpio(pid, "PWM")
                pwr_ok = self._is_on_rail(pid, "12V", "12V", rails) and self._is_on_rail(pid, "GND", "GND", rails)
                duty = self.ledc_duty.get(g, 0.0) if ((g is not None) and pwr_ok) else 0.0
                role = str(p["attrs"].get("role", "plate")).lower()
                if role == "plate":
                    plate_duty = max(plate_duty, duty)
                    hp_st = self.plant.heater_plate.get_status()
                    actuators_view[pid] = {
                        "type": t,
                        "role": role,
                        "wired": (g is not None) and pwr_ok,
                        "duty": round(duty, 3),
                        "t_plate_c": hp_st.get("t_plate_c", round(self.plant.state.t_plate_c, 2)),
                        "p_elec_w": hp_st.get("p_elec_w", 0.0),
                        "i_avg_a": hp_st.get("i_avg_a", 0.0),
                    }
                else:
                    cell_duty = max(cell_duty, duty)
                    hc_st = self.plant.heater_cell.get_status()
                    actuators_view[pid] = {
                        "type": t,
                        "role": role,
                        "wired": (g is not None) and pwr_ok,
                        "duty": round(duty, 3),
                        "t_cell_c": hc_st.get("t_cell_c", round(self.plant.state.t_cell_c, 2)),
                        "rh_cell_pct": hc_st.get("rh_cell_pct", round(self.plant.state.rh_cell_pct, 1)),
                        "p_elec_w": hc_st.get("p_elec_w", 0.0),
                        "i_avg_a": hc_st.get("i_avg_a", 0.0),
                    }
            elif t == "thermal-trip":
                trip_temp_c = float(p["attrs"].get("trip_temp_c", 46.0))
            elif t in ("mq135", "mq3b"):
                if self._is_on_rail(pid, "VH", "5V", rails) and self._is_on_rail(pid, "GND", "GND", rails):
                    sensor_vh[t] = 5.0
            elif t in ("tgs2602", "tgs2620"):
                if self._is_on_rail(pid, "P1_H", "5V", rails) and self._is_on_rail(pid, "P4_GND", "GND", rails):
                    sensor_vh[t] = 5.0

        # Status tampilan TFT ST7796S
        self._sync_tft_power_pins()
        tft_view: Dict[str, Dict[str, Any]] = {}
        for pid, disp in self.tft_displays.items():
            if pid not in self.parts:
                continue
            vcc_ok = self._is_on_rail(pid, "VCC", "3V3", rails) or self._is_on_rail(pid, "VCC", "5V", rails)
            gnd_ok = self._is_on_rail(pid, "GND", "GND", rails)
            sck_g = self._connected_esp_gpio(pid, "SCK")
            mosi_g = self._connected_esp_gpio(pid, "MOSI")
            cs_wired, _ = self._resolve_pin_logic(pid, "CS", rails, default=1)
            dc_wired, _ = self._resolve_pin_logic(pid, "DC", rails, default=0)
            st = disp.get_status()
            st["wired"] = bool(vcc_ok and gnd_ok and sck_g is not None and mosi_g is not None and cs_wired and dc_wired)
            tft_view[pid] = st

        relays_view: Dict[str, Dict[str, Any]] = {}
        relay_plate_r = 0.0
        relay_cell_r = 0.0
        relay_pneu_r = 0.0
        hp_net = None
        hc_net = None
        pneu_nets: Set[str] = set()
        for hpid, hp_part in self.parts.items():
            if hp_part["type"] == "heater-mosfet":
                hrole = str(hp_part["attrs"].get("role", "plate")).lower()
                if hrole == "plate":
                    hp_net = self.net_of(hpid, "12V")
                else:
                    hc_net = self.net_of(hpid, "12V")
            elif hp_part["type"] in ("air-pump", "solenoid-valve"):
                pn = self.net_of(hpid, "12V")
                if pn:
                    pneu_nets.add(pn)
        for pid, rel in self.power_relays.items():
            if pid not in self.parts:
                continue
            relays_view[pid] = rel.get_status()
            active_pin = "NO" if rel.energized else "NC"
            act_net = self.net_of(pid, active_pin)
            if hp_net and act_net == hp_net:
                relay_plate_r += rel.spec.contact_r_ohm
            if hc_net and act_net == hc_net:
                relay_cell_r += rel.spec.contact_r_ohm
            if act_net and act_net in pneu_nets:
                relay_pneu_r += rel.spec.contact_r_ohm
        self.plant.extra_series_r_ohm = relay_plate_r
        self.plant.extra_cell_series_r_ohm = relay_cell_r
        self.plant.extra_pneu_series_r_ohm = relay_pneu_r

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
            "relays": relays_view,
            "psu": self.plant.psu.get_status(),
            "relay_f5": self.plant.relay_f5.get_status(),
            "heater_plate": self.plant.heater_plate.get_status(),
            "heater_cell": self.plant.heater_cell.get_status(),
            "air_pump": self.plant.air_pump.last_telemetry,
            "valve_v1": self.plant.valve_v1.last_telemetry,
            "valve_v2": self.plant.valve_v2.last_telemetry,
            "pneumatics": self.plant.last_pneumatics,
            "lcd_powered": self.lcd_powered,
            "lcd_lines": list(self.lcd_lines),
            "tft_displays": tft_view,
            "esp32_d2_led": (self.gpio_out.get(2, 0) == 1),
        }
