#!/usr/bin/env python3
"""
air_pump.py - Model Fisika Pompa Udara Diafragma 12V DC (Kelistrikan & Kurva P-Q Pneumatik)

Memodelkan secara nyata rantai fisik pompa diafragma mini 12V DC untuk sistem E-Nose:
  1. Kelistrikan motor DC + driver MOSFET/Relai:
       - Tegangan kerja nominal V_rated = 12,0 V (mulai berputar di >= V_start ~ 5,5 V)
       - Rasio kecepatan motor proporsional terhadap tegangan efektif & PWM duty:
           speed_ratio = clamp((V_eff - V_dead) / (V_rated - V_dead), 0..1,25) * duty
       - Arus motor meningkat saat menghadapi beban balik (backpressure / dead-head):
           I_motor = I_rated * (0,65 + 0,35 * load_ratio + 0,45 * backpressure_ratio)
  2. Kurva Pneumatik Tekanan vs Debit (Linear P-Q Diaphragm Pump):
       - Debit bebas (tanpa beban)  : Q_free = Q_max * speed_ratio  (L/min)
       - Tekanan statis buntu (maks): P_stall = P_max * (speed_ratio ** 1,4)  (kPa)
       - Resistansi internal pompa  : R_pump = P_stall / Q_free  (kPa / (L/min))
       - Terhadap resistansi jaringan hilir R_load (katup + selang + ruang sensor):
           Q_actual   = P_stall / (R_pump + R_load)    (jika jalur terbuka)
           P_manifold = Q_actual * R_load              (jika jalur buntu -> P_stall, Q = 0)
  3. Pertukaran udara ruang sensor:
       - Konstanta waktu bilas/paparan: tau_s = V_cell_L / (Q_actual_L_min / 60)
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


@dataclass
class AirPumpSpec:
    """Spesifikasi fisik & kelistrikan pompa udara diafragma 12V DC."""
    model: str = "KPM27C-12V"
    rated_voltage_v: float = 12.0           # Tegangan nominal motor pompa (V)
    start_voltage_v: float = 5.5            # Tegangan minimum agar diafragma mulai memompa (V)
    rated_current_a: float = 0.35           # Arus nominal saat operasi normal @ 12 V (A) -> ~4,2 W
    mosfet_rds_on_ohm: float = 0.08         # Resistansi MOSFET/kabel seri (Ohm)
    q_max_lpm: float = 2.0                  # Debit bebas maksimum pada 12 V (L/min)
    p_max_kpa: float = 60.0                 # Tekanan statis maksimum saat saluran buntu (kPa)
    tubing_resistance_kpa_lpm: float = 12.0 # Resistansi selang + filter + ruang sensor (kPa/(L/min))
    supply_voltage_v: float = 12.0          # Tegangan catu aktual dari PSU / relai (V)


AIR_PUMP_DEFAULT_SPEC = AirPumpSpec()


class AirPump:
    """Model aktuator pompa udara diafragma 12V dengan fisika kurva P-Q & beban buntu."""

    def __init__(self, spec: AirPumpSpec = AIR_PUMP_DEFAULT_SPEC):
        self.spec = AirPumpSpec(**spec.__dict__)
        self.last_duty: float = 0.0
        self.last_telemetry: Dict[str, Any] = {}
        self.evaluate(duty=0.0, downstream_r_kpa_lpm=None, supply_voltage_v=self.spec.supply_voltage_v)

    def apply_config(self, cfg: Dict[str, Any]):
        """Memperbarui parameter fisik pompa dari atribut komponen / inspektor web."""
        if not isinstance(cfg, dict):
            return
        if "rated_voltage_v" in cfg:
            self.spec.rated_voltage_v = _clamp(cfg["rated_voltage_v"], 5.0, 24.0)
        if "start_voltage_v" in cfg:
            self.spec.start_voltage_v = _clamp(cfg["start_voltage_v"], 2.0, self.spec.rated_voltage_v * 0.85)
        if "rated_current_a" in cfg:
            self.spec.rated_current_a = _clamp(cfg["rated_current_a"], 0.05, 3.0)
        if "mosfet_rds_on_ohm" in cfg:
            self.spec.mosfet_rds_on_ohm = _clamp(cfg["mosfet_rds_on_ohm"], 0.01, 2.0)
        if "q_max_lpm" in cfg:
            self.spec.q_max_lpm = _clamp(cfg["q_max_lpm"], 0.2, 8.0)
        if "p_max_kpa" in cfg:
            self.spec.p_max_kpa = _clamp(cfg["p_max_kpa"], 10.0, 150.0)
        if "tubing_resistance_kpa_lpm" in cfg:
            self.spec.tubing_resistance_kpa_lpm = _clamp(cfg["tubing_resistance_kpa_lpm"], 1.0, 80.0)
        if "supply_voltage_v" in cfg:
            self.spec.supply_voltage_v = _clamp(cfg["supply_voltage_v"], 0.0, 24.0)

    def get_config(self) -> Dict[str, float]:
        s = self.spec
        return {
            "rated_voltage_v": round(s.rated_voltage_v, 1),
            "start_voltage_v": round(s.start_voltage_v, 1),
            "rated_current_a": round(s.rated_current_a, 2),
            "q_max_lpm": round(s.q_max_lpm, 2),
            "p_max_kpa": round(s.p_max_kpa, 1),
            "tubing_resistance_kpa_lpm": round(s.tubing_resistance_kpa_lpm, 1),
        }

    def effective_resistance_ohm(
        self,
        duty: float,
        dead_head: bool = False,
        extra_series_r_ohm: float = 0.0,
    ) -> Optional[float]:
        """Estimasi resistansi ekivalen motor pompa untuk solver bus daya 12V PSU."""
        eff_duty = _clamp(duty, 0.0, 1.0)
        if eff_duty <= 1e-4:
            return None
        s = self.spec
        load_mult = 1.35 if dead_head else 1.0
        r_nom = s.rated_voltage_v / max(s.rated_current_a * load_mult, 1e-3)
        return (r_nom / eff_duty) + s.mosfet_rds_on_ohm + max(0.0, float(extra_series_r_ohm))

    def evaluate(
        self,
        duty: float,
        downstream_r_kpa_lpm: Optional[float],
        supply_voltage_v: Optional[float] = None,
        extra_series_r_ohm: float = 0.0,
        chamber_volume_ml: float = 150.0,
    ) -> Dict[str, Any]:
        """
        Menghitung titik kerja listrik & pneumatik (Q, P, I, W, status buntu) secara deterministik.

        Parameters
        ----------
        duty : float
            Sinyal kendali pompa 0,0 (mati) sampai 1,0 (penuh).
        downstream_r_kpa_lpm : float | None
            Resistansi hidraulik paralel katup terbuka + saluran (kPa/(L/min)).
            Bernilai None atau <= 0 berarti saluran TERTUTUP TOTAL (dead-head / buntu).
        supply_voltage_v : float | None
            Tegangan aktual pada pin 12V pompa (setelah droop PSU & relai seri).
        """
        s = self.spec
        eff_duty = _clamp(duty, 0.0, 1.0)
        self.last_duty = eff_duty
        v_sup = s.supply_voltage_v if supply_voltage_v is None else max(0.0, float(supply_voltage_v))
        s.supply_voltage_v = v_sup

        active_cmd = eff_duty > 0.02
        undervoltage = active_cmd and (v_sup < s.start_voltage_v)
        running = active_cmd and (v_sup >= s.start_voltage_v)

        if not running:
            # Jika tegangan di bawah V_start tapi > 0 dan diperintahkan ON, ada arus macet kecil
            i_stall_low = (v_sup / max(s.rated_voltage_v / max(s.rated_current_a, 1e-3), 1.0)) * eff_duty if (active_cmd and v_sup > 0.2) else 0.0
            self.last_telemetry = {
                "model": s.model,
                "duty": round(eff_duty, 3),
                "running": False,
                "undervoltage": undervoltage,
                "dead_head": False,
                "v_supply_v": round(v_sup, 2),
                "i_avg_a": round(i_stall_low, 3),
                "p_elec_w": round(v_sup * i_stall_low, 2),
                "flow_lpm": 0.0,
                "pressure_kpa": 0.0,
                "speed_pct": 0.0,
                "tau_exchange_s": 0.0,
                "q_max_lpm": round(s.q_max_lpm, 2),
                "p_max_kpa": round(s.p_max_kpa, 1),
            }
            return self.last_telemetry

        # Rasio kecepatan motor (1,0 pada V_rated & duty=1,0)
        v_ratio = _clamp(v_sup / max(s.rated_voltage_v, 1.0), 0.35, 1.35)
        speed_ratio = _clamp(v_ratio * eff_duty, 0.0, 1.35)

        q_free = s.q_max_lpm * speed_ratio
        p_stall = s.p_max_kpa * (speed_ratio ** 1.35)
        r_pump = p_stall / max(q_free, 1e-6)

        dead_head = (downstream_r_kpa_lpm is None) or (downstream_r_kpa_lpm <= 0.0)
        if dead_head:
            flow_lpm = 0.0
            pressure_kpa = p_stall
            backpressure_ratio = 1.0
        else:
            r_total_pneu = r_pump + s.tubing_resistance_kpa_lpm + float(downstream_r_kpa_lpm)
            flow_lpm = p_stall / max(r_total_pneu, 1e-6)
            pressure_kpa = flow_lpm * (s.tubing_resistance_kpa_lpm + float(downstream_r_kpa_lpm))
            backpressure_ratio = _clamp(pressure_kpa / max(p_stall, 1e-6), 0.0, 1.0)

        # Arus motor: meningkat saat backpressure tinggi (dead-head ~1,35x arus nominal)
        r_ser = s.mosfet_rds_on_ohm + max(0.0, float(extra_series_r_ohm))
        i_base = s.rated_current_a * v_ratio * (0.75 + 0.60 * backpressure_ratio)
        i_avg = i_base * eff_duty
        v_motor = max(0.0, v_sup - i_avg * r_ser)
        p_elec = v_motor * i_avg

        q_ml_s = (flow_lpm * 1000.0) / 60.0
        tau_s = (max(10.0, float(chamber_volume_ml)) / q_ml_s) if q_ml_s > 1e-3 else 0.0

        self.last_telemetry = {
            "model": s.model,
            "duty": round(eff_duty, 3),
            "running": True,
            "undervoltage": False,
            "dead_head": dead_head,
            "v_supply_v": round(v_sup, 2),
            "i_avg_a": round(i_avg, 3),
            "p_elec_w": round(p_elec, 2),
            "flow_lpm": round(flow_lpm, 3),
            "pressure_kpa": round(pressure_kpa, 1),
            "speed_pct": round(speed_ratio * 100.0, 1),
            "tau_exchange_s": round(tau_s, 1),
            "q_max_lpm": round(s.q_max_lpm, 2),
            "p_max_kpa": round(s.p_max_kpa, 1),
        }
        return self.last_telemetry


if __name__ == "__main__":
    pump = AirPump()
    print("=== Uji Mandiri AirPump (KPM27C 12V Diafragma) ===")
    for label, duty, r_val, v_sup in [
        ("Mati (0%)",            0.0, 8.0,  12.0),
        ("Normal V1/V2 Terbuka", 1.0, 8.0,  12.0),
        ("Saluran Buntu (Dead)", 1.0, None, 12.0),
        ("PWM 50% Terbuka",      0.5, 8.0,  12.0),
        ("Tegangan Drop 4,5V",   1.0, 8.0,   4.5),
    ]:
        st = pump.evaluate(duty=duty, downstream_r_kpa_lpm=r_val, supply_voltage_v=v_sup)
        print(
            f"  {label:22s} | run={str(st['running']):5s} | Q={st['flow_lpm']:5.2f} L/m | "
            f"P={st['pressure_kpa']:4.1f} kPa | I={st['i_avg_a']:5.3f} A | "
            f"W={st['p_elec_w']:4.2f} W | tau={st['tau_exchange_s']:4.1f} s | buntu={st['dead_head']}"
        )
