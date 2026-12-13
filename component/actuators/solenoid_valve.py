#!/usr/bin/env python3
"""
solenoid_valve.py - Model Fisika Katup Solenoid 2/2-Way 12V DC (AirTAC / Mini Solenoid 7W)

Memodelkan secara nyata rantai fisik katup solenoid pneumatik untuk jalur udara bersih (V1)
dan jalur gas headspace sampel susu (V2):
  1. Kelistrikan koil solenoid:
       - Daya nominal P_nom = 7,0 W pada V_rated = 12,0 V -> R_coil = V^2 / P = 20,57 Ohm (I ~ 0,58 A)
       - Tegangan tarik (pull-in) >= 75% V_rated (~9,0 V), tegangan lepas (drop-out) <= 30% V_rated (~3,6 V)
       - Histeresis elektromagnetik (tetap menempel selama V >= V_dropout setelah tertarik)
  2. Pemanasan sendiri koil (Self-Heating):
       - dT_coil/dt = (P_coil - G_th * (T_coil - T_amb)) / C_coil
       - Koil 7 W yang terus menyala menghangat secara realistis hingga ~45-55 C
  3. Hidraulik / Orifis Katup:
       - Tipe Normally Closed (NC, bawaan) atau Normally Open (NO)
       - Resistansi aliran katup R_valve (kPa/(L/min)) bergantung pada diameter orifis (mm):
           R_valve_eff = R_base * (2,0 / orifice_mm)^2
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


@dataclass
class SolenoidValveSpec:
    """Spesifikasi fisik & kelistrikan katup solenoid 2/2-way 12V DC."""
    model: str = "AirTAC-2V025-12V"
    role: str = "v1"                         # "v1" (udara bersih) atau "v2" (gas sampel susu)
    label: str = "V1_BERSIH"
    rated_voltage_v: float = 12.0            # Tegangan nominal koil (V)
    coil_power_w: float = 7.0                # Daya nominal koil pada V_rated (W)
    pull_in_ratio: float = 0.72              # Rasio tegangan minimum untuk menarik plunger (72% = 8,6 V)
    drop_out_ratio: float = 0.30             # Rasio tegangan lepas plunger (30% = 3,6 V)
    orifice_mm: float = 2.5                  # Diameter orifis internal katup (mm)
    flow_resistance_kpa_lpm: float = 8.0     # Resistansi aliran nominal pada orifis 2,5 mm (kPa/(L/min))
    normally_open: bool = False              # False = NC (bawaan, tutup saat mati), True = NO
    coil_thermal_cap_j_k: float = 65.0       # Kapasitas panas bodi koil solenoid (J/K)
    coil_loss_w_k: float = 0.24              # Disipasi panas koil ke udara sekitar (W/K)


SOLENOID_VALVE_DEFAULT_SPEC = SolenoidValveSpec()


class SolenoidValve:
    """Model katup solenoid 2/2-way 12V DC dengan histeresis koil, self-heating, & orifis."""

    def __init__(self, spec: SolenoidValveSpec = SOLENOID_VALVE_DEFAULT_SPEC):
        self.spec = SolenoidValveSpec(**spec.__dict__)
        self.energized: bool = False
        self.t_coil_c: float = 22.0
        self.last_cmd: bool = False
        self.last_telemetry: Dict[str, Any] = {}
        self.step(cmd_on=False, supply_voltage_v=12.0, dt_s=0.0, t_amb_c=22.0)

    def apply_config(self, cfg: Dict[str, Any]):
        """Memperbarui parameter fisik katup dari atribut komponen / inspektor web."""
        if not isinstance(cfg, dict):
            return
        if "label" in cfg and cfg["label"]:
            self.spec.label = str(cfg["label"])
        if "role" in cfg and cfg["role"]:
            self.spec.role = str(cfg["role"]).lower()
        if "rated_voltage_v" in cfg:
            self.spec.rated_voltage_v = _clamp(cfg["rated_voltage_v"], 5.0, 24.0)
        if "coil_power_w" in cfg:
            self.spec.coil_power_w = _clamp(cfg["coil_power_w"], 1.0, 25.0)
        if "orifice_mm" in cfg:
            self.spec.orifice_mm = _clamp(cfg["orifice_mm"], 0.8, 8.0)
        if "flow_resistance_kpa_lpm" in cfg:
            self.spec.flow_resistance_kpa_lpm = _clamp(cfg["flow_resistance_kpa_lpm"], 1.0, 60.0)
        if "normally_open" in cfg:
            self.spec.normally_open = bool(cfg["normally_open"])

    def get_config(self) -> Dict[str, Any]:
        s = self.spec
        return {
            "rated_voltage_v": round(s.rated_voltage_v, 1),
            "coil_power_w": round(s.coil_power_w, 1),
            "orifice_mm": round(s.orifice_mm, 1),
            "flow_resistance_kpa_lpm": round(s.flow_resistance_kpa_lpm, 1),
            "normally_open": bool(s.normally_open),
        }

    def coil_resistance_ohm(self) -> float:
        s = self.spec
        return (s.rated_voltage_v ** 2) / max(s.coil_power_w, 0.2)

    def effective_flow_resistance_kpa_lpm(self) -> float:
        """Resistansi aliran efektif (kPa/(L/min)) yang dipengaruhi diameter orifis."""
        s = self.spec
        ratio = 2.5 / max(s.orifice_mm, 0.5)
        return s.flow_resistance_kpa_lpm * (ratio ** 2)

    def effective_electrical_resistance_ohm(
        self,
        cmd_on: bool,
        extra_series_r_ohm: float = 0.0,
    ) -> Optional[float]:
        """Resistansi listrik koil saat diperintahkan aktif untuk solver bus 12V PSU."""
        if not cmd_on:
            return None
        return self.coil_resistance_ohm() + 0.08 + max(0.0, float(extra_series_r_ohm))

    @property
    def is_open(self) -> bool:
        return (not self.energized) if self.spec.normally_open else self.energized

    def step(
        self,
        cmd_on: bool,
        supply_voltage_v: float,
        dt_s: float = 1.0,
        t_amb_c: float = 22.0,
        extra_series_r_ohm: float = 0.0,
        flow_lpm: float = 0.0,
    ) -> Dict[str, Any]:
        """Menghitung kondisi koil, pemanasan diri, dan status buka/tutup katup."""
        s = self.spec
        self.last_cmd = bool(cmd_on)
        v_sup = max(0.0, float(supply_voltage_v))
        r_coil = self.coil_resistance_ohm()
        r_total = r_coil + 0.08 + max(0.0, float(extra_series_r_ohm))

        if cmd_on and v_sup > 0.1:
            i_coil = v_sup / r_total
            v_coil = i_coil * r_coil
            p_coil = v_coil * i_coil
        else:
            i_coil = 0.0
            v_coil = 0.0
            p_coil = 0.0

        v_pull = s.rated_voltage_v * s.pull_in_ratio
        v_drop = s.rated_voltage_v * s.drop_out_ratio
        undervoltage = bool(cmd_on and v_coil < v_pull)

        if not cmd_on or v_coil <= v_drop:
            self.energized = False
        elif v_coil >= v_pull:
            self.energized = True

        # Model termal pemanasan sendiri koil solenoid (orde-1)
        if dt_s > 0.0:
            sub = max(1, int(dt_s * 2))
            h = dt_s / sub
            for _ in range(sub):
                q_loss = s.coil_loss_w_k * (self.t_coil_c - t_amb_c)
                self.t_coil_c += ((p_coil - q_loss) / max(s.coil_thermal_cap_j_k, 5.0)) * h
            self.t_coil_c = _clamp(self.t_coil_c, -10.0, 120.0)
        else:
            self.t_coil_c = float(t_amb_c)

        r_flow = self.effective_flow_resistance_kpa_lpm()
        q_val = max(0.0, float(flow_lpm)) if self.is_open else 0.0
        delta_p = q_val * r_flow if self.is_open else 0.0

        self.last_telemetry = {
            "model": s.model,
            "role": s.role,
            "label": s.label,
            "cmd_on": self.last_cmd,
            "energized": self.energized,
            "is_open": self.is_open,
            "normally_open": s.normally_open,
            "undervoltage": undervoltage,
            "v_coil_v": round(v_coil, 2),
            "i_coil_a": round(i_coil, 3),
            "p_coil_w": round(p_coil, 2),
            "r_coil_ohm": round(r_coil, 1),
            "t_coil_c": round(self.t_coil_c, 1),
            "orifice_mm": round(s.orifice_mm, 1),
            "r_flow_kpa_lpm": round(r_flow, 1),
            "flow_lpm": round(q_val, 3),
            "delta_p_kpa": round(delta_p, 1),
        }
        return self.last_telemetry


if __name__ == "__main__":
    v1 = SolenoidValve(SolenoidValveSpec(role="v1", label="V1_BERSIH"))
    print("=== Uji Mandiri SolenoidValve (AirTAC 2V025 12V 7W NC) ===")
    for label, cmd, v_sup, secs in [
        ("Mati (NC -> Tertutup)", False, 12.0,  1),
        ("Aktif @ 12V (t+1s)",    True,  12.0,  1),
        ("Aktif @ 12V (t+60s)",   True,  12.0, 60),
        ("Drop 7V (tetap nahan)", True,   7.0,  5),
        ("Drop 2V (lepas/tutup)", True,   2.0,  2),
    ]:
        st = v1.step(cmd_on=cmd, supply_voltage_v=v_sup, dt_s=float(secs), flow_lpm=1.2)
        print(
            f"  {label:24s} | open={str(st['is_open']):5s} | V={st['v_coil_v']:5.2f} V | "
            f"I={st['i_coil_a']:5.3f} A | P={st['p_coil_w']:4.2f} W | "
            f"T_koil={st['t_coil_c']:4.1f} C | R_flow={st['r_flow_kpa_lpm']:4.1f}"
        )
