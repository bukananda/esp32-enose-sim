#!/usr/bin/env python3
"""
base_mos.py - Kelas dasar fisika & rangkaian listrik untuk sensor gas MOS (SnO2)
Dipakai oleh:
  - mq135.py   (Winsen MQ135 Manual v1.4)
  - mq3b.py    (Winsen MQ-3B Manual v1.5)
  - tgs2602.py (Figaro TGS2602-B00 REV 06/15)
  - tgs2620.py (Figaro TGS2620-C00 REV 08/14)

Fitur utama:
  1. Interpolasi kurva sensitivitas log-log (Rs/R0 vs ppm) dari titik grafik datasheet.
  2. Penggabungan multi-gas (cross-sensitivity) berbasis penjumlahan konduktansi (1/Rs).
  3. Interpolasi bilinear 2D kurva Temperature/Humidity Dependency (T x RH).
  4. Dinamika respons naik (tau_rise) dan pemulihan dua tahap (cepat + ekor desorpsi lambat).
  5. Model rangkaian pembagi RL (Fig 2 / Basic Measuring Circuit), daya chip Ps (<= 15 mW Figaro),
     pembagi tegangan 15 kOhm / 22 kOhm, dan kuantisasi 16-bit ADS1115 (PGA +-4,096 V).
"""

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


def _interp_1d(x: float, points: List[Tuple[float, float]]) -> float:
    """Interpolasi linear 1D dengan penjepitan aman di ujung rentang."""
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        if x0 <= x <= x1:
            t = (x - x0) / max(x1 - x0, 1e-12)
            return y0 + t * (y1 - y0)
    return points[-1][1]


def loglog_sensitivity_ratio(
    ppm: float,
    points: List[Tuple[float, float]],
    air_ratio: float,
    min_ratio_floor: float = 0.01,
) -> float:
    """
    Menghitung rasio Rs/R0_ref dari tabel titik (ppm, Rs/R0_ref) grafik log-log datasheet.
    - ppm <= 0          : mengembalikan air_ratio (udara bersih).
    - 0 < ppm < c_min   : transisi halus berbasis konduktansi linear dari udara bersih ke c_min.
    - c_min <= ppm <= c_max : interpolasi linear pada skala log10-log10 (tepat di semua titik datasheet).
    - ppm > c_max       : ekstrapolasi log-log dengan batas bawah aman.
    """
    if ppm <= 0.0 or not points:
        return air_ratio

    c_min, r_min = points[0]
    if ppm < c_min:
        # Transisi halus di ruang konduktansi G = 1/ratio agar kontinu di ppm = 0 dan ppm = c_min
        g_air = 1.0 / air_ratio
        g_cmin = 1.0 / r_min
        frac = ppm / c_min
        g_val = g_air + frac * (g_cmin - g_air)
        return 1.0 / max(g_val, 1e-9)

    # Cari segmen log-log yang mengapit ppm
    log_c = math.log10(ppm)
    for i in range(len(points) - 1):
        c0, r0 = points[i]
        c1, r1 = points[i + 1]
        if c0 <= ppm <= c1:
            t = (log_c - math.log10(c0)) / max(math.log10(c1) - math.log10(c0), 1e-12)
            log_r = math.log10(r0) + t * (math.log10(r1) - math.log10(r0))
            return max(min_ratio_floor, min(air_ratio, 10.0 ** log_r))

    # Ekstrapolasi di atas titik tertinggi dengan kemiringan segmen terakhir
    if len(points) >= 2:
        c0, r0 = points[-2]
        c1, r1 = points[-1]
        slope = (math.log10(r1) - math.log10(r0)) / max(math.log10(c1) - math.log10(c0), 1e-12)
        log_r = math.log10(r1) + slope * (log_c - math.log10(c1))
        return max(min_ratio_floor, min(air_ratio, 10.0 ** log_r))
    return max(min_ratio_floor, min(air_ratio, points[-1][1]))


def bilinear_trh_factor(
    temp_c: float,
    rh_pct: float,
    trh_table: Dict[float, List[Tuple[float, float]]],
) -> float:
    """
    Interpolasi bilinear 2D faktor koreksi resistansi dari tabel grafik Temperature/Humidity
    datasheet: {rh_pct: [(temp_c, factor), ...]}.
    """
    rh_keys = sorted(trh_table.keys())
    if not rh_keys:
        return 1.0
    if rh_pct <= rh_keys[0]:
        return _interp_1d(temp_c, trh_table[rh_keys[0]])
    if rh_pct >= rh_keys[-1]:
        return _interp_1d(temp_c, trh_table[rh_keys[-1]])

    for i in range(len(rh_keys) - 1):
        rh0, rh1 = rh_keys[i], rh_keys[i + 1]
        if rh0 <= rh_pct <= rh1:
            f0 = _interp_1d(temp_c, trh_table[rh0])
            f1 = _interp_1d(temp_c, trh_table[rh1])
            t = (rh_pct - rh0) / max(rh1 - rh0, 1e-12)
            return f0 + t * (f1 - f0)
    return _interp_1d(temp_c, trh_table[rh_keys[-1]])


@dataclass
class MosSensorSpec:
    """Spesifikasi lengkap satu model sensor MOS sesuai datasheet resminya."""
    model: str
    manufacturer: str
    datasheet_ref: str
    n_pins: int                       # 6 pin (MQ135/MQ-3B) atau 4 pin TO-5 (TGS2602/TGS2620)
    polarized: bool                   # False untuk MQ, True untuk Figaro TGS (Pin 3 +, Pin 2 -)
    pins: Dict[str, str]              # Pemetaan pin fisik sesuai diagram datasheet

    # Parameter listrik datasheet
    vh_nominal_v: float               # Tegangan pemanas nominal (5,0 V)
    vc_nominal_v: float               # Tegangan sirkuit nominal (5,0 V)
    rh_room_ohm: float                # Resistansi pemanas pada suhu ruang (Ohm)
    ph_typical_mw: float              # Daya pemanas tipikal (mW)
    ps_max_mw: float                  # Batas disipasi daya elemen sensor (15 mW untuk Figaro)
    rl_min_kohm: float                # Batas minimum RL (kOhm)

    # Definisi acuan R0 & kondisi uji standar
    r0_ref_kohm: float                # Nilai R0 nominal pada kondisi acuan datasheet
    r0_definition: str                # "clean_air" (MQ135/MQ-3B/TGS2602) atau "300ppm_ethanol" (TGS2620)
    air_ratio: float                  # Rs(udara bersih) / R0_ref (1,0 untuk MQ/TGS2602; 21,0 untuk TGS2620)
    std_temp_c: float                 # Suhu standar datasheet (20,0 C)
    std_rh_pct: float                 # RH standar datasheet (55% Winsen / 65% Figaro)

    # Kurva sensitivitas log-log & kurva koreksi T/RH dari grafik datasheet
    gas_curves: Dict[str, List[Tuple[float, float]]] = field(default_factory=dict)
    trh_table: Dict[float, List[Tuple[float, float]]] = field(default_factory=dict)

    # Dinamika respons & pemulihan (detik)
    tau_rise_s: float = 5.0
    tau_rec_fast_s: float = 7.0
    tau_rec_slow_s: float = 38.0
    rec_fast_fraction: float = 0.82
    noise_rel_std: float = 0.004      # Derau pengukuran relatif 0,4%


class BaseMosSensor:
    """
    Objek sensor gas MOS virtual yang berjalan langkah-demi-langkah (dt)
    dan dapat ditautkan ke rangkaian pembagi RL + ADS1115.
    """

    def __init__(
        self,
        spec: MosSensorSpec,
        r0_unit_scale: float = 1.0,
        seed: Optional[int] = None,
    ):
        self.spec = spec
        # Variasi unit fisik (tiap sensor dari pabrik memiliki toleransi R0)
        self.r0_ref_kohm = spec.r0_ref_kohm * r0_unit_scale
        self._rng = random.Random(seed)

        # Normalisasi titik standar T/RH agar tepat = 1,0 pada (std_temp_c, std_rh_pct)
        self._trh_std_norm = bilinear_trh_factor(spec.std_temp_c, spec.std_rh_pct, spec.trh_table)

        # Status internal konduktansi (mS = 1 / kOhm) dengan dua komponen untuk pemulihan realistis
        g_air = 1.0 / (self.r0_ref_kohm * self.spec.air_ratio)
        self._g_air_std = g_air
        self._g_fast = 0.0   # Tambahan konduktansi cepat di atas udara bersih
        self._g_slow = 0.0   # Tambahan konduktansi lambat (ekor desorpsi)
        self._rs_current_kohm = 1.0 / g_air
        self._heater_warmth = 1.0  # 1,0 = sudah preheat pada VH=5V; 0,0 = dingin/mati

    def trh_factor(self, temp_c: float, rh_pct: float) -> float:
        """Faktor koreksi suhu & kelembapan relatif terhadap kondisi uji standar datasheet."""
        raw = bilinear_trh_factor(temp_c, rh_pct, self.spec.trh_table)
        return raw / max(self._trh_std_norm, 1e-9)

    def steady_state_rs_kohm(
        self,
        gas_ppm: Dict[str, float],
        temp_c: Optional[float] = None,
        rh_pct: Optional[float] = None,
        vh_v: float = 5.0,
    ) -> float:
        """
        Menghitung resistansi tunak Rs (kOhm) pada komposisi gas (ppm), suhu, dan RH tertentu.
        """
        t_c = self.spec.std_temp_c if temp_c is None else temp_c
        rh = self.spec.std_rh_pct if rh_pct is None else rh_pct

        rs_air_std = self.r0_ref_kohm * self.spec.air_ratio
        if vh_v < 4.0:
            # Pemanas tidak mendapat daya cukup -> elemen SnO2 dingin, resistansi tinggi & tidak peka
            return rs_air_std * 8.0

        g_air = 1.0 / rs_air_std
        dg_total = 0.0
        for gas_name, ppm in gas_ppm.items():
            if ppm <= 0.0:
                continue
            key = gas_name.lower()
            if key not in self.spec.gas_curves:
                continue
            ratio = loglog_sensitivity_ratio(ppm, self.spec.gas_curves[key], self.spec.air_ratio)
            rs_g = self.r0_ref_kohm * ratio
            dg = (1.0 / max(rs_g, 1e-6)) - g_air
            if dg > 0.0:
                dg_total += dg

        rs_std = 1.0 / max(g_air + dg_total, 1e-9)
        return rs_std * self.trh_factor(t_c, rh)

    def reset_to_clean_air(self, temp_c: Optional[float] = None, rh_pct: Optional[float] = None):
        """Mengembalikan status internal sensor ke kondisi udara bersih stabil."""
        self._g_fast = 0.0
        self._g_slow = 0.0
        self._heater_warmth = 1.0
        self._rs_current_kohm = self.steady_state_rs_kohm({}, temp_c=temp_c, rh_pct=rh_pct)

    def step(
        self,
        dt_s: float,
        gas_ppm: Dict[str, float],
        temp_c: float,
        rh_pct: float,
        vh_v: float = 5.0,
    ) -> float:
        """
        Memajukan dinamika sensor selama dt_s detik (mengikuti respons naik & pulih 2-tahap).
        Mengembalikan Rs saat ini (kOhm).
        """
        # Status pemanas (jika kabel VH dicabut -> dingin)
        target_warm = 1.0 if vh_v >= 4.5 else 0.0
        self._heater_warmth += (target_warm - self._heater_warmth) * (1.0 - math.exp(-dt_s / 15.0))

        rs_air_now = (self.r0_ref_kohm * self.spec.air_ratio) * self.trh_factor(temp_c, rh_pct)
        if self._heater_warmth < 0.5:
            self._g_fast = 0.0
            self._g_slow = 0.0
            self._rs_current_kohm = rs_air_now * 8.0
            return self._rs_current_kohm

        rs_target = self.steady_state_rs_kohm(gas_ppm, temp_c=temp_c, rh_pct=rh_pct, vh_v=vh_v)
        g_air_now = 1.0 / max(rs_air_now, 1e-6)
        g_target = 1.0 / max(rs_target, 1e-6)
        dg_target = max(0.0, g_target - g_air_now)

        f_fast = self.spec.rec_fast_fraction
        f_slow = 1.0 - f_fast
        dg_fast_tgt = dg_target * f_fast
        dg_slow_tgt = dg_target * f_slow

        # Konstanta waktu naik (paparan) vs turun (pemulihan/bilas)
        tau_f = self.spec.tau_rise_s if dg_fast_tgt >= self._g_fast else self.spec.tau_rec_fast_s
        tau_s = self.spec.tau_rise_s * 1.6 if dg_slow_tgt >= self._g_slow else self.spec.tau_rec_slow_s

        self._g_fast += (dg_fast_tgt - self._g_fast) * (1.0 - math.exp(-dt_s / max(tau_f, 0.1)))
        self._g_slow += (dg_slow_tgt - self._g_slow) * (1.0 - math.exp(-dt_s / max(tau_s, 0.1)))

        g_now = max(1e-9, g_air_now + self._g_fast + self._g_slow)
        self._rs_current_kohm = 1.0 / g_now
        return self._rs_current_kohm

    def read_circuit(
        self,
        rl_kohm: float = 7.87,
        vc_v: float = 5.0,
        vh_v: float = 5.0,
        divider_r1_kohm: float = 15.0,
        divider_r2_kohm: float = 22.0,
        with_noise: bool = True,
        polarity_reversed: bool = False,
    ) -> Dict[str, float]:
        """
        Menghitung keluaran rangkaian pengukuran (V_RL, V_ADC, kode 16-bit ADS1115, dan daya Ps)
        sesuai Fig 2 / Basic Measuring Circuit dan pembagi tegangan 15k/22k.
        """
        rs = self._rs_current_kohm
        if with_noise and self.spec.noise_rel_std > 0.0:
            rs = max(0.05, rs * (1.0 + self._rng.gauss(0.0, self.spec.noise_rel_std)))

        # Cek polaritas terbalik pada sensor Figaro (TGS2602/TGS2620)
        if polarity_reversed and self.spec.polarized:
            return {
                "rs_kohm": rs,
                "rs_over_r0_ref": rs / self.r0_ref_kohm,
                "v_rl_v": 0.0,
                "v_adc_v": 0.0,
                "adc_raw_16bit": 0,
                "ps_mw": 0.0,
                "ps_safe": False,
                "heater_mw": 0.0,
                "fault": "POLARITAS_TERBALIK",
            }

        if vc_v <= 0.1:
            v_rl = 0.0
            ps_mw = 0.0
        else:
            v_rl = vc_v * rl_kohm / max(rs + rl_kohm, 1e-6)
            # Ps = (Vc - V_RL)^2 / Rs (dalam mW karena Rs dalam kOhm!)
            ps_mw = ((vc_v - v_rl) ** 2) / max(rs, 1e-6)

        div_ratio = divider_r2_kohm / (divider_r1_kohm + divider_r2_kohm)
        v_adc = v_rl * div_ratio
        # ADS1115 PGA +-4,096 V -> 1 LSB = 0,125 mV (15-bit positif = 32767)
        adc_raw = max(-32768, min(32767, int(round((v_adc / 4.096) * 32767.0))))
        heater_mw = self.spec.ph_typical_mw * ((vh_v / self.spec.vh_nominal_v) ** 2) if vh_v >= 1.0 else 0.0

        return {
            "rs_kohm": round(rs, 3),
            "rs_over_r0_ref": round(rs / self.r0_ref_kohm, 4),
            "v_rl_v": round(v_rl, 4),
            "v_adc_v": round(v_adc, 4),
            "adc_raw_16bit": adc_raw,
            "ps_mw": round(ps_mw, 3),
            "ps_safe": ps_mw <= self.spec.ps_max_mw,
            "heater_mw": round(heater_mw, 1),
            "fault": "" if vh_v >= 4.5 else "HEATER_MATI",
        }
