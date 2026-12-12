#!/usr/bin/env python3
"""
relay.py - Model Relai Daya Elektromekanis & Relai Pengaman Panas F5 Independen

Menyediakan dua model relai berbasis karakteristik perangkat keras nyata:
  1. PowerRelay         : Relai elektromekanis 1-kanal SPDT (COM, NO, NC, COIL)
                          untuk kendali beban 12V/AC (mis. Songle SRD-05VDC / 12VDC 10A).
  2. ThermalSafetyRelay : Relai pengaman panas perangkat keras F5 (independen dari ESP32)
                          yang terpasang seri di jalur daya 12V pemanas (12V_IN -> 12V_OUT)
                          sekaligus mengirim sinyal aktif-rendah ke pin TRIP (GPIO19):
                            - Suhu normal (< trip_temp_c) : kontak tertutup (daya lewat), TRIP=0 (AMAN)
                            - Suhu >= trip_temp_c atau arus > maks atau manual trip :
                              kontak terbuka (daya 12V terputus keras!), TRIP=1 (TRIP)
                            - Histeresis reset (mis. 3 C) atau mode latching manual.
"""

from dataclasses import dataclass
from typing import Any, Dict


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


@dataclass
class RelaySpec:
    """Spesifikasi relai elektromekanis SPDT 1-kanal (mis. SRD-05VDC-SL-C / 12VDC)."""
    model: str = "SRD-05VDC-SL-C"
    coil_voltage_v: float = 5.0          # Tegangan nominal koil (5 V atau 12 V)
    coil_resistance_ohm: float = 70.0    # Resistansi koil (~71 mA @ 5 V)
    pickup_ratio: float = 0.75           # Tegangan tarik minimum (75% V_nom)
    dropout_ratio: float = 0.15          # Tegangan lepas (15% V_nom)
    contact_r_ohm: float = 0.05          # Resistansi kontak tertutup (50 mOhm)
    max_contact_current_a: float = 10.0  # Rating arus kontak DC/AC maks (10 A)
    active_low: bool = False             # True untuk modul relai optocoupler aktif-rendah


@dataclass
class ThermalRelaySpec:
    """Spesifikasi relai pengaman panas F5 independen pada jalur daya 12V pemanas."""
    model: str = "F5-THERMAL-CUTOFF-12V"
    trip_temp_c: float = 46.0            # Ambang suhu trip keras (default 46,0 C)
    hysteresis_c: float = 3.0            # Baru menutup lagi saat suhu <= trip_temp_c - hysteresis_c
    latching: bool = False               # Jika True, tetap terkunci TRIP sampai manual_reset()
    contact_r_ohm: float = 0.06          # Resistansi kontak seri jalur 12V (60 mOhm)
    max_contact_current_a: float = 10.0  # Batas arus pengaman kontak relai (A)
    coil_hold_current_a: float = 0.035   # Arus koil penahan saat kondisi aman (35 mA @ 12 V)


RELAY_DEFAULT_SPEC = RelaySpec()
THERMAL_RELAY_DEFAULT_SPEC = ThermalRelaySpec()


class PowerRelay:
    """Emulator relai elektromekanis SPDT 1-kanal (COM / NO / NC)."""

    def __init__(self, spec: RelaySpec = RELAY_DEFAULT_SPEC):
        self.spec = RelaySpec(**spec.__dict__)
        self.energized: bool = False
        self.switch_count: int = 0
        self.last_telemetry: Dict[str, Any] = {}
        self.update(ctrl_level=0, coil_supply_v=self.spec.coil_voltage_v, load_current_a=0.0)

    def apply_config(self, cfg: Dict[str, Any]):
        if not isinstance(cfg, dict):
            return
        if "coil_voltage_v" in cfg:
            self.spec.coil_voltage_v = _clamp(cfg["coil_voltage_v"], 3.3, 24.0)
        if "coil_resistance_ohm" in cfg:
            self.spec.coil_resistance_ohm = _clamp(cfg["coil_resistance_ohm"], 20.0, 2000.0)
        if "contact_r_ohm" in cfg:
            self.spec.contact_r_ohm = _clamp(cfg["contact_r_ohm"], 0.005, 1.0)
        if "max_contact_current_a" in cfg:
            self.spec.max_contact_current_a = _clamp(cfg["max_contact_current_a"], 0.5, 30.0)
        if "active_low" in cfg:
            self.spec.active_low = bool(cfg["active_low"])

    def update(
        self,
        ctrl_level: int,
        coil_supply_v: float = 5.0,
        load_current_a: float = 0.0,
    ) -> Dict[str, Any]:
        s = self.spec
        cmd_on = (ctrl_level == 0) if s.active_low else (ctrl_level != 0)
        v_coil = max(0.0, float(coil_supply_v)) if cmd_on else 0.0
        prev = self.energized

        if not self.energized and v_coil >= s.coil_voltage_v * s.pickup_ratio:
            self.energized = True
        elif self.energized and v_coil <= s.coil_voltage_v * s.dropout_ratio:
            self.energized = False

        if self.energized != prev:
            self.switch_count += 1

        i_coil_a = (v_coil / s.coil_resistance_ohm) if v_coil > 0.0 else 0.0
        i_load = max(0.0, float(load_current_a))
        overcurrent = i_load > s.max_contact_current_a
        v_drop = i_load * s.contact_r_ohm
        p_loss = (i_load ** 2) * s.contact_r_ohm

        self.last_telemetry = {
            "model": s.model,
            "energized": self.energized,
            "com_to_no_closed": self.energized,
            "com_to_nc_closed": not self.energized,
            "coil_v": round(v_coil, 2),
            "coil_current_ma": round(i_coil_a * 1000.0, 1),
            "contact_r_ohm": round(s.contact_r_ohm, 3),
            "load_current_a": round(i_load, 2),
            "contact_v_drop_v": round(v_drop, 3),
            "contact_p_loss_w": round(p_loss, 3),
            "overcurrent": overcurrent,
            "switch_count": self.switch_count,
        }
        return dict(self.last_telemetry)

    def get_status(self) -> Dict[str, Any]:
        return dict(self.last_telemetry)


class ThermalSafetyRelay:
    """
    Emulator Relai Pengaman Panas F5 (independen dari ESP32) pada jalur daya 12V pemanas.
    Jika trip, kontak daya 12V terbuka keras (power_pass_through=False) dan pin TRIP=1.
    """

    def __init__(self, spec: ThermalRelaySpec = THERMAL_RELAY_DEFAULT_SPEC):
        self.spec = ThermalRelaySpec(**spec.__dict__)
        self.tripped: bool = False
        self.manual_trip: bool = False
        self.trip_reason: str = "NORMAL"
        self.trip_count: int = 0
        self.last_telemetry: Dict[str, Any] = {}
        self.update(t_plate_c=24.0, t_cell_c=35.0, load_current_a=0.0, supply_12v_v=12.0)

    def apply_config(self, cfg: Dict[str, Any]):
        if not isinstance(cfg, dict):
            return
        if "trip_temp_c" in cfg:
            self.spec.trip_temp_c = _clamp(cfg["trip_temp_c"], 30.0, 90.0)
        if "hysteresis_c" in cfg:
            self.spec.hysteresis_c = _clamp(cfg["hysteresis_c"], 0.5, 15.0)
        if "latching" in cfg:
            self.spec.latching = bool(cfg["latching"])
        if "contact_r_ohm" in cfg:
            self.spec.contact_r_ohm = _clamp(cfg["contact_r_ohm"], 0.005, 1.0)
        if "max_contact_current_a" in cfg:
            self.spec.max_contact_current_a = _clamp(cfg["max_contact_current_a"], 0.5, 25.0)
        if "manual_trip" in cfg:
            self.manual_trip = bool(cfg["manual_trip"])

    def get_config(self) -> Dict[str, Any]:
        s = self.spec
        return {
            "trip_temp_c": round(s.trip_temp_c, 1),
            "hysteresis_c": round(s.hysteresis_c, 1),
            "latching": s.latching,
            "contact_r_ohm": round(s.contact_r_ohm, 3),
            "max_contact_current_a": round(s.max_contact_current_a, 1),
            "manual_trip": self.manual_trip,
        }

    def manual_reset(self, t_plate_c: float, t_cell_c: float) -> bool:
        """Mencoba mereset relai F5 (berhasil jika manual_trip=False dan suhu sudah turun di bawah histeresis)."""
        reset_thr = self.spec.trip_temp_c - self.spec.hysteresis_c
        if not self.manual_trip and t_plate_c <= reset_thr and t_cell_c <= reset_thr:
            self.tripped = False
            self.trip_reason = "NORMAL"
            return True
        return False

    def update(
        self,
        t_plate_c: float,
        t_cell_c: float,
        load_current_a: float = 0.0,
        supply_12v_v: float = 12.0,
    ) -> Dict[str, Any]:
        s = self.spec
        prev_trip = self.tripped
        reset_thr = s.trip_temp_c - s.hysteresis_c

        if self.manual_trip:
            self.tripped = True
            self.trip_reason = "MANUAL"
        elif t_plate_c >= s.trip_temp_c:
            self.tripped = True
            self.trip_reason = "OVER_TEMP_PLATE"
        elif t_cell_c >= s.trip_temp_c:
            self.tripped = True
            self.trip_reason = "OVER_TEMP_CELL"
        elif load_current_a > s.max_contact_current_a:
            self.tripped = True
            self.trip_reason = "OVER_CURRENT"
        elif self.tripped and not s.latching:
            # Auto-reset hanya setelah kedua suhu turun di bawah (trip_temp_c - hysteresis_c)
            if t_plate_c <= reset_thr and t_cell_c <= reset_thr:
                self.tripped = False
                self.trip_reason = "NORMAL"

        if self.tripped and not prev_trip:
            self.trip_count += 1

        power_pass = (not self.tripped) and (supply_12v_v >= 6.0)
        eff_i = max(0.0, float(load_current_a)) if power_pass else 0.0
        v_drop = eff_i * s.contact_r_ohm
        v_out = max(0.0, supply_12v_v - v_drop) if power_pass else 0.0
        p_loss = (eff_i ** 2) * s.contact_r_ohm
        coil_i = s.coil_hold_current_a if power_pass else 0.0

        self.last_telemetry = {
            "model": s.model,
            "config": self.get_config(),
            "tripped": self.tripped,
            "power_pass_through": power_pass,
            "trip_gpio_level": 1 if self.tripped else 0,  # Aktif-rendah di GPIO19: 0=AMAN, 1=TRIP
            "trip_reason": self.trip_reason,
            "trip_count": self.trip_count,
            "reset_threshold_c": round(reset_thr, 1),
            "v_in_v": round(supply_12v_v, 2),
            "v_out_v": round(v_out, 2),
            "contact_v_drop_v": round(v_drop, 3),
            "contact_p_loss_w": round(p_loss, 3),
            "coil_current_a": round(coil_i, 4),
            "t_plate_c": round(t_plate_c, 2),
            "t_cell_c": round(t_cell_c, 2),
        }
        return dict(self.last_telemetry)

    def get_status(self) -> Dict[str, Any]:
        return dict(self.last_telemetry)


def _self_test():
    print("=== UJI SATUAN RELAI DAYA & RELAI PENGAMAN PANAS F5 ===")

    # 1. Uji PowerRelay SPDT (aktif tinggi 5V)
    rel = PowerRelay()
    s0 = rel.update(ctrl_level=0, coil_supply_v=5.0, load_current_a=0.0)
    assert not s0["energized"] and s0["com_to_nc_closed"] and not s0["com_to_no_closed"]
    s1 = rel.update(ctrl_level=1, coil_supply_v=5.0, load_current_a=3.3)
    assert s1["energized"] and s1["com_to_no_closed"] and s1["switch_count"] == 1
    assert abs(s1["contact_v_drop_v"] - 0.165) < 0.005
    print(f"[OK] PowerRelay SRD-05V: ON coil={s1['coil_current_ma']} mA, V_drop={s1['contact_v_drop_v']}V, P_loss={s1['contact_p_loss_w']}W")

    # 2. Uji ThermalSafetyRelay F5 (ambang 46 C, histeresis 3 C -> reset <= 43 C)
    f5 = ThermalSafetyRelay()
    r_ok = f5.update(t_plate_c=41.5, t_cell_c=36.0, load_current_a=3.3, supply_12v_v=12.0)
    assert not r_ok["tripped"] and r_ok["power_pass_through"] and r_ok["trip_gpio_level"] == 0

    r_trip = f5.update(t_plate_c=46.2, t_cell_c=36.0, load_current_a=3.3, supply_12v_v=12.0)
    assert r_trip["tripped"] and not r_trip["power_pass_through"] and r_trip["v_out_v"] == 0.0
    assert r_trip["trip_gpio_level"] == 1 and r_trip["trip_reason"] == "OVER_TEMP_PLATE"

    # Suhu turun ke 44,5 C -> masih di atas 43,0 C (histeresis) -> tetap TRIP!
    r_hyst = f5.update(t_plate_c=44.5, t_cell_c=36.0, load_current_a=0.0, supply_12v_v=12.0)
    assert r_hyst["tripped"] and not r_hyst["power_pass_through"]

    # Suhu turun ke 42,8 C (<= 43,0 C) -> otomatis menutup kembali!
    r_rec = f5.update(t_plate_c=42.8, t_cell_c=36.0, load_current_a=3.0, supply_12v_v=12.0)
    assert not r_rec["tripped"] and r_rec["power_pass_through"] and r_rec["v_out_v"] > 11.7
    print(
        f"[OK] ThermalSafetyRelay F5: trip @ 46,2C -> 0V, bertahan di 44,5C (histeresis), "
        f"pulih @ 42,8C -> V_out={r_rec['v_out_v']}V"
    )

    # 3. Uji mode latching
    f5.apply_config({"latching": True})
    f5.update(t_plate_c=47.0, t_cell_c=36.0)
    r_latch = f5.update(t_plate_c=30.0, t_cell_c=30.0)
    assert r_latch["tripped"]  # Tetap terkunci meski suhu sudah 30 C
    assert f5.manual_reset(30.0, 30.0) is True
    r_after = f5.update(t_plate_c=30.0, t_cell_c=30.0)
    assert not r_after["tripped"] and r_after["power_pass_through"]
    print("[OK] Mode latching F5 terkunci sampai manual_reset() dipanggil")

    print("\nSEMUA PENGUJIAN SATUAN RELAI LULUS 100%!")


if __name__ == "__main__":
    _self_test()
