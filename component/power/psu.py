#!/usr/bin/env python3
"""
psu.py - Model Sumber Daya Multi-Rel (12V / 5V / 3,3V + Vref) Berbasis Fisika Kelistrikan

Memodelkan perilaku nyata catu daya sistem E-Nose 4 Kanal:
  1. Rel 12V utama (adaptor/SMPS): memasok heater_plate, heater_cell, pompa 12V, katup V1/V2,
     serta mensuplai konverter buck 5V.
  2. Rel 5V (buck converter dari 12V): memasok 4 heater sensor gas MOS (MQ135, MQ-3B,
     TGS2602, TGS2620), LCD 20x4, dan pembagi Vref 15k/22k (2,973 V @ 5,00 V).
  3. Rel 3,3V (LDO/buck dari 5V): memasok ESP32-WROOM-32E-N8, TFT ST7796S, 2x ADS1115,
     2x SHT31, 3x DS18B20, dan DS3231.
  4. Efek fisik nyata:
       - Voltage droop akibat resistansi internal & kabel: V_out = V_set - I * R_int
       - Pembatasan arus konstan (CC) atau pemutusan proteksi arus lebih (OCP cutoff)
       - Deteksi brownout (rel 5V < 4,5 V atau rel 3,3V < 3,0 V)
       - Audit total arus & daya input adaptor (termasuk rugi efisiensi konverter)
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


@dataclass
class PowerSupplySpec:
    """Spesifikasi elektrik catu daya multi-rel 12V / 5V / 3,3V."""
    # Rel 12V (adaptor utama)
    v12_set_v: float = 12.0
    i12_max_a: float = 5.0
    r12_internal_ohm: float = 0.08
    ocp_mode_12v: str = "cc"         # "cc" = constant-current limit, "cutoff" = proteksi OCP putus 0V

    # Rel 5V (buck converter dari 12V)
    v5_set_v: float = 5.0
    i5_max_a: float = 3.0
    r5_internal_ohm: float = 0.06
    buck5_efficiency: float = 0.88

    # Rel 3,3V (regulator dari 5V)
    v33_set_v: float = 3.3
    i33_max_a: float = 1.5
    r33_internal_ohm: float = 0.05
    reg33_efficiency: float = 0.80

    # Pembagi tegangan acuan Vref untuk ADC (15 kOhm / 22 kOhm dari rel 5V)
    vref_r_top_kohm: float = 15.0
    vref_r_bot_kohm: float = 22.0

    # Sakelar daya utama PSU
    enabled: bool = True


PSU_DEFAULT_SPEC = PowerSupplySpec()


class PowerSupply:
    """Emulator catu daya multi-rel dengan voltage droop, current-limit/OCP, dan audit beban."""

    def __init__(self, spec: PowerSupplySpec = PSU_DEFAULT_SPEC):
        self.spec = PowerSupplySpec(**spec.__dict__)
        self.ocp_latched_12v: bool = False
        self.last_telemetry: Dict[str, Any] = {}
        self.evaluate_loads({}, {}, {})

    def apply_config(self, cfg: Dict[str, Any]):
        """Memperbarui konfigurasi tegangan/batas arus PSU dari UI atau diagram.json."""
        if not isinstance(cfg, dict):
            return
        if "v12" in cfg:
            self.spec.v12_set_v = _clamp(cfg["v12"], 1.0, 24.0)
        if "v12_set_v" in cfg:
            self.spec.v12_set_v = _clamp(cfg["v12_set_v"], 1.0, 24.0)
        if "v_set_v" in cfg:
            self.spec.v12_set_v = _clamp(cfg["v_set_v"], 1.0, 24.0)
        if "i12_max_a" in cfg:
            self.spec.i12_max_a = _clamp(cfg["i12_max_a"], 0.2, 20.0)
        if "i_max_a" in cfg:
            self.spec.i12_max_a = _clamp(cfg["i_max_a"], 0.2, 20.0)
        if "r12_internal_ohm" in cfg:
            self.spec.r12_internal_ohm = _clamp(cfg["r12_internal_ohm"], 0.01, 5.0)
        if "r_internal_ohm" in cfg:
            self.spec.r12_internal_ohm = _clamp(cfg["r_internal_ohm"], 0.01, 5.0)
        if "ocp_mode_12v" in cfg and str(cfg["ocp_mode_12v"]).lower() in ("cc", "cutoff"):
            self.spec.ocp_mode_12v = str(cfg["ocp_mode_12v"]).lower()
        if "ocp_mode" in cfg and str(cfg["ocp_mode"]).lower() in ("cc", "cutoff"):
            self.spec.ocp_mode_12v = str(cfg["ocp_mode"]).lower()

        if "v5" in cfg:
            self.spec.v5_set_v = _clamp(cfg["v5"], 4.0, 5.5)
        if "v5_set_v" in cfg:
            self.spec.v5_set_v = _clamp(cfg["v5_set_v"], 4.0, 5.5)
        if "i5_max_a" in cfg:
            self.spec.i5_max_a = _clamp(cfg["i5_max_a"], 0.5, 10.0)
        if "r5_internal_ohm" in cfg:
            self.spec.r5_internal_ohm = _clamp(cfg["r5_internal_ohm"], 0.01, 2.0)

        if "v33" in cfg:
            self.spec.v33_set_v = _clamp(cfg["v33"], 2.5, 3.6)
        if "v33_set_v" in cfg:
            self.spec.v33_set_v = _clamp(cfg["v33_set_v"], 2.5, 3.6)
        if "i33_max_a" in cfg:
            self.spec.i33_max_a = _clamp(cfg["i33_max_a"], 0.3, 5.0)
        if "r33_internal_ohm" in cfg:
            self.spec.r33_internal_ohm = _clamp(cfg["r33_internal_ohm"], 0.01, 2.0)

        if "enabled" in cfg:
            self.spec.enabled = bool(cfg["enabled"])
            if self.spec.enabled:
                self.ocp_latched_12v = False

    def reset_ocp(self):
        """Mereset latch OCP 12V setelah beban berlebih dihilangkan."""
        self.ocp_latched_12v = False

    def get_config(self) -> Dict[str, Any]:
        s = self.spec
        return {
            "enabled": s.enabled,
            "v12_set_v": round(s.v12_set_v, 2),
            "i12_max_a": round(s.i12_max_a, 2),
            "r12_internal_ohm": round(s.r12_internal_ohm, 3),
            "ocp_mode_12v": s.ocp_mode_12v,
            "v5_set_v": round(s.v5_set_v, 2),
            "i5_max_a": round(s.i5_max_a, 2),
            "r5_internal_ohm": round(s.r5_internal_ohm, 3),
            "v33_set_v": round(s.v33_set_v, 2),
            "i33_max_a": round(s.i33_max_a, 2),
            "r33_internal_ohm": round(s.r33_internal_ohm, 3),
        }

    def solve_resistive_12v(
        self,
        resistive_loads_ohm: Dict[str, float],
        fixed_current_loads_a: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Menyelesaikan rel 12V untuk beban resistif paralel (mis. heater_plate, heater_cell)
        dan beban arus konstan/induktif (mis. pompa, katup, buck 5V).

        Mengembalikan tegangan aktual V_12_out, arus masing-masing beban, dan status limit/OCP.
        """
        s = self.spec
        fixed = fixed_current_loads_a or {}
        if not s.enabled or self.ocp_latched_12v:
            return {
                "v12_out_v": 0.0,
                "i12_total_a": 0.0,
                "current_limited": False,
                "ocp_tripped": self.ocp_latched_12v,
                "branch_currents_a": {k: 0.0 for k in list(resistive_loads_ohm.keys()) + list(fixed.keys())},
            }

        # Konduktansi paralel total dari seluruh beban resistif aktif (R > 0)
        g_total = sum((1.0 / r) for r in resistive_loads_ohm.values() if r > 1e-6)
        i_fixed = sum(max(0.0, float(i)) for i in fixed.values())

        # Persamaan node V_out: (V_set - V_out) / R_int = V_out * G_total + I_fixed
        # => V_out = (V_set - I_fixed * R_int) / (1 + G_total * R_int)
        denom = 1.0 + g_total * s.r12_internal_ohm
        v_raw = max(0.0, (s.v12_set_v - i_fixed * s.r12_internal_ohm) / denom)
        i_res_raw = v_raw * g_total
        i_total_raw = i_res_raw + i_fixed

        current_limited = False
        ocp_tripped = False

        if i_total_raw > s.i12_max_a:
            if s.ocp_mode_12v == "cutoff":
                self.ocp_latched_12v = True
                ocp_tripped = True
                return {
                    "v12_out_v": 0.0,
                    "i12_total_a": 0.0,
                    "current_limited": True,
                    "ocp_tripped": True,
                    "branch_currents_a": {k: 0.0 for k in list(resistive_loads_ohm.keys()) + list(fixed.keys())},
                }
            # Mode Constant-Current (CC): turunkan V_out agar arus total tepat = I_max
            current_limited = True
            if g_total > 1e-9:
                i_for_res = max(0.0, s.i12_max_a - i_fixed)
                v_out = i_for_res / g_total
                if i_fixed > s.i12_max_a:
                    scale_fixed = s.i12_max_a / max(i_fixed, 1e-9)
                    v_out = 0.0
                else:
                    scale_fixed = 1.0
            else:
                scale_fixed = s.i12_max_a / max(i_fixed, 1e-9)
                v_out = v_raw * scale_fixed
            i_total = s.i12_max_a
        else:
            v_out = v_raw
            i_total = i_total_raw
            scale_fixed = 1.0

        branches: Dict[str, float] = {}
        for name, r in resistive_loads_ohm.items():
            branches[name] = (v_out / r) if r > 1e-6 else 0.0
        for name, i_val in fixed.items():
            branches[name] = max(0.0, float(i_val)) * scale_fixed

        return {
            "v12_out_v": v_out,
            "i12_total_a": i_total,
            "current_limited": current_limited,
            "ocp_tripped": ocp_tripped,
            "branch_currents_a": branches,
        }

    def evaluate_loads(
        self,
        loads_12v_a: Dict[str, float],
        loads_5v_a: Dict[str, float],
        loads_33v_a: Dict[str, float],
        resistive_12v_ohm: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Menghitung status tegangan, arus, daya, dan brownout seluruh 3 rel (3,3V -> 5V -> 12V).
        """
        s = self.spec
        if not s.enabled:
            self.last_telemetry = {
                "enabled": False,
                "config": self.get_config(),
                "v12_v": 0.0, "i12_a": 0.0, "p12_w": 0.0, "limited_12v": False, "ocp_12v": False,
                "v5_v": 0.0,  "i5_a": 0.0,  "p5_w": 0.0,  "limited_5v": False,  "brownout_5v": True,
                "v33_v": 0.0, "i33_a": 0.0, "p33_w": 0.0, "limited_33v": False, "brownout_33v": True,
                "vref_v": 0.0,
                "p_total_in_w": 0.0,
                "loads_12v_a": {},
                "loads_5v_a": {},
                "loads_33v_a": {},
            }
            return dict(self.last_telemetry)

        # 1. Rel 3,3V
        i33_req = sum(max(0.0, float(v)) for v in loads_33v_a.values())
        lim_33 = i33_req > s.i33_max_a
        i33 = min(i33_req, s.i33_max_a)
        v33 = max(0.0, s.v33_set_v - i33 * s.r33_internal_ohm)
        if lim_33 and i33_req > 1e-6:
            v33 *= (s.i33_max_a / i33_req)
        p33 = v33 * i33
        i5_from_33 = (p33 / max(s.v5_set_v * s.reg33_efficiency, 1e-6)) if p33 > 0 else 0.0

        # 2. Rel 5V (beban 5V + masukan regulator 3,3V)
        i5_direct = sum(max(0.0, float(v)) for v in loads_5v_a.values())
        i5_req = i5_direct + i5_from_33
        lim_5 = i5_req > s.i5_max_a
        i5 = min(i5_req, s.i5_max_a)
        v5 = max(0.0, s.v5_set_v - i5 * s.r5_internal_ohm)
        if lim_5 and i5_req > 1e-6:
            v5 *= (s.i5_max_a / i5_req)
        p5 = v5 * i5
        i12_from_5 = (p5 / max(s.v12_set_v * s.buck5_efficiency, 1e-6)) if p5 > 0 else 0.0

        # 3. Rel 12V (beban resistif + beban arus tetap + masukan buck 5V)
        fixed_12 = dict(loads_12v_a)
        if i12_from_5 > 0.0:
            fixed_12["buck_5v"] = i12_from_5

        sol12 = self.solve_resistive_12v(resistive_12v_ohm or {}, fixed_12)
        v12 = sol12["v12_out_v"]
        i12 = sol12["i12_total_a"]
        p12 = v12 * i12

        # Jika rel 12V jatuh di bawah 6,5V (atau OCP putus), buck 5V & LDO 3,3V ikut turun
        if v12 < 6.5:
            scale_down = max(0.0, v12 / 6.5)
            v5 *= scale_down
            v33 = min(v33, v5 * 0.9)

        # Pembagi Vref 15k/22k dari rel 5V aktual
        div_gain = s.vref_r_bot_kohm / (s.vref_r_top_kohm + s.vref_r_bot_kohm)
        vref = v5 * div_gain

        p_total_in = s.v12_set_v * i12  # Daya dari adaptor sumber sebelum droop internal

        self.last_telemetry = {
            "enabled": True,
            "config": self.get_config(),
            "v12_v": round(v12, 2),
            "i12_a": round(i12, 2),
            "p12_w": round(p12, 2),
            "limited_12v": bool(sol12["current_limited"]),
            "ocp_12v": bool(sol12["ocp_tripped"]),
            "v5_v": round(v5, 2),
            "i5_a": round(i5, 2),
            "p5_w": round(p5, 2),
            "limited_5v": bool(lim_5),
            "brownout_5v": bool(v5 < 4.5),
            "v33_v": round(v33, 2),
            "i33_a": round(i33, 2),
            "p33_w": round(p33, 2),
            "limited_33v": bool(lim_33),
            "brownout_33v": bool(v33 < 3.0),
            "vref_v": round(vref, 4),
            "p_total_in_w": round(p_total_in, 2),
            "loads_12v_a": {k: round(v, 3) for k, v in sol12["branch_currents_a"].items()},
            "loads_5v_a": {k: round(float(v), 3) for k, v in loads_5v_a.items()},
            "loads_33v_a": {k: round(float(v), 3) for k, v in loads_33v_a.items()},
        }
        return dict(self.last_telemetry)

    def get_status(self) -> Dict[str, Any]:
        return dict(self.last_telemetry)


def _self_test():
    psu = PowerSupply()
    print("=== UJI SATUAN SUMBER DAYA MULTI-REL (PSU 12V / 5V / 3,3V) ===")

    # 1. Beban normal E-Nose 4 Kanal (heater_plate 3,65 Ohm + pompa 0,4A + katup 0,58A + 4 sensor MOS + ESP32)
    st = psu.evaluate_loads(
        loads_12v_a={"pump": 0.40, "valve_v2": 0.58},
        loads_5v_a={"mq135": 0.16, "mq3b": 0.16, "tgs2602": 0.056, "tgs2620": 0.042, "lcd": 0.04},
        loads_33v_a={"esp32": 0.18, "st7796s": 0.132, "i2c_sensors": 0.01},
        resistive_12v_ohm={"heater_plate": 3.65},
    )
    print(
        f"[OK] Beban normal: 12V={st['v12_v']}V ({st['i12_a']}A) | "
        f"5V={st['v5_v']}V ({st['i5_a']}A, Vref={st['vref_v']}V) | "
        f"3,3V={st['v33_v']}V ({st['i33_a']}A) | Total={st['p_total_in_w']}W"
    )
    assert 11.4 <= st["v12_v"] <= 12.0
    assert not st["limited_12v"] and not st["brownout_5v"] and not st["brownout_33v"]
    assert abs(st["vref_v"] - st["v5_v"] * (22.0 / 37.0)) < 0.01

    # 2. Uji mode Constant-Current (CC): beban heater 1,5 Ohm -> arus > 5 A -> tegangan 12V turun
    st_cc = psu.evaluate_loads(
        loads_12v_a={"pump": 0.40},
        loads_5v_a={"mq135": 0.16},
        loads_33v_a={"esp32": 0.18},
        resistive_12v_ohm={"heater_plate": 1.5},
    )
    print(
        f"[OK] Mode CC limit (R=1,5 Ohm, Imax=5A): V12={st_cc['v12_v']}V, "
        f"I12={st_cc['i12_a']}A, limited={st_cc['limited_12v']}"
    )
    assert st_cc["limited_12v"] and abs(st_cc["i12_a"] - 5.0) < 0.02 and st_cc["v12_v"] < 8.0

    # 3. Uji mode OCP Cutoff: arus berlebih memutus output ke 0 V sampai reset_ocp()
    psu.apply_config({"ocp_mode_12v": "cutoff"})
    st_ocp = psu.evaluate_loads(
        loads_12v_a={}, loads_5v_a={}, loads_33v_a={"esp32": 0.18},
        resistive_12v_ohm={"heater_plate": 1.5},
    )
    assert st_ocp["ocp_12v"] and st_ocp["v12_v"] == 0.0 and st_ocp["brownout_33v"]
    psu.reset_ocp()
    st_rec = psu.evaluate_loads(
        loads_12v_a={}, loads_5v_a={}, loads_33v_a={"esp32": 0.18},
        resistive_12v_ohm={"heater_plate": 3.65},
    )
    assert not st_rec["ocp_12v"] and st_rec["v12_v"] > 11.5
    print(f"[OK] Mode OCP Cutoff trip -> 0V lalu pulih setelah reset_ocp() -> V12={st_rec['v12_v']}V")

    print("\nSEMUA PENGUJIAN SATUAN PSU LULUS 100%!")


if __name__ == "__main__":
    _self_test()
