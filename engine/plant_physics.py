#!/usr/bin/env python3
"""
plant_physics.py - Model Fisika Termal & Headspace Susu + 7 Objek Sensor Datasheet (Konsep C)

Menghubungkan aktuator fisik (hasil penyelesaian netlist kabel) dengan:
  - Model termal 4-node (susu, pelat pemanas, sel sensor, ruang sekitar)
  - Konsentrasi gas headspace susu mentah (NH3, H2S, Etanol, Toluena, VOC) sesuai kelas mutu
  - 4 objek sensor gas dari datasheet resmi: MQ135, MQ-3B, TGS2602, TGS2620
  - 3 probe DS18B20, 2 modul SHT31, dan 2 chip ADS1115
"""

import math
import os
import sys
from dataclasses import dataclass, field
from typing import Dict, Optional

# Pastikan root simulasi_esp32 masuk sys.path
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from sensors.ads1115 import ADS1115Chip
from sensors.ds18b20 import DS18B20Sensor
from sensors.mq135 import MQ135Sensor
from sensors.mq3b import MQ3BSensor
from sensors.sht31 import SHT31Sensor
from sensors.tgs2602 import TGS2602Sensor
from sensors.tgs2620 import TGS2620Sensor


# Profil gas headspace susu mentah pada T_susu = 30 C (ppm)
MILK_GAS_PROFILES: Dict[str, Dict[str, float]] = {
    "bersih": {
        "nh3": 0.0,
        "h2s": 0.0,
        "ethanol": 0.0,
        "toluene": 0.0,
        "voc": 0.0,
    },
    "baik": {
        "nh3": 1.2,
        "h2s": 0.05,
        "ethanol": 8.0,
        "toluene": 0.5,
        "voc": 1.5,
    },
    "marjinal": {
        "nh3": 8.0,
        "h2s": 0.35,
        "ethanol": 48.0,
        "toluene": 3.5,
        "voc": 8.0,
    },
    "buruk": {
        "nh3": 28.0,
        "h2s": 1.50,
        "ethanol": 190.0,
        "toluene": 12.0,
        "voc": 26.0,
    },
}

GAS_KEYS = ("nh3", "h2s", "ethanol", "toluene", "voc")


@dataclass
class PlantState:
    milk_class: str = "baik"
    gas_mode: str = "pneumatic"  # "pneumatic" (aliran pompa+V2+cawan) atau "direct" (paparan udara langsung)
    t_ambient_c: float = 21.0
    t_milk_c: float = 22.0
    t_plate_c: float = 24.0
    t_cell_c: float = 35.8
    t_headspace_c: float = 26.0
    rh_headspace_pct: float = 80.0
    rh_cell_pct: float = 54.0
    env_rh_pct: float = 54.0
    lid_closed: bool = True
    manual_thermal_trip: bool = False
    custom_gas_ppm: Dict[str, float] = field(
        default_factory=lambda: dict(MILK_GAS_PROFILES["baik"])
    )
    gas_chamber_ppm: Dict[str, float] = field(
        default_factory=lambda: {k: 0.0 for k in GAS_KEYS}
    )


class MilkPlant:
    """Plant fisik cawan susu + ruang sensor + seluruh objek sensor datasheet sistem e-nose."""

    def __init__(self, milk_class: str = "baik", seed: int = 2026):
        self.state = PlantState(milk_class=milk_class)

        # 4 Sensor Gas MOS dari datasheet resmi
        self.mq135 = MQ135Sensor(seed=seed + 1)
        self.mq3b = MQ3BSensor(seed=seed + 2)
        self.tgs2602 = TGS2602Sensor(seed=seed + 3)
        self.tgs2620 = TGS2620Sensor(seed=seed + 4)

        # 3 Probe Suhu DS18B20 pada bus 1-Wire GPIO4
        self.ds_milk = DS18B20Sensor(rom_id="28-00000A1B2C01", role="probe_susu", calibration_offset_c=-0.08, seed=seed + 10)
        self.ds_plate = DS18B20Sensor(rom_id="28-00000A1B2C02", role="probe_pelat", calibration_offset_c=-0.08, seed=seed + 11)
        self.ds_cell = DS18B20Sensor(rom_id="28-00000A1B2C03", role="probe_sel", calibration_offset_c=-0.08, seed=seed + 12)

        # 2 Sensor Suhu & RH SHT31 (0x44 headspace, 0x45 sel sensor)
        self.sht_hs = SHT31Sensor(i2c_addr=0x44, role="headspace", seed=seed + 20)
        self.sht_cell = SHT31Sensor(i2c_addr=0x45, role="ruang_sensor", seed=seed + 21)

        # 2 Chip ADC 16-bit ADS1115 (0x48 & 0x49)
        self.ads1 = ADS1115Chip(0x48, {0: "MQ135", 1: "MQ3B", 2: "VREF_5V", 3: "CADANGAN"}, seed=seed + 30)
        self.ads2 = ADS1115Chip(0x49, {0: "TGS2602", 1: "TGS2620", 2: "CADANGAN", 3: "CADANGAN"}, seed=seed + 31)

        self.reset(milk_class=milk_class)

    def reset(self, milk_class: Optional[str] = None, t_milk_start_c: float = 22.0):
        if milk_class is not None:
            if milk_class not in MILK_GAS_PROFILES and milk_class != "kustom":
                raise ValueError(f"Kelas susu tidak dikenal: {milk_class}")
            self.state.milk_class = milk_class
        if self.state.milk_class in MILK_GAS_PROFILES:
            self.state.custom_gas_ppm = dict(MILK_GAS_PROFILES[self.state.milk_class])

        self.state.t_milk_c = t_milk_start_c
        self.state.t_plate_c = max(t_milk_start_c + 2.0, 24.0)
        self.state.t_cell_c = self.state.t_ambient_c if self.state.gas_mode == "direct" else 35.8
        self.state.t_headspace_c = t_milk_start_c + 3.0
        self.state.rh_headspace_pct = self.state.env_rh_pct if self.state.gas_mode == "direct" else 80.0
        self.state.rh_cell_pct = self.state.env_rh_pct
        self.state.lid_closed = True
        self.state.manual_thermal_trip = False
        if self.state.gas_mode == "direct":
            self.state.gas_chamber_ppm = {k: float(self.state.custom_gas_ppm.get(k, 0.0)) for k in GAS_KEYS}
        else:
            self.state.gas_chamber_ppm = {k: 0.0 for k in GAS_KEYS}

        for s in (self.mq135, self.mq3b, self.tgs2602, self.tgs2620):
            s.reset_to_clean_air(temp_c=self.state.t_cell_c, rh_pct=self.state.rh_cell_pct)
            if self.state.gas_mode == "direct":
                # Sinkronkan kondisi awal ke konsentrasi udara lingkungan saat mode paparan langsung
                s.step(dt_s=0.1, gas_ppm=self.state.gas_chamber_ppm, temp_c=self.state.t_cell_c, rh_pct=self.state.rh_cell_pct, vh_v=5.0)

    def set_milk_class(self, milk_class: str):
        if milk_class not in MILK_GAS_PROFILES and milk_class != "kustom":
            raise ValueError(f"Kelas susu tidak dikenal: {milk_class}")
        self.state.milk_class = milk_class
        if milk_class in MILK_GAS_PROFILES:
            self.state.custom_gas_ppm = dict(MILK_GAS_PROFILES[milk_class])

    def apply_env(self, cfg: Dict):
        """Memperbarui parameter lingkungan (mode gas, preset, ppm, suhu, RH, tutup, trip)."""
        st = self.state
        if "gas_mode" in cfg and cfg["gas_mode"] in ("pneumatic", "direct"):
            st.gas_mode = str(cfg["gas_mode"])
            if st.gas_mode == "direct":
                st.t_cell_c = st.t_ambient_c
                st.rh_cell_pct = st.env_rh_pct

        preset = cfg.get("preset") or cfg.get("milk_class")
        if preset in MILK_GAS_PROFILES:
            st.milk_class = str(preset)
            st.custom_gas_ppm = dict(MILK_GAS_PROFILES[st.milk_class])
        elif preset == "kustom":
            st.milk_class = "kustom"

        gas_in = cfg.get("gas_ppm")
        if isinstance(gas_in, dict):
            changed = False
            for k in GAS_KEYS:
                if k in gas_in:
                    val = max(0.0, min(1000.0, float(gas_in[k])))
                    if abs(val - st.custom_gas_ppm.get(k, 0.0)) > 1e-6:
                        changed = True
                    st.custom_gas_ppm[k] = val
            if changed and preset not in MILK_GAS_PROFILES:
                st.milk_class = "kustom"

        if "t_ambient_c" in cfg:
            st.t_ambient_c = max(0.0, min(55.0, float(cfg["t_ambient_c"])))
            if st.gas_mode == "direct":
                st.t_cell_c = st.t_ambient_c
        if "t_milk_c" in cfg:
            st.t_milk_c = max(5.0, min(55.0, float(cfg["t_milk_c"])))
        if "rh_pct" in cfg:
            st.env_rh_pct = max(15.0, min(95.0, float(cfg["rh_pct"])))
            if st.gas_mode == "direct":
                st.rh_cell_pct = st.env_rh_pct
                st.rh_headspace_pct = st.env_rh_pct
        if "lid_closed" in cfg:
            st.lid_closed = bool(cfg["lid_closed"])
        if "manual_thermal_trip" in cfg:
            st.manual_thermal_trip = bool(cfg["manual_thermal_trip"])

    def get_env(self) -> Dict:
        st = self.state
        return {
            "gas_mode": st.gas_mode,
            "preset": st.milk_class,
            "gas_ppm": {k: round(float(st.custom_gas_ppm.get(k, 0.0)), 2) for k in GAS_KEYS},
            "t_ambient_c": round(st.t_ambient_c, 1),
            "t_milk_c": round(st.t_milk_c, 1),
            "rh_pct": round(st.env_rh_pct, 1),
            "lid_closed": st.lid_closed,
            "manual_thermal_trip": st.manual_thermal_trip,
        }

    def is_thermal_trip_active(self, trip_temp_c: float = 46.0) -> bool:
        """Pengaman perangkat keras F5 (independen dari ESP32): memutus pemanas bila >46 C atau dipicu manual."""
        return (
            self.state.manual_thermal_trip
            or self.state.t_plate_c >= trip_temp_c
            or self.state.t_cell_c >= trip_temp_c
        )

    def step(
        self,
        dt_s: float,
        plate_duty: float,
        cell_duty: float,
        pump_on: bool,
        v1_clean_on: bool,
        v2_sample_on: bool,
        sensor_vh: Dict[str, float],
        trip_temp_c: float = 46.0,
    ):
        """Memajukan fisika termal, aliran gas headspace, dan dinamika 4 sensor MOS selama dt_s detik."""
        st = self.state

        # Relai pengaman panas F5 memotong daya pemanas secara fisik jika trip
        trip_active = self.is_thermal_trip_active(trip_temp_c)
        eff_plate = 0.0 if trip_active else max(0.0, min(1.0, plate_duty))
        eff_cell = 0.0 if trip_active else max(0.0, min(1.0, cell_duty))

        # 1-3. Dinamika termal & konsentrasi gas tergantung mode lingkungan ("pneumatic" vs "direct")
        profile = (
            st.custom_gas_ppm
            if st.milk_class == "kustom"
            else MILK_GAS_PROFILES.get(st.milk_class, st.custom_gas_ppm)
        )

        if st.gas_mode == "direct":
            # Mode paparan udara langsung: ppm, suhu ruang, dan RH langsung mengenai sensor
            tau_direct = 1.6
            alpha = 1.0 - math.exp(-dt_s / tau_direct)
            for gas in GAS_KEYS:
                tgt = float(st.custom_gas_ppm.get(gas, 0.0))
                st.gas_chamber_ppm[gas] += (tgt - st.gas_chamber_ppm[gas]) * alpha
            st.t_cell_c += (st.t_ambient_c - st.t_cell_c) * alpha
            st.t_headspace_c = st.t_ambient_c
            st.rh_cell_pct += (st.env_rh_pct - st.rh_cell_pct) * alpha
            st.rh_headspace_pct = st.rh_cell_pct
        else:
            # 1. Dinamika termal pelat pemanas -> cawan susu (dirancang mencapai 30 C dalam ~40-60 detik)
            p_plate = eff_plate * 2.2
            st.t_plate_c += dt_s * (p_plate - 0.065 * (st.t_plate_c - st.t_milk_c) - 0.025 * (st.t_plate_c - st.t_ambient_c))
            st.t_milk_c += dt_s * (0.048 * (st.t_plate_c - st.t_milk_c) - 0.008 * (st.t_milk_c - st.t_ambient_c))

            # 2. Dinamika termal ruang sel sensor (target 36-37 C)
            p_cell = eff_cell * 0.95
            st.t_cell_c += dt_s * (p_cell - 0.022 * (st.t_cell_c - st.t_ambient_c))
            st.t_headspace_c = 0.65 * st.t_milk_c + 0.35 * st.t_ambient_c + 1.2

            # 3. Aliran gas ke ruang sel sensor tergantung pompa & posisi katup V1/V2
            # Faktor penguapan headspace meningkat terhadap suhu susu (acuan 30 C)
            evap_factor = math.exp(0.055 * (st.t_milk_c - 30.0))

            if pump_on and v2_sample_on and not v1_clean_on and st.lid_closed:
                # Mode PAPARAN: menarik gas headspace dari cawan susu ke sel sensor
                tau_flow = 5.0
                for gas, base_ppm in profile.items():
                    tgt = base_ppm * evap_factor
                    st.gas_chamber_ppm[gas] += (tgt - st.gas_chamber_ppm[gas]) * (1.0 - math.exp(-dt_s / tau_flow))
                rh_cell_tgt = min(95.0, st.env_rh_pct + 8.0)
            elif pump_on and v1_clean_on and not v2_sample_on:
                # Mode BILAS / GARIS DASAR: membilas ruang sel dengan udara bersih kering
                tau_purge = 6.0
                for gas in st.gas_chamber_ppm:
                    st.gas_chamber_ppm[gas] *= math.exp(-dt_s / tau_purge)
                rh_cell_tgt = max(15.0, st.env_rh_pct - 3.0)
            else:
                # Pompa mati -> peluruhan difusi lambat
                for gas in st.gas_chamber_ppm:
                    st.gas_chamber_ppm[gas] *= math.exp(-dt_s / 60.0)
                rh_cell_tgt = st.env_rh_pct

            st.rh_cell_pct += (rh_cell_tgt - st.rh_cell_pct) * (1.0 - math.exp(-dt_s / 12.0))
            st.rh_headspace_pct = max(55.0, min(95.0, 74.0 + 0.55 * (st.t_milk_c - 20.0)))

        # 4. Majukan dinamika 4 sensor gas MOS berdasarkan VH yang benar-benar diterima lewat kabel
        for key, sensor_obj in (
            ("mq135", self.mq135),
            ("mq3b", self.mq3b),
            ("tgs2602", self.tgs2602),
            ("tgs2620", self.tgs2620),
        ):
            vh_v = sensor_vh.get(key, 0.0)
            sensor_obj.step(
                dt_s=dt_s,
                gas_ppm=st.gas_chamber_ppm,
                temp_c=st.t_cell_c,
                rh_pct=st.rh_cell_pct,
                vh_v=vh_v,
            )

    def get_sensor_object(self, comp_type: str):
        return {
            "mq135": self.mq135,
            "mq3b": self.mq3b,
            "tgs2602": self.tgs2602,
            "tgs2620": self.tgs2620,
        }[comp_type]

    def read_ds18b20_by_role(self, role: str, vdd_v: float = 3.3, bus_connected: bool = True) -> Dict:
        if role == "milk":
            return self.ds_milk.read(self.state.t_milk_c, vdd_v=vdd_v, bus_connected=bus_connected)
        if role == "plate":
            return self.ds_plate.read(self.state.t_plate_c, vdd_v=vdd_v, bus_connected=bus_connected)
        return self.ds_cell.read(self.state.t_cell_c, vdd_v=vdd_v, bus_connected=bus_connected)

    def read_sht31_by_role(self, role: str, vdd_v: float = 3.3, i2c_connected: bool = True) -> Dict:
        if role == "headspace":
            return self.sht_hs.read(self.state.t_headspace_c, self.state.rh_headspace_pct, vdd_v=vdd_v, i2c_connected=i2c_connected)
        return self.sht_cell.read(self.state.t_cell_c, self.state.rh_cell_pct, vdd_v=vdd_v, i2c_connected=i2c_connected)
