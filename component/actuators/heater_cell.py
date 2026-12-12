#!/usr/bin/env python3
"""
heater_cell.py - Model Fisika Listrik, Termal, & Anti-Kondensasi Ruang Sel Sensor (Heater Cell)

Memodelkan pemanas ruang chamber sensor gas MOS (MQ-135, MQ-3B, TGS2602, TGS2620)
yang dijaga pada ~36-37 C oleh firmware ESP32 (GPIO26 PWM via MOSFET 12V):
  1. Kelistrikan (Hukum Ohm + MOSFET PWM + Batas Arus):
       I_peak_raw = V_supply / (R_heater + R_ds_on)
       I_peak     = min(I_peak_raw, I_max)
       P_elec     = (I_peak ** 2) * R_heater * duty
       Q_in       = efficiency * P_elec
  2. Neraca Energi Ruang Sel Sensor (SI: J, W, K):
       C_cell     = m_wall * cp_Al + rho_air * V_cell * cp_air + C_sensors
       Q_loss_amb = U_insul * A_outer * (T_cell - T_amb)
       Q_airflow  = m_dot_air * cp_air * (T_cell - T_inlet)
       dT_cell/dt = (Q_in - Q_loss_amb - Q_airflow) / C_cell
  3. Psikrometri Anti-Kondensasi (Magnus-Tetens):
       Menghitung tekanan uap aktual dari udara masuk (T_inlet, RH_inlet),
       menurunkan RH_cell secara fisik saat suhu ruang sel meningkat, serta
       menghitung titik embun (T_dew) dan margin anti-kondensasi (T_cell - T_dew).
"""

import math
from dataclasses import dataclass
from typing import Any, Dict, Tuple

# Konstanta material & udara fisik (SI)
RHO_AIR_KG_M3      = 1.20
CP_AIR_J_KGK       = 1005.0
CP_ALUMINIUM_J_KGK = 897.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def saturation_vapor_pressure_hpa(temp_c: float) -> float:
    """Tekanan uap jenuh air (hPa) dengan rumus Magnus-Tetens."""
    return 6.112 * math.exp((17.67 * temp_c) / (temp_c + 243.5))


def dew_point_c(temp_c: float, rh_pct: float) -> float:
    """Menghitung titik embun (C) dari suhu (C) dan kelembapan relatif (%)."""
    rh = _clamp(rh_pct, 1.0, 100.0)
    gamma = math.log(rh / 100.0) + (17.67 * temp_c) / (temp_c + 243.5)
    return (243.5 * gamma) / (17.67 - gamma)


def psychrometric_rh_at_temp(t_inlet_c: float, rh_inlet_pct: float, t_target_c: float) -> float:
    """Menghitung RH baru (%) bila massa udara (t_inlet_c, rh_inlet_pct) dipanaskan ke t_target_c."""
    e_actual = saturation_vapor_pressure_hpa(t_inlet_c) * (_clamp(rh_inlet_pct, 1.0, 100.0) / 100.0)
    e_sat_target = saturation_vapor_pressure_hpa(t_target_c)
    if e_sat_target <= 1e-6:
        return 100.0
    return _clamp(100.0 * (e_actual / e_sat_target), 5.0, 100.0)


@dataclass
class HeaterCellSpec:
    """Spesifikasi fisik & kelistrikan pemanas ruang sel sensor gas."""
    supply_voltage_v: float = 12.0     # Tegangan catu aktual dari PSU -> Relai -> F5 (V)
    resistance_ohm: float = 10.0       # Resistansi elemen pemanas sel (Ohm) -> ~14,3 W @ 12 V
    max_current_a: float = 5.0         # Batas arus maksimum PSU / driver (A)
    mosfet_rds_on_ohm: float = 0.05    # R_DS(on) MOSFET + kabel (Ohm)
    surface_area_cm2: float = 20.0     # Luas permukaan elemen pemanas sel (cm^2, mis. 4x5 cm)
    chamber_volume_ml: float = 150.0   # Volume udara ruang sel sensor (mL)
    chamber_wall_mass_g: float = 45.0  # Massa dinding aluminium/housing ruang sel (gram)
    outer_area_cm2: float = 180.0      # Luas permukaan luar kotak ruang sel (cm^2)
    insulation_u_w_m2k: float = 12.0   # Koefisien rugi panas ke udara ruang (W/(m^2*K))
    efficiency: float = 0.88           # Efisiensi kopling kalor elemen ke ruang sel (0,40-0,98)
    sensors_cap_j_k: float = 8.0       # Kapasitas panas gabungan 4 kapsul sensor & PCB (J/K)


HEATER_CELL_DEFAULT_SPEC = HeaterCellSpec()


class HeaterCell:
    """Model aktuator pemanas ruang sel sensor dengan fisika termal & anti-kondensasi."""

    def __init__(self, spec: HeaterCellSpec = HEATER_CELL_DEFAULT_SPEC):
        self.spec = HeaterCellSpec(**spec.__dict__)
        self.last_duty: float = 0.0
        self.last_trip_active: bool = False
        self.last_telemetry: Dict[str, Any] = {}
        self._refresh_telemetry(
            duty=0.0,
            t_cell_c=22.0,
            t_amb_c=21.0,
            t_inlet_c=21.0,
            rh_inlet_pct=54.0,
            airflow_lpm=0.0,
            trip_active=False,
        )

    def apply_config(self, cfg: Dict[str, Any]):
        """Memperbarui parameter fisik pemanas sel dari atribut komponen / UI."""
        if not isinstance(cfg, dict):
            return
        if "supply_voltage_v" in cfg:
            self.spec.supply_voltage_v = _clamp(cfg["supply_voltage_v"], 0.0, 24.0)
        if "resistance_ohm" in cfg:
            self.spec.resistance_ohm = _clamp(cfg["resistance_ohm"], 1.0, 150.0)
        if "max_current_a" in cfg:
            self.spec.max_current_a = _clamp(cfg["max_current_a"], 0.2, 15.0)
        if "mosfet_rds_on_ohm" in cfg:
            self.spec.mosfet_rds_on_ohm = _clamp(cfg["mosfet_rds_on_ohm"], 0.005, 2.0)
        if "surface_area_cm2" in cfg:
            self.spec.surface_area_cm2 = _clamp(cfg["surface_area_cm2"], 4.0, 120.0)
        if "chamber_volume_ml" in cfg:
            self.spec.chamber_volume_ml = _clamp(cfg["chamber_volume_ml"], 20.0, 1000.0)
        if "chamber_wall_mass_g" in cfg:
            self.spec.chamber_wall_mass_g = _clamp(cfg["chamber_wall_mass_g"], 10.0, 500.0)
        if "outer_area_cm2" in cfg:
            self.spec.outer_area_cm2 = _clamp(cfg["outer_area_cm2"], 40.0, 800.0)
        if "insulation_u_w_m2k" in cfg:
            self.spec.insulation_u_w_m2k = _clamp(cfg["insulation_u_w_m2k"], 2.0, 50.0)
        if "efficiency" in cfg:
            val = float(cfg["efficiency"])
            if val > 1.0:
                val /= 100.0
            self.spec.efficiency = _clamp(val, 0.40, 0.98)

    def get_config(self) -> Dict[str, float]:
        s = self.spec
        return {
            "supply_voltage_v": round(s.supply_voltage_v, 2),
            "resistance_ohm": round(s.resistance_ohm, 2),
            "max_current_a": round(s.max_current_a, 2),
            "mosfet_rds_on_ohm": round(s.mosfet_rds_on_ohm, 3),
            "surface_area_cm2": round(s.surface_area_cm2, 1),
            "chamber_volume_ml": round(s.chamber_volume_ml, 1),
            "chamber_wall_mass_g": round(s.chamber_wall_mass_g, 1),
            "outer_area_cm2": round(s.outer_area_cm2, 1),
            "insulation_u_w_m2k": round(s.insulation_u_w_m2k, 1),
            "efficiency": round(s.efficiency, 3),
        }

    def electrical_metrics(self, duty: float, trip_active: bool = False) -> Dict[str, Any]:
        """Menghitung arus, batas arus, daya listrik, dan kalor masuk berdasarkan Hukum Ohm."""
        s = self.spec
        eff_duty = 0.0 if trip_active else _clamp(duty, 0.0, 1.0)
        r_total = s.resistance_ohm + s.mosfet_rds_on_ohm
        i_peak_raw = s.supply_voltage_v / r_total
        current_limited = i_peak_raw > s.max_current_a
        i_peak = min(i_peak_raw, s.max_current_a)

        i_avg = i_peak * eff_duty
        p_peak_w = (i_peak ** 2) * s.resistance_ohm
        p_elec_w = p_peak_w * eff_duty
        p_mosfet_w = (i_peak ** 2) * s.mosfet_rds_on_ohm * eff_duty
        q_in_w = s.efficiency * p_elec_w
        power_density_w_cm2 = p_elec_w / max(s.surface_area_cm2, 1e-6)

        return {
            "duty": eff_duty,
            "v_supply_v": s.supply_voltage_v,
            "i_peak_a": i_peak,
            "i_avg_a": i_avg,
            "current_limited": current_limited,
            "p_peak_w": p_peak_w,
            "p_elec_w": p_elec_w,
            "p_mosfet_w": p_mosfet_w,
            "q_in_w": q_in_w,
            "power_density_w_cm2": power_density_w_cm2,
        }

    def thermal_parameters(self, airflow_lpm: float = 0.0) -> Dict[str, float]:
        """Menghitung kapasitas panas ruang sel (J/K) dan konduktansi rugi panas (W/K)."""
        s = self.spec
        m_wall_kg = s.chamber_wall_mass_g * 1e-3
        vol_m3 = s.chamber_volume_ml * 1e-6
        m_air_kg = RHO_AIR_KG_M3 * vol_m3

        c_wall_j_k = m_wall_kg * CP_ALUMINIUM_J_KGK
        c_air_j_k = m_air_kg * CP_AIR_J_KGK
        c_cell_j_k = c_wall_j_k + c_air_j_k + s.sensors_cap_j_k

        outer_m2 = s.outer_area_cm2 * 1e-4
        g_loss_amb_w_k = s.insulation_u_w_m2k * outer_m2

        # Konduktansi adveksi aliran udara pompa: m_dot * cp_air
        flow_m3_s = max(0.0, float(airflow_lpm)) / 60000.0
        g_airflow_w_k = RHO_AIR_KG_M3 * flow_m3_s * CP_AIR_J_KGK

        return {
            "c_wall_j_k": c_wall_j_k,
            "c_air_j_k": c_air_j_k,
            "c_cell_j_k": c_cell_j_k,
            "g_loss_amb_w_k": g_loss_amb_w_k,
            "g_airflow_w_k": g_airflow_w_k,
        }

    def step_thermal(
        self,
        dt_s: float,
        duty: float,
        t_cell_c: float,
        t_amb_c: float,
        t_inlet_c: float = 21.0,
        rh_inlet_pct: float = 54.0,
        airflow_lpm: float = 0.0,
        trip_active: bool = False,
    ) -> Tuple[float, float]:
        """
        Memajukan suhu ruang sel sensor (t_cell_c) dan menghitung kelembapan relatif
        ruang sel aktual (rh_cell_pct) menggunakan sub-stepping 0,1 s.

        Mengembalikan tuple (t_cell_c_baru, rh_cell_pct_baru).
        """
        elec = self.electrical_metrics(duty, trip_active=trip_active)
        th = self.thermal_parameters(airflow_lpm=airflow_lpm)
        q_in = elec["q_in_w"]

        n_sub = max(1, int(round(max(dt_s, 0.05) / 0.1)))
        sub_dt = dt_s / n_sub
        tc = float(t_cell_c)
        ta = float(t_amb_c)
        tin = float(t_inlet_c)

        c_cell = th["c_cell_j_k"]
        g_amb = th["g_loss_amb_w_k"]
        g_air = th["g_airflow_w_k"]

        for _ in range(n_sub):
            q_amb = g_amb * (tc - ta)
            q_air = g_air * (tc - tin)
            tc += sub_dt * ((q_in - q_amb - q_air) / c_cell)
            tc = _clamp(tc, -10.0, 200.0)

        rh_cell = psychrometric_rh_at_temp(tin, rh_inlet_pct, tc)
        self._refresh_telemetry(
            duty=duty,
            t_cell_c=tc,
            t_amb_c=ta,
            t_inlet_c=tin,
            rh_inlet_pct=rh_inlet_pct,
            airflow_lpm=airflow_lpm,
            trip_active=trip_active,
        )
        return (tc, rh_cell)

    def _refresh_telemetry(
        self,
        duty: float,
        t_cell_c: float,
        t_amb_c: float,
        t_inlet_c: float,
        rh_inlet_pct: float,
        airflow_lpm: float,
        trip_active: bool,
    ):
        elec = self.electrical_metrics(duty, trip_active=trip_active)
        th = self.thermal_parameters(airflow_lpm=airflow_lpm)
        q_amb = th["g_loss_amb_w_k"] * (t_cell_c - t_amb_c)
        q_air = th["g_airflow_w_k"] * (t_cell_c - t_inlet_c)
        rh_cell = psychrometric_rh_at_temp(t_inlet_c, rh_inlet_pct, t_cell_c)
        t_dew = dew_point_c(t_inlet_c, rh_inlet_pct)
        dew_margin = t_cell_c - t_dew

        self.last_duty = elec["duty"]
        self.last_trip_active = bool(trip_active)
        self.last_telemetry = {
            "config": self.get_config(),
            "duty_pct": round(elec["duty"] * 100.0, 1),
            "trip_active": bool(trip_active),
            "i_peak_a": round(elec["i_peak_a"], 2),
            "i_avg_a": round(elec["i_avg_a"], 2),
            "current_limited": bool(elec["current_limited"]),
            "p_peak_w": round(elec["p_peak_w"], 2),
            "p_elec_w": round(elec["p_elec_w"], 2),
            "p_mosfet_w": round(elec["p_mosfet_w"], 3),
            "q_in_w": round(elec["q_in_w"], 2),
            "power_density_w_cm2": round(elec["power_density_w_cm2"], 3),
            "q_loss_amb_w": round(q_amb, 2),
            "q_airflow_w": round(q_air, 2),
            "c_cell_j_k": round(th["c_cell_j_k"], 1),
            "g_loss_amb_w_k": round(th["g_loss_amb_w_k"], 3),
            "airflow_lpm": round(airflow_lpm, 2),
            "t_cell_c": round(t_cell_c, 2),
            "rh_cell_pct": round(rh_cell, 1),
            "t_dew_c": round(t_dew, 2),
            "dew_margin_c": round(dew_margin, 2),
            "condensation_risk": bool(dew_margin < 2.0),
        }

    def get_status(self) -> Dict[str, Any]:
        return dict(self.last_telemetry)


def _self_test():
    hc = HeaterCell()
    e = hc.electrical_metrics(1.0)
    th = hc.thermal_parameters(airflow_lpm=0.8)
    print("=== UJI SATUAN HEATER CELL (FISIKA RUANG SEL SENSOR & ANTI-KONDENSASI) ===")
    print(
        f"Default: V={hc.spec.supply_voltage_v}V, R={hc.spec.resistance_ohm} Ohm, "
        f"A_el={hc.spec.surface_area_cm2} cm2, Vol={hc.spec.chamber_volume_ml} mL, "
        f"Massa={hc.spec.chamber_wall_mass_g} g Al, U_insul={hc.spec.insulation_u_w_m2k} W/m2K"
    )
    print(
        f"Listrik ON 100%: I_peak={e['i_peak_a']:.2f} A, P_elec={e['p_elec_w']:.1f} W, "
        f"Q_in={e['q_in_w']:.1f} W, Densitas={e['power_density_w_cm2']:.2f} W/cm2"
    )
    print(
        f"Termal: C_cell={th['c_cell_j_k']:.1f} J/K, G_amb={th['g_loss_amb_w_k']:.3f} W/K, "
        f"G_air(@0.8 L/m)={th['g_airflow_w_k']:.4f} W/K"
    )

    # 1. Uji pemanasan ruang sel dari 22 C (Bandung 80% RH) menuju target 36,5 C
    tc = 22.0
    t_reach = None
    rh_final = 80.0
    for sec in range(1, 181):
        duty = 0.0 if tc >= 41.0 else _clamp((36.8 - tc) * 0.8, 0.0, 1.0)
        tc, rh_final = hc.step_thermal(
            dt_s=1.0, duty=duty, t_cell_c=tc, t_amb_c=22.0,
            t_inlet_c=22.0, rh_inlet_pct=80.0, airflow_lpm=0.0, trip_active=False
        )
        if t_reach is None and tc >= 35.0:
            t_reach = sec
    st = hc.get_status()
    assert t_reach is not None and 30 <= t_reach <= 120, f"Waktu pemanasan sel tidak wajar: {t_reach}s (tc={tc:.2f})"
    assert 35.5 <= tc <= 37.2, f"Suhu steady-state sel melenceng: {tc:.2f} C"
    assert rh_final < 42.0 and not st["condensation_risk"], f"Anti-kondensasi gagal: RH={rh_final}%"
    print(
        f"[OK] Ruang sel mencapai 35 C dalam {t_reach}s | Steady t=180s: T_sel={tc:.2f} C, "
        f"RH_sel turun 80% -> {rh_final:.1f}% (T_dew={st['t_dew_c']} C, margin +{st['dew_margin_c']} C)"
    )

    # 2. Uji udara headspace susu hangat lembap (30 C / 85% RH) pada ruang sel 36,5 C
    rh_hs = psychrometric_rh_at_temp(30.0, 85.0, 36.5)
    td_hs = dew_point_c(30.0, 85.0)
    assert rh_hs < 65.0 and (36.5 - td_hs) > 8.0
    print(
        f"[OK] Headspace susu (30 C, 85% RH, T_dew={td_hs:.1f} C) di sel 36,5 C -> "
        f"RH_sel={rh_hs:.1f}% (aman dari pengembunan, margin +{36.5 - td_hs:.1f} C)"
    )

    # 3. Uji insulasi buruk (U=35 vs U=12 W/m2K) -> suhu lebih rendah pada daya sama
    hc_poor = HeaterCell()
    hc_poor.apply_config({"insulation_u_w_m2k": 35.0})
    tc2 = 22.0
    for _ in range(t_reach):
        tc2, _ = hc_poor.step_thermal(1.0, 1.0, tc2, 22.0)
    assert tc2 < 34.0, f"Insulasi buruk seharusnya lebih lambat panas: {tc2:.2f} C"
    print(f"[OK] Insulasi buruk (U=35 W/m2K) pada t={t_reach}s -> T_sel={tc2:.2f} C (< 35,0 C)")

    # 4. Uji resistansi lebih besar (25 Ohm) -> daya turun signifikan
    hc_highr = HeaterCell()
    hc_highr.apply_config({"resistance_ohm": 25.0})
    e_hi = hc_highr.electrical_metrics(1.0)
    assert e_hi["p_elec_w"] < 6.0
    print(f"[OK] Resistansi 25 Ohm @ 12V -> I={e_hi['i_peak_a']:.2f} A, P={e_hi['p_elec_w']:.2f} W")

    print("\nSEMUA PENGUJIAN SATUAN HEATER CELL LULUS 100%!")


if __name__ == "__main__":
    _self_test()
