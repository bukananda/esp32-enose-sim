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

from component.actuators.air_pump import AirPump
from component.actuators.heater_cell import HeaterCell
from component.actuators.heater_plate import HeaterPlate
from component.actuators.relay import ThermalSafetyRelay
from component.actuators.solenoid_valve import SolenoidValve, SolenoidValveSpec
from component.power.psu import PowerSupply
from component.sensors.ads1115 import ADS1115Chip
from component.sensors.ds18b20 import DS18B20Sensor
from component.sensors.mq135 import MQ135Sensor
from component.sensors.mq3b import MQ3BSensor
from component.sensors.sht31 import SHT31Sensor
from component.sensors.tgs2602 import TGS2602Sensor
from component.sensors.tgs2620 import TGS2620Sensor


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

        # Sumber daya, pengaman relai F5, & aktuator berbasis fisika nyata
        self.psu = PowerSupply()
        self.relay_f5 = ThermalSafetyRelay()
        self.heater_plate = HeaterPlate()
        self.heater_cell = HeaterCell()
        self.air_pump = AirPump()
        self.valve_v1 = SolenoidValve(SolenoidValveSpec(role="v1", label="V1_BERSIH"))
        self.valve_v2 = SolenoidValve(SolenoidValveSpec(role="v2", label="V2_GAS"))
        self.extra_series_r_ohm: float = 0.0       # Resistansi kontak relai seri pada heater_plate
        self.extra_cell_series_r_ohm: float = 0.0  # Resistansi kontak relai seri pada heater_cell
        self.extra_pneu_series_r_ohm: float = 0.0  # Resistansi kontak relai seri pada bus pneumatik
        self.last_pneumatics: Dict[str, object] = {}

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
        self.psu.reset_ocp()
        self.relay_f5.manual_trip = False
        self.relay_f5.tripped = False
        self.relay_f5.trip_reason = "NORMAL"
        self.relay_f5.update(
            t_plate_c=self.state.t_plate_c,
            t_cell_c=self.state.t_cell_c,
            load_current_a=0.0,
            supply_12v_v=self.psu.spec.v12_set_v if self.psu.spec.enabled else 0.0,
        )
        self.psu.evaluate_loads({}, {}, {"esp32": 0.16})
        self.heater_plate.spec.supply_voltage_v = self.psu.spec.v12_set_v if self.psu.spec.enabled else 0.0
        self.heater_plate.spec.max_current_a = self.psu.spec.i12_max_a
        self.heater_plate._refresh_telemetry(
            duty=0.0,
            t_plate_c=self.state.t_plate_c,
            t_milk_c=self.state.t_milk_c,
            t_amb_c=self.state.t_ambient_c,
            trip_active=self.is_thermal_trip_active(),
        )
        self.heater_cell.spec.supply_voltage_v = self.psu.spec.v12_set_v if self.psu.spec.enabled else 0.0
        self.heater_cell.spec.max_current_a = self.psu.spec.i12_max_a
        v12_init = self.psu.spec.v12_set_v if self.psu.spec.enabled else 0.0
        self.valve_v1.step(cmd_on=False, supply_voltage_v=v12_init, dt_s=0.0, t_amb_c=self.state.t_ambient_c)
        self.valve_v2.step(cmd_on=False, supply_voltage_v=v12_init, dt_s=0.0, t_amb_c=self.state.t_ambient_c)
        self.air_pump.evaluate(duty=0.0, downstream_r_kpa_lpm=None, supply_voltage_v=v12_init)
        self.last_pneumatics = {
            "mode": "DIAM",
            "flow_total_lpm": 0.0,
            "flow_clean_lpm": 0.0,
            "flow_sample_lpm": 0.0,
            "pressure_kpa": 0.0,
            "dead_head": False,
            "tau_exchange_s": 0.0,
        }
        self.heater_cell._refresh_telemetry(
            duty=0.0,
            t_cell_c=self.state.t_cell_c,
            t_amb_c=self.state.t_ambient_c,
            t_inlet_c=self.state.t_ambient_c,
            rh_inlet_pct=self.state.env_rh_pct,
            airflow_lpm=0.0,
            trip_active=self.is_thermal_trip_active(),
        )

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

        cell_idle = (self.heater_cell.last_duty <= 0.01)
        prev_amb = st.t_ambient_c
        if "t_ambient_c" in cfg:
            st.t_ambient_c = max(0.0, min(55.0, float(cfg["t_ambient_c"])))
            if st.gas_mode == "direct" or (cell_idle and abs(st.t_cell_c - prev_amb) <= 1.0):
                st.t_cell_c = st.t_ambient_c
        if "t_milk_c" in cfg:
            st.t_milk_c = max(5.0, min(60.0, float(cfg["t_milk_c"])))
            if self.heater_plate.last_duty <= 0.01:
                st.t_plate_c = st.t_milk_c
        if "t_cell_c" in cfg:
            st.t_cell_c = max(5.0, min(60.0, float(cfg["t_cell_c"])))
        rh_val = cfg.get("rh_pct", cfg.get("env_rh_pct"))
        if rh_val is not None:
            st.env_rh_pct = max(15.0, min(95.0, float(rh_val)))
            if st.gas_mode == "direct" or "t_cell_c" in cfg or (cell_idle and abs(st.t_cell_c - st.t_ambient_c) <= 1.0):
                st.rh_cell_pct = st.env_rh_pct
                st.rh_headspace_pct = st.env_rh_pct
        if "lid_closed" in cfg:
            st.lid_closed = bool(cfg["lid_closed"])
        if "manual_thermal_trip" in cfg:
            st.manual_thermal_trip = bool(cfg["manual_thermal_trip"])
            self.relay_f5.manual_trip = st.manual_thermal_trip
        self.relay_f5.update(
            t_plate_c=st.t_plate_c,
            t_cell_c=st.t_cell_c,
            load_current_a=0.0,
            supply_12v_v=self.psu.last_telemetry.get("v12_v", self.psu.spec.v12_set_v),
        )
        self.heater_plate._refresh_telemetry(
            duty=self.heater_plate.last_duty,
            t_plate_c=st.t_plate_c,
            t_milk_c=st.t_milk_c,
            t_amb_c=st.t_ambient_c,
            trip_active=self.is_thermal_trip_active(),
        )
        self.heater_cell._refresh_telemetry(
            duty=self.heater_cell.last_duty,
            t_cell_c=st.t_cell_c,
            t_amb_c=st.t_ambient_c,
            t_inlet_c=st.t_ambient_c,
            rh_inlet_pct=st.env_rh_pct,
            airflow_lpm=0.0,
            trip_active=self.is_thermal_trip_active(),
        )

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

    def is_thermal_trip_active(self, trip_temp_c: Optional[float] = None) -> bool:
        """Pengaman perangkat keras F5 (independen dari ESP32): memutus pemanas bila >=ambang atau trip manual."""
        if trip_temp_c is not None:
            self.relay_f5.spec.trip_temp_c = float(trip_temp_c)
        self.relay_f5.manual_trip = bool(self.state.manual_thermal_trip)
        st_f5 = self.relay_f5.update(
            t_plate_c=self.state.t_plate_c,
            t_cell_c=self.state.t_cell_c,
            load_current_a=self.heater_plate.last_telemetry.get("i_avg_a", 0.0),
            supply_12v_v=self.psu.last_telemetry.get("v12_v", self.psu.spec.v12_set_v),
        )
        return bool(st_f5["tripped"])

    def step(
        self,
        dt_s: float,
        plate_duty: float,
        cell_duty: float,
        pump_on: bool,
        v1_clean_on: bool,
        v2_sample_on: bool,
        sensor_vh: Dict[str, float],
        trip_temp_c: Optional[float] = None,
    ):
        """Memajukan rantai listrik PSU -> Relai F5 -> HeaterPlate, termal, gas, & 4 sensor MOS."""
        st = self.state

        # 0. Evaluasi Relai Pengaman Panas F5 & Sumber Daya PSU (droop, limit arus, OCP)
        trip_active = self.is_thermal_trip_active(trip_temp_c)
        eff_plate = 0.0 if trip_active else max(0.0, min(1.0, plate_duty))
        eff_cell = 0.0 if trip_active else max(0.0, min(1.0, cell_duty))

        loads_12v_fixed: Dict[str, float] = {}
        if not trip_active:
            loads_12v_fixed["relay_f5_coil"] = self.relay_f5.spec.coil_hold_current_a

        resistive_12v: Dict[str, float] = {}
        if eff_plate > 0.01 and not trip_active:
            r_on = (
                self.heater_plate.spec.resistance_ohm
                + self.heater_plate.spec.mosfet_rds_on_ohm
                + self.relay_f5.spec.contact_r_ohm
                + self.extra_series_r_ohm
            )
            resistive_12v["heater_plate"] = r_on / eff_plate
        if eff_cell > 0.01 and not trip_active:
            r_cell_on = (
                self.heater_cell.spec.resistance_ohm
                + self.heater_cell.spec.mosfet_rds_on_ohm
                + self.relay_f5.spec.contact_r_ohm
                + self.extra_cell_series_r_ohm
            )
            resistive_12v["heater_cell"] = r_cell_on / eff_cell

        # Beban resistif nyata koil katup solenoid V1/V2 & pompa udara diafragma pada bus 12V PSU
        r_v1 = self.valve_v1.effective_electrical_resistance_ohm(v1_clean_on, extra_series_r_ohm=self.extra_pneu_series_r_ohm)
        if r_v1 is not None:
            resistive_12v["valve_v1"] = r_v1
        r_v2 = self.valve_v2.effective_electrical_resistance_ohm(v2_sample_on, extra_series_r_ohm=self.extra_pneu_series_r_ohm)
        if r_v2 is not None:
            resistive_12v["valve_v2"] = r_v2
        est_dead_head = bool(pump_on and not (
            (not v1_clean_on if self.valve_v1.spec.normally_open else v1_clean_on)
            or (not v2_sample_on if self.valve_v2.spec.normally_open else v2_sample_on)
        ))
        r_pump = self.air_pump.effective_resistance_ohm(
            1.0 if pump_on else 0.0,
            dead_head=est_dead_head,
            extra_series_r_ohm=self.extra_pneu_series_r_ohm,
        )
        if r_pump is not None:
            resistive_12v["pump"] = r_pump

        loads_5v: Dict[str, float] = {}
        if sensor_vh.get("mq135", 0.0) > 1.0:
            loads_5v["mq135"] = 0.16
        if sensor_vh.get("mq3b", 0.0) > 1.0:
            loads_5v["mq3b"] = 0.16
        if sensor_vh.get("tgs2602", 0.0) > 1.0:
            loads_5v["tgs2602"] = 0.056
        if sensor_vh.get("tgs2620", 0.0) > 1.0:
            loads_5v["tgs2620"] = 0.042

        loads_33v: Dict[str, float] = {"esp32": 0.16, "peripherals": 0.02}

        psu_st = self.psu.evaluate_loads(
            loads_12v_a=loads_12v_fixed,
            loads_5v_a=loads_5v,
            loads_33v_a=loads_33v,
            resistive_12v_ohm=resistive_12v,
        )

        # Tegangan aktual dari PSU -> melewati kontak relai F5 -> masuk ke heater_plate & heater_cell!
        i_hp_branch = psu_st["loads_12v_a"].get("heater_plate", 0.0)
        i_hc_branch = psu_st["loads_12v_a"].get("heater_cell", 0.0)
        f5_st = self.relay_f5.update(
            t_plate_c=st.t_plate_c,
            t_cell_c=st.t_cell_c,
            load_current_a=i_hp_branch + i_hc_branch,
            supply_12v_v=psu_st["v12_v"],
        )
        # Relai F5 hanya meneruskan daya jika tidak trip dan tegangan PSU aktif (>0,5V)
        power_ok = (not f5_st["tripped"]) and (not psu_st["ocp_12v"]) and (psu_st["v12_v"] > 0.5)
        v_relay_drop = i_hp_branch * self.extra_series_r_ohm
        v_cell_relay_drop = i_hc_branch * self.extra_cell_series_r_ohm
        v_to_heater = max(0.0, float(psu_st["v12_v"]) - float(f5_st["contact_v_drop_v"]) - v_relay_drop) if power_ok else 0.0
        v_to_cell = max(0.0, float(psu_st["v12_v"]) - float(f5_st["contact_v_drop_v"]) - v_cell_relay_drop) if power_ok else 0.0
        eff_trip = (not power_ok)

        self.heater_plate.spec.supply_voltage_v = v_to_heater
        self.heater_plate.spec.max_current_a = self.psu.spec.i12_max_a
        self.heater_cell.spec.supply_voltage_v = v_to_cell
        self.heater_cell.spec.max_current_a = self.psu.spec.i12_max_a

        # 1-3. Dinamika termal & konsentrasi gas tergantung mode lingkungan ("pneumatic" vs "direct")
        profile = (
            st.custom_gas_ppm
            if st.milk_class == "kustom"
            else MILK_GAS_PROFILES.get(st.milk_class, st.custom_gas_ppm)
        )

        # 1. Dinamika termal pelat pemanas -> cawan susu menggunakan model fisika HeaterPlate nyata
        st.t_plate_c, st.t_milk_c = self.heater_plate.step_thermal(
            dt_s=dt_s,
            duty=eff_plate,
            t_plate_c=st.t_plate_c,
            t_milk_c=st.t_milk_c,
            t_amb_c=st.t_ambient_c,
            trip_active=eff_trip,
        )
        if psu_st["limited_12v"]:
            self.heater_plate.last_telemetry["current_limited"] = True

        # 2. Evaluasi jaringan pneumatik nyata: Solenoid V1 (Udara Bersih) + V2 (Gas Susu) + Pompa Diafragma
        v12_bus = 0.0 if psu_st["ocp_12v"] else float(psu_st["v12_v"])
        i_pneu_bus = (
            psu_st["loads_12v_a"].get("pump", 0.0)
            + psu_st["loads_12v_a"].get("valve_v1", 0.0)
            + psu_st["loads_12v_a"].get("valve_v2", 0.0)
        )
        v_pneu_actual = max(0.0, v12_bus - i_pneu_bus * self.extra_pneu_series_r_ohm)

        self.valve_v1.step(
            cmd_on=bool(v1_clean_on),
            supply_voltage_v=v_pneu_actual,
            dt_s=dt_s,
            t_amb_c=st.t_ambient_c,
            extra_series_r_ohm=self.extra_pneu_series_r_ohm,
        )
        self.valve_v2.step(
            cmd_on=bool(v2_sample_on),
            supply_voltage_v=v_pneu_actual,
            dt_s=dt_s,
            t_amb_c=st.t_ambient_c,
            extra_series_r_ohm=self.extra_pneu_series_r_ohm,
        )

        v1_open = self.valve_v1.is_open
        v2_open = self.valve_v2.is_open
        r1_flow = self.valve_v1.effective_flow_resistance_kpa_lpm()
        r2_flow = self.valve_v2.effective_flow_resistance_kpa_lpm()
        if v1_open and v2_open:
            r_down = 1.0 / ((1.0 / max(r1_flow, 0.1)) + (1.0 / max(r2_flow, 0.1)))
        elif v1_open:
            r_down = r1_flow
        elif v2_open:
            r_down = r2_flow
        else:
            r_down = None

        pump_st = self.air_pump.evaluate(
            duty=1.0 if pump_on else 0.0,
            downstream_r_kpa_lpm=r_down,
            supply_voltage_v=v_pneu_actual,
            extra_series_r_ohm=self.extra_pneu_series_r_ohm,
            chamber_volume_ml=self.heater_cell.spec.chamber_volume_ml,
        )
        q_total = float(pump_st["flow_lpm"])
        if v1_open and v2_open and q_total > 0.0:
            g1 = 1.0 / max(r1_flow, 0.1)
            g2 = 1.0 / max(r2_flow, 0.1)
            q_clean = q_total * (g1 / (g1 + g2))
            q_sample = q_total * (g2 / (g1 + g2))
        elif v1_open:
            q_clean, q_sample = q_total, 0.0
        elif v2_open:
            q_clean, q_sample = 0.0, q_total
        else:
            q_clean, q_sample = 0.0, 0.0

        self.valve_v1.last_telemetry["flow_lpm"] = round(q_clean, 3)
        self.valve_v1.last_telemetry["delta_p_kpa"] = round(q_clean * r1_flow, 1) if v1_open else 0.0
        self.valve_v2.last_telemetry["flow_lpm"] = round(q_sample, 3)
        self.valve_v2.last_telemetry["delta_p_kpa"] = round(q_sample * r2_flow, 1) if v2_open else 0.0

        if pump_st["dead_head"]:
            pneu_mode = "BUNTU (DEAD-HEAD)"
        elif q_sample > 0.02 and q_clean > 0.02:
            pneu_mode = "CAMPURAN (V1+V2)"
        elif q_sample > 0.02 and st.lid_closed:
            pneu_mode = "SAMPLING (V2)"
        elif q_sample > 0.02 and not st.lid_closed:
            pneu_mode = "TUTUP TERBUKA"
        elif q_clean > 0.02:
            pneu_mode = "BILAS (V1)"
        else:
            pneu_mode = "DIAM"

        self.last_pneumatics = {
            "mode": pneu_mode,
            "flow_total_lpm": round(q_total, 3),
            "flow_clean_lpm": round(q_clean, 3),
            "flow_sample_lpm": round(q_sample, 3),
            "pressure_kpa": pump_st["pressure_kpa"],
            "dead_head": bool(pump_st["dead_head"]),
            "tau_exchange_s": pump_st["tau_exchange_s"],
        }

        # 3. Dinamika termal & anti-kondensasi ruang sel sensor menggunakan model fisika HeaterCell nyata
        is_sampling_hs = bool(q_sample > 0.02 and st.lid_closed)
        is_purging = bool(q_clean > 0.02 and q_sample <= 0.02)

        # Efek pendinginan evaporatif & konveksi paksa halus pada cawan susu saat Pompa + V2 menyedot headspace
        if is_sampling_hs and dt_s > 0.0:
            c_milk = max(50.0, float(self.heater_plate.thermal_parameters()["c_milk_j_k"]))
            dt_grad = max(0.0, st.t_milk_c - st.t_ambient_c)
            q_evap_w = 0.55 * q_sample * (0.45 + 0.08 * dt_grad)
            st.t_milk_c = max(st.t_ambient_c - 1.0, st.t_milk_c - (q_evap_w / c_milk) * dt_s)
            self.heater_plate.last_telemetry["t_milk_c"] = round(st.t_milk_c, 2)

        airflow_lpm = q_total
        if q_total > 0.02:
            frac_s = (q_sample / q_total) if st.lid_closed else 0.0
            t_inlet_c = frac_s * st.t_headspace_c + (1.0 - frac_s) * st.t_ambient_c
            rh_inlet_pct = frac_s * st.rh_headspace_pct + (1.0 - frac_s) * st.env_rh_pct
        else:
            t_inlet_c = st.t_ambient_c
            rh_inlet_pct = st.env_rh_pct

        if st.gas_mode == "direct" and eff_cell <= 0.01:
            # Mode paparan udara langsung (tanpa heater_cell aktif, mis. uji MQ-135): ikut suhu/RH ruang
            tau_direct = 1.6
            alpha = 1.0 - math.exp(-dt_s / tau_direct)
            for gas in GAS_KEYS:
                tgt = float(st.custom_gas_ppm.get(gas, 0.0))
                st.gas_chamber_ppm[gas] += (tgt - st.gas_chamber_ppm[gas]) * alpha
            st.t_cell_c += (st.t_ambient_c - st.t_cell_c) * alpha
            st.t_headspace_c = 0.65 * st.t_milk_c + 0.35 * st.t_ambient_c + 1.2
            st.rh_cell_pct += (st.env_rh_pct - st.rh_cell_pct) * alpha
            st.rh_headspace_pct = st.rh_cell_pct
            self.heater_cell._refresh_telemetry(
                duty=0.0, t_cell_c=st.t_cell_c, t_amb_c=st.t_ambient_c,
                t_inlet_c=st.t_ambient_c, rh_inlet_pct=st.env_rh_pct,
                airflow_lpm=0.0, trip_active=eff_trip,
            )
        else:
            st.t_cell_c, rh_cell_phys = self.heater_cell.step_thermal(
                dt_s=dt_s,
                duty=eff_cell,
                t_cell_c=st.t_cell_c,
                t_amb_c=st.t_ambient_c,
                t_inlet_c=t_inlet_c,
                rh_inlet_pct=rh_inlet_pct,
                airflow_lpm=airflow_lpm,
                trip_active=eff_trip,
            )
            if psu_st["limited_12v"]:
                self.heater_cell.last_telemetry["current_limited"] = True
            st.t_headspace_c = 0.65 * st.t_milk_c + 0.35 * st.t_ambient_c + 1.2

            if st.gas_mode == "direct":
                tau_direct = 1.6
                alpha = 1.0 - math.exp(-dt_s / tau_direct)
                for gas in GAS_KEYS:
                    tgt = float(st.custom_gas_ppm.get(gas, 0.0))
                    st.gas_chamber_ppm[gas] += (tgt - st.gas_chamber_ppm[gas]) * alpha
                st.rh_cell_pct = rh_cell_phys
                st.rh_headspace_pct = st.env_rh_pct
            else:
                # 3. Aliran gas ke ruang sel sensor tergantung debit nyata pompa & posisi katup V1/V2
                evap_factor = math.exp(0.055 * (st.t_milk_c - 30.0))
                if q_total > 0.02:
                    q_ml_s = (q_total * 1000.0) / 60.0
                    tau_phys = max(2.0, min(30.0, self.heater_cell.spec.chamber_volume_ml / max(q_ml_s, 1e-3)))
                    frac_sample = (q_sample / q_total) if st.lid_closed else 0.0
                    alpha_gas = 1.0 - math.exp(-dt_s / tau_phys)
                    for gas, base_ppm in profile.items():
                        tgt = (base_ppm * evap_factor) * frac_sample
                        st.gas_chamber_ppm[gas] += (tgt - st.gas_chamber_ppm[gas]) * alpha_gas
                else:
                    for gas in st.gas_chamber_ppm:
                        st.gas_chamber_ppm[gas] *= math.exp(-dt_s / 60.0)

                st.rh_cell_pct += (rh_cell_phys - st.rh_cell_pct) * (1.0 - math.exp(-dt_s / 4.0))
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
