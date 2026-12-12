#!/usr/bin/env python3
"""
heater_plate.py - Model Fisika Listrik & Perpindahan Panas Pelat Pemanas -> Cawan Susu

Memodelkan secara nyata rantai fisik:
  1. Kelistrikan (Hukum Ohm + MOSFET PWM + Batas Arus PSU):
       I_peak_raw = V_supply / (R_heater + R_ds_on)
       I_peak     = min(I_peak_raw, I_max)
       I_avg      = I_peak * duty
       P_elec     = (I_peak ** 2) * R_heater * duty
       Q_in       = efficiency * P_elec
  2. Kapasitas Termal (SI: J/K):
       C_plate    = rho_Al * A_plate * thickness_m * cp_Al + C_heater_core
       C_milk     = rho_milk * V_milk_m3 * cp_milk + C_cup
  3. Perpindahan Panas 2-Node (Pelat <-> Cawan Susu <-> Udara Ruang):
       Q_p2m      = U_contact * A_plate * (T_plate - T_milk)
       Q_p2amb    = h_air_plate * (2 * A_plate) * (T_plate - T_amb)
       Q_m2amb    = h_air_cup * A_cup_air * (T_milk - T_amb)
       dT_plate/dt = (Q_in - Q_p2m - Q_p2amb) / C_plate
       dT_milk/dt  = (Q_p2m - Q_m2amb) / C_milk
"""

from dataclasses import dataclass
from typing import Any, Dict, Tuple

# Konstanta material fisik (SI)
RHO_ALUMINIUM_KG_M3 = 2700.0
CP_ALUMINIUM_J_KGK  = 897.0
RHO_MILK_KG_M3      = 1030.0
CP_MILK_J_KGK       = 3930.0
H_AIR_PLATE_W_M2K   = 14.0    # Konveksi alami bawah & tepi pelat ke udara ruang
H_AIR_CUP_W_M2K     = 11.0    # Konveksi alami dinding & tutup cawan ke udara ruang


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


@dataclass
class HeaterPlateSpec:
    """Spesifikasi fisik & kelistrikan pelat pemanas cawan susu."""
    supply_voltage_v: float = 12.0     # Tegangan catu (V), mis. 12 V DC
    resistance_ohm: float = 3.6        # Resistansi elemen pemanas (Ohm) -> ~40 W @ 12 V
    max_current_a: float = 5.0         # Batas arus maksimum PSU / driver (A)
    mosfet_rds_on_ohm: float = 0.05    # R_DS(on) MOSFET + kabel (Ohm)
    surface_area_cm2: float = 36.0     # Luas permukaan pelat pemanas (cm^2, mis. 6x6 cm)
    plate_thickness_mm: float = 3.0    # Ketebalan pelat aluminium (mm)
    contact_u_w_m2k: float = 450.0     # Koefisien transfer panas pelat -> susu (W/(m^2*K))
    efficiency: float = 0.85           # Efisiensi kopling kalor elemen ke pelat (0,50-0,98)
    milk_volume_ml: float = 50.0       # Volume sampel susu di cawan (mL)
    heater_core_cap_j_k: float = 12.0  # Kapasitas panas tambahan elemen keramik/isolator (J/K)
    cup_cap_j_k: float = 18.0          # Kapasitas panas cawan stainless/aluminium (J/K)


HEATER_PLATE_DEFAULT_SPEC = HeaterPlateSpec()


class HeaterPlate:
    """Model aktuator pelat pemanas dengan fisika listrik & perpindahan panas 2-node."""

    def __init__(self, spec: HeaterPlateSpec = HEATER_PLATE_DEFAULT_SPEC):
        self.spec = HeaterPlateSpec(**spec.__dict__)
        self.last_duty: float = 0.0
        self.last_trip_active: bool = False
        self.last_telemetry: Dict[str, Any] = {}
        self._refresh_telemetry(duty=0.0, t_plate_c=22.0, t_milk_c=22.0, t_amb_c=21.0, trip_active=False)

    def apply_config(self, cfg: Dict[str, Any]):
        """Memperbarui parameter fisik dari atribut komponen / panel konfigurasi web."""
        if not isinstance(cfg, dict):
            return
        if "supply_voltage_v" in cfg:
            self.spec.supply_voltage_v = _clamp(cfg["supply_voltage_v"], 3.0, 24.0)
        if "resistance_ohm" in cfg:
            self.spec.resistance_ohm = _clamp(cfg["resistance_ohm"], 0.5, 100.0)
        if "max_current_a" in cfg:
            self.spec.max_current_a = _clamp(cfg["max_current_a"], 0.2, 15.0)
        if "mosfet_rds_on_ohm" in cfg:
            self.spec.mosfet_rds_on_ohm = _clamp(cfg["mosfet_rds_on_ohm"], 0.005, 2.0)
        if "surface_area_cm2" in cfg:
            self.spec.surface_area_cm2 = _clamp(cfg["surface_area_cm2"], 4.0, 150.0)
        if "plate_thickness_mm" in cfg:
            self.spec.plate_thickness_mm = _clamp(cfg["plate_thickness_mm"], 1.0, 15.0)
        if "contact_u_w_m2k" in cfg:
            self.spec.contact_u_w_m2k = _clamp(cfg["contact_u_w_m2k"], 50.0, 1200.0)
        if "efficiency" in cfg:
            val = float(cfg["efficiency"])
            if val > 1.0:
                val /= 100.0
            self.spec.efficiency = _clamp(val, 0.40, 0.98)
        if "milk_volume_ml" in cfg:
            self.spec.milk_volume_ml = _clamp(cfg["milk_volume_ml"], 10.0, 200.0)

    def get_config(self) -> Dict[str, float]:
        s = self.spec
        return {
            "supply_voltage_v": round(s.supply_voltage_v, 2),
            "resistance_ohm": round(s.resistance_ohm, 2),
            "max_current_a": round(s.max_current_a, 2),
            "mosfet_rds_on_ohm": round(s.mosfet_rds_on_ohm, 3),
            "surface_area_cm2": round(s.surface_area_cm2, 1),
            "plate_thickness_mm": round(s.plate_thickness_mm, 1),
            "contact_u_w_m2k": round(s.contact_u_w_m2k, 1),
            "efficiency": round(s.efficiency, 3),
            "milk_volume_ml": round(s.milk_volume_ml, 1),
        }

    def electrical_metrics(self, duty: float, trip_active: bool = False) -> Dict[str, Any]:
        """Menghitung arus, batas arus, daya listrik, dan kalor masuk berdasarkan Hukum Ohm."""
        s = self.spec
        eff_duty = 0.0 if trip_active else _clamp(duty, 0.0, 1.0)
        r_total = s.resistance_ohm + s.mosfet_rds_on_ohm
        i_peak_raw = s.supply_voltage_v / r_total
        current_limited = i_peak_raw > s.max_current_a
        i_peak = min(i_peak_raw, s.max_current_a)
        v_eff = i_peak * s.resistance_ohm  # Tegangan efektif pada elemen pemanas saat ON

        i_avg = i_peak * eff_duty
        p_peak_w = (i_peak ** 2) * s.resistance_ohm
        p_elec_w = p_peak_w * eff_duty
        p_mosfet_w = (i_peak ** 2) * s.mosfet_rds_on_ohm * eff_duty
        q_in_w = s.efficiency * p_elec_w
        power_density_w_cm2 = p_elec_w / max(s.surface_area_cm2, 1e-6)

        return {
            "duty": eff_duty,
            "v_supply_v": s.supply_voltage_v,
            "v_element_on_v": v_eff,
            "i_peak_raw_a": i_peak_raw,
            "i_peak_a": i_peak,
            "i_avg_a": i_avg,
            "current_limited": current_limited,
            "p_peak_w": p_peak_w,
            "p_elec_w": p_elec_w,
            "p_mosfet_w": p_mosfet_w,
            "q_in_w": q_in_w,
            "power_density_w_cm2": power_density_w_cm2,
        }

    def thermal_parameters(self) -> Dict[str, float]:
        """Menghitung kapasitas panas pelat & susu (J/K) dan konduktansi termal (W/K)."""
        s = self.spec
        area_m2 = s.surface_area_cm2 * 1e-4
        thick_m = s.plate_thickness_mm * 1e-3

        m_plate_kg = RHO_ALUMINIUM_KG_M3 * area_m2 * thick_m
        c_plate_j_k = m_plate_kg * CP_ALUMINIUM_J_KGK + s.heater_core_cap_j_k

        vol_m3 = s.milk_volume_ml * 1e-6
        m_milk_kg = RHO_MILK_KG_M3 * vol_m3
        c_milk_j_k = m_milk_kg * CP_MILK_J_KGK + s.cup_cap_j_k

        # Konduktansi termal pelat -> cawan susu sebanding dengan luas permukaan & U
        g_plate_milk_w_k = s.contact_u_w_m2k * area_m2
        # Rugi konveksi permukaan bawah & samping pelat ke udara ruang
        g_plate_amb_w_k = H_AIR_PLATE_W_M2K * (1.8 * area_m2)
        # Rugi konveksi dinding luar cawan susu ke udara ruang (sebanding V^(2/3))
        cup_outer_area_m2 = 0.0085 * ((s.milk_volume_ml / 50.0) ** (2.0 / 3.0))
        g_milk_amb_w_k = H_AIR_CUP_W_M2K * cup_outer_area_m2

        return {
            "area_m2": area_m2,
            "m_plate_g": m_plate_kg * 1000.0,
            "m_milk_g": m_milk_kg * 1000.0,
            "c_plate_j_k": c_plate_j_k,
            "c_milk_j_k": c_milk_j_k,
            "g_plate_milk_w_k": g_plate_milk_w_k,
            "g_plate_amb_w_k": g_plate_amb_w_k,
            "g_milk_amb_w_k": g_milk_amb_w_k,
        }

    def step_thermal(
        self,
        dt_s: float,
        duty: float,
        t_plate_c: float,
        t_milk_c: float,
        t_amb_c: float,
        trip_active: bool = False,
    ) -> Tuple[float, float]:
        """
        Memajukan suhu pelat & suhu susu selama dt_s detik menggunakan sub-stepping 0,1 s
        agar stabil secara numerik meskipun pengguna memilih pelat kecil atau daya tinggi.
        """
        elec = self.electrical_metrics(duty, trip_active=trip_active)
        th = self.thermal_parameters()
        q_in = elec["q_in_w"]

        n_sub = max(1, int(round(max(dt_s, 0.05) / 0.1)))
        sub_dt = dt_s / n_sub
        tp = float(t_plate_c)
        tm = float(t_milk_c)
        ta = float(t_amb_c)

        c_p = th["c_plate_j_k"]
        c_m = th["c_milk_j_k"]
        g_pm = th["g_plate_milk_w_k"]
        g_pa = th["g_plate_amb_w_k"]
        g_ma = th["g_milk_amb_w_k"]

        for _ in range(n_sub):
            q_pm = g_pm * (tp - tm)
            q_pa = g_pa * (tp - ta)
            q_ma = g_ma * (tm - ta)
            tp += sub_dt * ((q_in - q_pm - q_pa) / c_p)
            tm += sub_dt * ((q_pm - q_ma) / c_m)
            # Batas fisik masuk akal (tidak melebihi suhu leleh / tidak di bawah absolut)
            tp = _clamp(tp, -10.0, 250.0)
            tm = _clamp(tm, -10.0, 100.0)

        self._refresh_telemetry(
            duty=duty, t_plate_c=tp, t_milk_c=tm, t_amb_c=ta, trip_active=trip_active
        )
        return (tp, tm)

    def _refresh_telemetry(
        self,
        duty: float,
        t_plate_c: float,
        t_milk_c: float,
        t_amb_c: float,
        trip_active: bool,
    ):
        elec = self.electrical_metrics(duty, trip_active=trip_active)
        th = self.thermal_parameters()
        q_pm = th["g_plate_milk_w_k"] * (t_plate_c - t_milk_c)
        q_pa = th["g_plate_amb_w_k"] * (t_plate_c - t_amb_c)
        q_ma = th["g_milk_amb_w_k"] * (t_milk_c - t_amb_c)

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
            "q_plate_to_milk_w": round(q_pm, 2),
            "q_loss_amb_w": round(q_pa + q_ma, 2),
            "c_plate_j_k": round(th["c_plate_j_k"], 1),
            "c_milk_j_k": round(th["c_milk_j_k"], 1),
            "g_plate_milk_w_k": round(th["g_plate_milk_w_k"], 3),
            "m_plate_g": round(th["m_plate_g"], 1),
            "m_milk_g": round(th["m_milk_g"], 1),
            "t_plate_c": round(t_plate_c, 2),
            "t_milk_c": round(t_milk_c, 2),
        }

    def get_status(self) -> Dict[str, Any]:
        return dict(self.last_telemetry)


def _self_test():
    hp = HeaterPlate()
    elec_full = hp.electrical_metrics(1.0)
    th = hp.thermal_parameters()
    print("=== UJI SATUAN HEATER PLATE (FISIKA LISTRIK & PERPINDAHAN PANAS) ===")
    print(
        f"Default: V={hp.spec.supply_voltage_v}V, R={hp.spec.resistance_ohm} Ohm, "
        f"Imax={hp.spec.max_current_a}A, A={hp.spec.surface_area_cm2} cm2, "
        f"U={hp.spec.contact_u_w_m2k} W/m2K, Susu={hp.spec.milk_volume_ml} mL"
    )
    print(
        f"Listrik ON 100%: I_peak={elec_full['i_peak_a']:.2f} A, "
        f"P_elec={elec_full['p_elec_w']:.1f} W, Q_in={elec_full['q_in_w']:.1f} W, "
        f"Densitas={elec_full['power_density_w_cm2']:.2f} W/cm2"
    )
    print(
        f"Termal: C_plate={th['c_plate_j_k']:.1f} J/K ({th['m_plate_g']:.1f} g Al), "
        f"C_milk={th['c_milk_j_k']:.1f} J/K ({th['m_milk_g']:.1f} g susu), "
        f"G_p2m={th['g_plate_milk_w_k']:.2f} W/K"
    )

    # 1. Simulasi pemanasan susu 50 mL dari 22 C -> 29,5 C dengan kontrol firmware (batas pelat 42 C)
    tp, tm, ta = 22.0, 22.0, 21.0
    t_reach = None
    for sec in range(1, 181):
        duty = 0.0
        if tp < 42.0:
            duty = 1.0 if tm < 28.8 else max(0.0, min(1.0, (30.2 - tm) * 1.1))
        tp, tm = hp.step_thermal(1.0, duty, tp, tm, ta, trip_active=False)
        if t_reach is None and tm >= 29.5:
            t_reach = sec
    assert t_reach is not None and 35 <= t_reach <= 120, f"Waktu panaskan tidak wajar: {t_reach}s (tm={tm:.2f}C)"
    print(f"[OK] Susu 50 mL mencapai 29,5 C dalam {t_reach} detik (akhir t=180s: T_pelat={tp:.2f} C, T_susu={tm:.2f} C)")

    # 2. Uji perubahan resistansi lebih besar (12 Ohm) -> pemanasan harus jauh lebih lambat
    hp_slow = HeaterPlate()
    hp_slow.apply_config({"resistance_ohm": 12.0})
    tp2, tm2 = 22.0, 22.0
    for _ in range(t_reach):
        duty = 1.0 if tp2 < 42.0 else 0.0
        tp2, tm2 = hp_slow.step_thermal(1.0, duty, tp2, tm2, 21.0)
    assert tm2 < 27.0, f"Resistansi 12 Ohm seharusnya jauh lebih lambat, dapat {tm2:.2f} C"
    print(f"[OK] Resistansi 12 Ohm pada t={t_reach}s -> T_susu={tm2:.2f} C (< 29,5 C, konsisten Hukum Ohm)")

    # 3. Uji limit arus PSU (Imax = 1,5 A)
    hp_lim = HeaterPlate()
    hp_lim.apply_config({"max_current_a": 1.5})
    e_lim = hp_lim.electrical_metrics(1.0)
    assert e_lim["current_limited"] and abs(e_lim["i_peak_a"] - 1.5) < 1e-6
    print(f"[OK] Batas arus 1,5 A aktif: I_peak={e_lim['i_peak_a']:.2f} A, P={e_lim['p_elec_w']:.1f} W")

    # 4. Uji luas permukaan lebih kecil (10 cm^2 vs 36 cm^2) -> konduktansi pelat->susu turun proporsional
    hp_small = HeaterPlate()
    hp_small.apply_config({"surface_area_cm2": 10.0})
    assert hp_small.thermal_parameters()["g_plate_milk_w_k"] < hp.thermal_parameters()["g_plate_milk_w_k"] * 0.35
    print(
        f"[OK] Luas 10 cm2 -> G_p2m={hp_small.thermal_parameters()['g_plate_milk_w_k']:.2f} W/K "
        f"(vs {th['g_plate_milk_w_k']:.2f} W/K pada 36 cm2)"
    )

    print("\nSEMUA PENGUJIAN SATUAN HEATER PLATE LULUS 100%!")


if __name__ == "__main__":
    _self_test()
