#!/usr/bin/env python3
"""
esp32_runtime.py - Jembatan ctypes antara Firmware C (libesp32_fw.so) & NetlistEngine

Menautkan 12 callback HalSimCallbacks dari firmware/hal.h langsung ke NetlistEngine
dan MilkPlant sehingga main.c berjalan seakan-akan berada di chip ESP32-WROOM-32E-N8 nyata.
"""

import ctypes
import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from engine.netlist import NetlistEngine
from engine.plant_physics import MilkPlant

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LIB_PATH = os.path.join(_ROOT, "firmware", "libesp32_fw.so")

# Tipe callback ctypes yang persis 1:1 dengan HalSimCallbacks di firmware/hal.h
CB_GPIO_CONFIG = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int, ctypes.c_int)
CB_GPIO_WRITE = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int)
CB_GPIO_READ = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int)
CB_LEDC_SETUP = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int, ctypes.c_uint32, ctypes.c_int)
CB_LEDC_SET_DUTY = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_uint32)
CB_I2C_INIT = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint32)
CB_I2C_TRANSFER = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint8,
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.c_int,
)
CB_ONEWIRE_RESET = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int)
CB_ONEWIRE_READ_SP = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_uint8))
CB_MILLIS = ctypes.CFUNCTYPE(ctypes.c_uint64)
CB_LOG_MSG = ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_char_p)
CB_HTTP_POST = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int)
CB_SPI_INIT = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint32)
CB_SPI_TRANSFER = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.POINTER(ctypes.c_uint8),
    ctypes.c_int,
)


class HalSimCallbacks(ctypes.Structure):
    _fields_ = [
        ("gpio_config", CB_GPIO_CONFIG),
        ("gpio_write", CB_GPIO_WRITE),
        ("gpio_read", CB_GPIO_READ),
        ("ledc_setup", CB_LEDC_SETUP),
        ("ledc_set_duty", CB_LEDC_SET_DUTY),
        ("i2c_init", CB_I2C_INIT),
        ("i2c_transfer", CB_I2C_TRANSFER),
        ("onewire_reset", CB_ONEWIRE_RESET),
        ("onewire_read_scratchpad", CB_ONEWIRE_READ_SP),
        ("millis", CB_MILLIS),
        ("log_msg", CB_LOG_MSG),
        ("http_post", CB_HTTP_POST),
        ("spi_init", CB_SPI_INIT),
        ("spi_transfer", CB_SPI_TRANSFER),
    ]


class Esp32Simulator:
    """Objek lengkap satu unit ESP32-WROOM-32E-N8 + Netlist Kabel + Plant Fisik."""

    def __init__(
        self,
        diagram: Optional[Dict[str, Any]] = None,
        milk_class: str = "baik",
        lib_path: str = DEFAULT_LIB_PATH,
        http_handler: Optional[Callable[[str, str], Tuple[int, str]]] = None,
        seed: int = 2026,
        default_env: Optional[Dict[str, Any]] = None,
    ):
        self.lib_path = lib_path
        self.plant = MilkPlant(milk_class=milk_class, seed=seed)
        self.netlist = NetlistEngine(self.plant, diagram=diagram)
        self.http_handler = http_handler
        self.web_online = False

        self.sim_time_s: int = 0
        self.logs: List[str] = []
        self._max_logs: int = 200
        self.on_log: Optional[Callable[[str], None]] = None
        self._http_records: List[Dict[str, Any]] = []

        self._lib = ctypes.CDLL(self.lib_path)
        self._lib.hal_sim_bind.argtypes = [ctypes.POINTER(HalSimCallbacks)]
        self._lib.hal_sim_bind.restype = None
        self._lib.fw_setup.argtypes = []
        self._lib.fw_setup.restype = None
        self._lib.fw_loop_1s.argtypes = []
        self._lib.fw_loop_1s.restype = None
        self._lib.fw_get_status_json.argtypes = [ctypes.c_char_p, ctypes.c_int]
        self._lib.fw_get_status_json.restype = ctypes.c_int
        self._fw_serial_feed = getattr(self._lib, "fw_serial_feed", None)
        if self._fw_serial_feed is not None:
            self._fw_serial_feed.argtypes = [ctypes.c_char_p]
            self._fw_serial_feed.restype = None
        self._fw_process_serial_now = getattr(self._lib, "fw_process_serial_now", None)
        if self._fw_process_serial_now is not None:
            self._fw_process_serial_now.argtypes = []
            self._fw_process_serial_now.restype = None

        self._callbacks = self._build_callbacks()
        self._lib.hal_sim_bind(ctypes.byref(self._callbacks))
        self.reset(milk_class=milk_class, default_env=default_env)

    def _build_callbacks(self) -> HalSimCallbacks:
        def _gpio_config(gpio_num: int, mode: int, pull: int):
            self.netlist.hal_gpio_config(gpio_num, mode, pull)

        def _gpio_write(gpio_num: int, level: int):
            self.netlist.hal_gpio_write(gpio_num, level)

        def _gpio_read(gpio_num: int) -> int:
            return self.netlist.hal_gpio_read(gpio_num)

        def _ledc_setup(channel: int, gpio_num: int, freq_hz: int, res_bits: int):
            self.netlist.hal_ledc_setup(channel, gpio_num, freq_hz, res_bits)

        def _ledc_set_duty(channel: int, duty: int):
            self.netlist.hal_ledc_set_duty(channel, duty)

        def _i2c_init(port: int, sda_gpio: int, scl_gpio: int, clk_hz: int) -> int:
            return self.netlist.hal_i2c_init(port, sda_gpio, scl_gpio, clk_hz)

        def _i2c_transfer(port, addr, tx_ptr, tx_len, rx_ptr, rx_len) -> int:
            tx_bytes = bytes(tx_ptr[i] for i in range(tx_len)) if (tx_ptr and tx_len > 0) else b""
            rc, rx_data = self.netlist.hal_i2c_transfer(
                port, addr, tx_bytes, rx_len, sim_elapsed_s=self.sim_time_s
            )
            if rc == 0 and rx_ptr and rx_len > 0:
                for i in range(min(rx_len, len(rx_data))):
                    rx_ptr[i] = rx_data[i]
            return rc

        def _ow_reset(gpio_num: int) -> int:
            return self.netlist.hal_onewire_reset(gpio_num)

        def _ow_read_sp(gpio_num: int, dev_idx: int, sp_ptr) -> int:
            rc, sp = self.netlist.hal_onewire_read_scratchpad(gpio_num, dev_idx)
            if rc == 0 and sp_ptr:
                for i in range(9):
                    sp_ptr[i] = sp[i]
            return rc

        def _millis() -> int:
            return self.sim_time_s * 1000

        def _log_msg(tag_b: bytes, msg_b: bytes):
            tag = tag_b.decode("utf-8", errors="replace") if tag_b else "LOG"
            msg = msg_b.decode("utf-8", errors="replace") if msg_b else ""
            line = f"[t={self.sim_time_s:4d}s][{tag}] {msg}"
            self.logs.append(line)
            if len(self.logs) > self._max_logs:
                self.logs = self.logs[-self._max_logs:]
            if self.on_log is not None:
                self.on_log(line)

        def _http_post(path_b: bytes, body_b: bytes, resp_buf, resp_max: int) -> int:
            path = path_b.decode("utf-8", errors="replace") if path_b else ""
            body = body_b.decode("utf-8", errors="replace") if body_b else ""
            if self.http_handler is not None:
                code, resp_text = self.http_handler(path, body)
            elif self.web_online:
                code, resp_text = self._default_web_mock(path, body)
            else:
                return -7  # HAL_ERR_HTTP (luring -> memicu fallback lokal & antrean D1)

            if resp_buf and resp_max > 1 and resp_text:
                enc = resp_text.encode("utf-8")[: resp_max - 1] + b"\x00"
                ctypes.memmove(resp_buf, enc, len(enc))
            return code

        def _spi_init(host: int, sck: int, miso: int, mosi: int, cs: int, clk_hz: int) -> int:
            return self.netlist.hal_spi_init(host, sck, miso, mosi, cs, clk_hz)

        def _spi_transfer(host: int, tx_ptr, rx_ptr, length: int) -> int:
            if length <= 0:
                return 0
            if tx_ptr:
                tx_bytes = ctypes.string_at(tx_ptr, length)
            else:
                tx_bytes = bytes(length)
            want_rx = bool(rx_ptr)
            rc, rx_data = self.netlist.hal_spi_transfer(host, tx_bytes, want_rx=want_rx)
            if rc == 0 and rx_ptr and rx_data:
                n = min(length, len(rx_data))
                ctypes.memmove(rx_ptr, rx_data, n)
            return rc

        return HalSimCallbacks(
            CB_GPIO_CONFIG(_gpio_config),
            CB_GPIO_WRITE(_gpio_write),
            CB_GPIO_READ(_gpio_read),
            CB_LEDC_SETUP(_ledc_setup),
            CB_LEDC_SET_DUTY(_ledc_set_duty),
            CB_I2C_INIT(_i2c_init),
            CB_I2C_TRANSFER(_i2c_transfer),
            CB_ONEWIRE_RESET(_ow_reset),
            CB_ONEWIRE_READ_SP(_ow_read_sp),
            CB_MILLIS(_millis),
            CB_LOG_MSG(_log_msg),
            CB_HTTP_POST(_http_post),
            CB_SPI_INIT(_spi_init),
            CB_SPI_TRANSFER(_spi_transfer),
        )

    def _default_web_mock(self, path: str, body: str) -> Tuple[int, str]:
        """Mock ringan server web Skema 2 saat web_online=True (sebelum Tahap 4 SQLite)."""
        try:
            data = json.loads(body)
        except Exception:
            return (400, '{"error":"invalid_json"}')

        if path == "/api/v1/infer":
            # Ambil fitur puncak y_max = (R0 - R)/R0 dari keempat kanal (indeks 0, 5, 10, 15)
            feats = data.get("features", [])
            peaks = [feats[i] for i in (0, 5, 10, 15) if i < len(feats)]
            avg_peak = sum(peaks) / max(len(peaks), 1)
            if avg_peak < 0.62:
                cls_id, probs = 0, [0.90, 0.08, 0.02]
            elif avg_peak < 0.87:
                cls_id, probs = 1, [0.09, 0.82, 0.09]
            else:
                cls_id, probs = 2, [0.02, 0.07, 0.91]
            resp = json.dumps({
                "class_id": cls_id,
                "probs": probs,
                "model_version": "web-konsep-c-v1",
            })
            return (200, resp)

        if path == "/api/v1/records":
            self._http_records.append(data)
            return (200, '{"ack":true,"status":"ok"}')

        return (404, '{"error":"not_found"}')

    def load_diagram(self, diagram: Dict[str, Any], reboot: bool = False):
        self.netlist.load_diagram(diagram)
        if reboot:
            self.reset()

    def reset(
        self,
        milk_class: Optional[str] = None,
        t_milk_start_c: float = 22.0,
        default_env: Optional[Dict[str, Any]] = None,
    ):
        self.sim_time_s = 0
        self.logs.clear()
        self.netlist.pressed_buttons.clear()
        self.netlist.gpio_mode.clear()
        self.netlist.gpio_pull.clear()
        self.netlist.gpio_out.clear()
        self.netlist.ledc_duty.clear()
        self.netlist.reset_displays()
        self.plant.reset(milk_class=milk_class, t_milk_start_c=t_milk_start_c)
        if isinstance(default_env, dict):
            self.plant.apply_env(default_env)
        self._lib.fw_setup()

    def send_serial(self, line: str, process_now: bool = False) -> bool:
        """Mengirim satu baris perintah ke buffer RX UART0 (Serial.available/read)."""
        if self._fw_serial_feed is None:
            return False
        payload = line if line.endswith("\n") else (line + "\n")
        self._fw_serial_feed(payload.encode("utf-8"))
        if process_now and self._fw_process_serial_now is not None:
            self._fw_process_serial_now()
        return True

    def press_button(self, label_or_id: str):
        """Menekan satu tombol fisik selama 1 siklus lalu melepaskannya (edge 1->0->1)."""
        key = label_or_id.upper()
        self.netlist.pressed_buttons.add(key)
        self.step(1)
        self.netlist.pressed_buttons.discard(key)
        self.step(1)

    def step(self, seconds: int = 1):
        """Memajukan simulasi sebanyak `seconds` detik (masing-masing 1 Hz loop firmware + fisika plant)."""
        for _ in range(max(0, int(seconds))):
            # 1. Jalankan 1 siklus loop firmware C (baca sensor via netlist, poll tombol, step FSM)
            self._lib.fw_loop_1s()

            # 2. Selesaikan keluaran fisik berdasarkan kabel yang benar-benar terpasang
            phys = self.netlist.resolve_physical_outputs()

            # 3. Majukan fisika termal & 4 sensor gas MOS berdasarkan keluaran kabel aktual
            self.plant.step(
                dt_s=1.0,
                plate_duty=phys["plate_duty"],
                cell_duty=phys["cell_duty"],
                pump_on=phys["pump_on"],
                v1_clean_on=phys["v1_on"],
                v2_sample_on=phys["v2_on"],
                sensor_vh=phys["sensor_vh"],
                trip_temp_c=phys["trip_temp_c"],
            )
            self.sim_time_s += 1

    def get_firmware_status(self) -> Dict[str, Any]:
        buf = ctypes.create_string_buffer(4096)
        self._lib.fw_get_status_json(buf, len(buf))
        return json.loads(buf.value.decode("utf-8", errors="replace"))

    def get_snapshot(self) -> Dict[str, Any]:
        """Mengembalikan potret lengkap firmware + netlist fisik + plant untuk terminal & web."""
        fw = self.get_firmware_status()
        phys = self.netlist.resolve_physical_outputs()
        return {
            "sim_time_s": self.sim_time_s,
            "web_online": self.web_online,
            "firmware": fw,
            "physical": phys,
            "plant": {
                "milk_class": self.plant.state.milk_class,
                "gas_mode": self.plant.state.gas_mode,
                "lid_closed": self.plant.state.lid_closed,
                "manual_thermal_trip": self.plant.state.manual_thermal_trip,
                "t_ambient_c": round(self.plant.state.t_ambient_c, 1),
                "t_milk_c": round(self.plant.state.t_milk_c, 2),
                "t_plate_c": round(self.plant.state.t_plate_c, 2),
                "t_cell_c": round(self.plant.state.t_cell_c, 2),
                "rh_hs_pct": round(self.plant.state.rh_headspace_pct, 1),
                "rh_cell_pct": round(self.plant.state.rh_cell_pct, 1),
                "gas_chamber_ppm": {k: round(v, 3) for k, v in self.plant.state.gas_chamber_ppm.items()},
                "env": self.plant.get_env(),
            },
            "sensor_diag": self.netlist.last_sensor_diag,
            "logs_tail": self.logs[-12:],
        }
