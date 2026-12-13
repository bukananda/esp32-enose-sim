#!/usr/bin/env python3
"""
dataset_generator.py - Generator Dataset Sintetis 4 Sensor Bau dengan 5 Tahap Noise Realistis

Menyediakan pipeline augmentasi fisika modular yang dipakai bersama oleh `train_model.py`
dan `export_tflite_keras.py`. Kelima tahap noise dapat diaktifkan/dimatikan secara independen
(misalnya untuk ablation study) atau dipilih lewat preset (`clean`, `realistic`, `heavy`):

  1. sample_gas_with_overlap()       - Distribusi log-normal beririsan pada zona perbatasan kelas
  2. inject_cross_interference()     - Lonjakan gas pengganggu independen (amonia/etanol/VOC)
  3. apply_transient_response()      - Respons transien sensor belum 100% steady-state (65%-100%)
  4. apply_r0_drift()                - Drift penuaan & toleransi unit R0 (+-10% s.d. +-15%)
  5. apply_electrical_and_env_noise()- Ripple catu 5V, noise tegangan ADC (+-10..20 mV) + kuantisasi
                                       16-bit ADS1115, serta jitter pembacaan SHT31 (suhu & RH)
"""

import math
import os
import random
import sys
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(os.path.dirname(THIS_DIR))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from component.sensors.mq135 import MQ135Sensor
from component.sensors.mq3b import MQ3BSensor
from component.sensors.tgs2602 import TGS2602Sensor
from component.sensors.tgs2620 import TGS2620Sensor
from engine.ml_runner import DEFAULT_CLASSES, DEFAULT_FEATURE_ORDER_10, build_feature_map
from engine.plant_physics import MILK_GAS_PROFILES

CLASS_KEYS = ["bersih", "baik", "marjinal", "buruk"]
GAS_KEYS = ("nh3", "h2s", "ethanol", "toluene", "voc")
FEATURE_NAMES = list(DEFAULT_FEATURE_ORDER_10)

# Parameter rangkaian fisik aktual (sama persis dengan ml_4sensor_test.ino)
VC_NOMINAL_V = 5.0
RL_KOHM = 7.87
DIVIDER_GAIN = 22.0 / 37.0
ADS1115_LSB_V = 4.096 / 32768.0
R0_NOMINAL = (44.0, 38.0, 35.0, 52.5)


@dataclass
class NoiseConfig:
    """Konfigurasi modular 5 tahap noise untuk pembangkitan dataset e-nose 4 sensor MOS."""

    name: str = "realistic"

    # 1) Zona perbatasan (boundary overlap log-normal)
    enable_overlap: bool = True
    log_sigma_global: float = 0.34   # Sebaran biologis global antar sampel
    log_sigma_gas: float = 0.22      # Variasi independen per senyawa gas

    # 2) Gas pengganggu independen (cross-interference)
    enable_interference: bool = True
    interference_prob: float = 0.22  # Peluang munculnya gas pengganggu tunggal

    # 3) Respons transien (belum 100% steady-state)
    enable_transient: bool = True
    transient_prob: float = 0.35
    transient_min_frac: float = 0.65

    # 4) Drift & toleransi unit R0 (+-10% - 15%)
    enable_r0_drift: bool = True
    r0_drift_std: float = 0.11       # 1-sigma = 11% (95% rentang ~ +-22%)

    # 5) Noise listrik (ADC/ripple catu 5V) & lingkungan (SHT31)
    enable_elec_env_noise: bool = True
    v_adc_noise_mv: float = 14.0     # Noise aditif RMS pada input ADC (mV)
    v_supply_ripple_std: float = 0.015  # Ripple catu 5V (1.5% ~ +-75 mV)
    sht_temp_noise_c: float = 0.60   # Jitter pembacaan suhu SHT31 (C)
    sht_rh_noise_pct: float = 2.50   # Jitter pembacaan kelembapan SHT31 (% RH)


NOISE_PRESETS: Dict[str, NoiseConfig] = {
    "clean": NoiseConfig(
        name="clean",
        enable_overlap=False,
        enable_interference=False,
        enable_transient=False,
        enable_r0_drift=False,
        enable_elec_env_noise=False,
    ),
    "realistic": NoiseConfig(
        name="realistic",
        enable_overlap=True,
        log_sigma_global=0.34,
        log_sigma_gas=0.22,
        enable_interference=True,
        interference_prob=0.22,
        enable_transient=True,
        transient_prob=0.35,
        transient_min_frac=0.65,
        enable_r0_drift=True,
        r0_drift_std=0.11,
        enable_elec_env_noise=True,
        v_adc_noise_mv=14.0,
        v_supply_ripple_std=0.015,
        sht_temp_noise_c=0.60,
        sht_rh_noise_pct=2.50,
    ),
    "heavy": NoiseConfig(
        name="heavy",
        enable_overlap=True,
        log_sigma_global=0.46,
        log_sigma_gas=0.28,
        enable_interference=True,
        interference_prob=0.32,
        enable_transient=True,
        transient_prob=0.45,
        transient_min_frac=0.55,
        enable_r0_drift=True,
        r0_drift_std=0.15,
        enable_elec_env_noise=True,
        v_adc_noise_mv=20.0,
        v_supply_ripple_std=0.025,
        sht_temp_noise_c=0.90,
        sht_rh_noise_pct=3.50,
    ),
}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


# ==============================================================================
# 5 Fungsi Tahap Noise Modular
# ==============================================================================
def sample_gas_with_overlap(ckey: str, rng: random.Random, cfg: NoiseConfig) -> Dict[str, float]:
    """Tahap 1: Membangkitkan konsentrasi gas dengan distribusi log-normal & zona perbatasan."""
    base = MILK_GAS_PROFILES[ckey]
    if ckey == "bersih":
        if not cfg.enable_overlap:
            return {
                "nh3": rng.uniform(0.0, 0.25),
                "h2s": rng.uniform(0.0, 0.008),
                "ethanol": rng.uniform(0.0, 1.2),
                "toluene": rng.uniform(0.0, 0.10),
                "voc": rng.uniform(0.0, 0.25),
            }
        # Udara bersih lapangan tetap punya jejak bau latar sangat tipis (log-uniform/exponential)
        return {
            "nh3": max(0.0, rng.expovariate(1.0 / 0.18)),
            "h2s": max(0.0, rng.expovariate(1.0 / 0.007)),
            "ethanol": max(0.0, rng.expovariate(1.0 / 1.1)),
            "toluene": max(0.0, rng.expovariate(1.0 / 0.08)),
            "voc": max(0.0, rng.expovariate(1.0 / 0.22)),
        }

    if not cfg.enable_overlap:
        g_scale = rng.uniform(0.75, 1.28)
        return {k: max(0.0, base[k] * g_scale * rng.uniform(0.85, 1.18)) for k in GAS_KEYS}

    # Log-normal global + variasi independen per senyawa -> menciptakan overlap halus antar kelas
    g_global = math.exp(_clamp(rng.gauss(0.0, cfg.log_sigma_global), -1.05, 1.05))
    gas: Dict[str, float] = {}
    for k in GAS_KEYS:
        g_ind = math.exp(_clamp(rng.gauss(0.0, cfg.log_sigma_gas), -0.75, 0.75))
        gas[k] = max(0.0, base[k] * g_global * g_ind)
    return gas


def inject_cross_interference(
    gas: Dict[str, float], ckey: str, rng: random.Random, cfg: NoiseConfig
) -> Dict[str, float]:
    """Tahap 2: Menyuntikkan lonjakan 1 gas pengganggu acak (amonia kandang / alkohol / VOC)."""
    if not cfg.enable_interference or rng.random() > cfg.interference_prob:
        return gas

    out = dict(gas)
    # Pilih 1 senyawa pengganggu independen agar model belajar mengandalkan kombinasi 4 sensor
    choice = rng.choice(("nh3", "ethanol", "toluene", "voc"))
    scale = 0.30 if ckey == "bersih" else (0.75 if ckey == "baik" else 1.25)
    if choice == "nh3":
        out["nh3"] += rng.uniform(0.4, 2.8) * scale
    elif choice == "ethanol":
        out["ethanol"] += rng.uniform(2.0, 14.0) * scale
    elif choice == "toluene":
        out["toluene"] += rng.uniform(0.3, 2.2) * scale
    else:
        out["voc"] += rng.uniform(0.4, 2.6) * scale
    return out


def apply_transient_response(
    rs_ss_list: List[float],
    rs_air_list: List[float],
    rng: random.Random,
    cfg: NoiseConfig,
) -> List[float]:
    """
    Tahap 3: Simulasi kondisi transien (belum 100% steady-state) pada ruang konduktansi G = 1/Rs,
    konsisten dengan dinamika eksponensial fisik sensor MOS (`BaseMosSensor`).
    """
    if not cfg.enable_transient or rng.random() > cfg.transient_prob:
        return list(rs_ss_list)

    # Fraksi pencapaian respons transien (global + sedikit variasi tau antar sensor)
    base_frac = rng.uniform(cfg.transient_min_frac, 0.98)
    out: List[float] = []
    for rs_ss, rs_air in zip(rs_ss_list, rs_air_list):
        f_i = _clamp(base_frac * rng.uniform(0.92, 1.06), cfg.transient_min_frac, 1.0)
        g_air = 1.0 / max(0.05, rs_air)
        g_ss = 1.0 / max(0.05, rs_ss)
        g_cur = g_air + f_i * (g_ss - g_air)
        out.append(1.0 / max(1e-4, g_cur))
    return out


def apply_r0_drift(rs_list: List[float], rng: random.Random, cfg: NoiseConfig) -> List[float]:
    """Tahap 4: Pergeseran R0 (aging/drift & toleransi manufaktur antar unit sensor +-10..15%)."""
    if not cfg.enable_r0_drift:
        return [max(0.05, r * rng.gauss(1.0, 0.01)) for r in rs_list]

    out: List[float] = []
    for r in rs_list:
        drift_mult = _clamp(rng.gauss(1.0, cfg.r0_drift_std), 0.72, 1.32)
        out.append(max(0.05, r * drift_mult))
    return out


def apply_electrical_and_env_noise(
    rs_list: List[float],
    temp_c: float,
    rh_pct: float,
    rng: random.Random,
    cfg: NoiseConfig,
) -> Tuple[List[float], List[float], float, float]:
    """
    Tahap 5: Melewatkan Rs ke rangkaian pembagi 7,87 kOhm + 15k/22k -> ADS1115 16-bit,
    menambahkan ripple catu 5V + noise tegangan ADC (+-10..20 mV) + jitter SHT31,
    lalu mengembalikan (rs_terukur, v_adc_terukur, t_terukur, rh_terukur).
    """
    if not cfg.enable_elec_env_noise:
        v_adcs: List[float] = []
        for r in rs_list:
            v_rl = VC_NOMINAL_V * RL_KOHM / (r + RL_KOHM)
            v_adcs.append(v_rl * DIVIDER_GAIN)
        return (list(rs_list), v_adcs, temp_c, rh_pct)

    vc_actual = VC_NOMINAL_V * _clamp(rng.gauss(1.0, cfg.v_supply_ripple_std), 0.94, 1.06)
    noise_v = cfg.v_adc_noise_mv / 1000.0
    rs_meas: List[float] = []
    v_meas: List[float] = []

    for r in rs_list:
        v_rl_true = vc_actual * RL_KOHM / (r + RL_KOHM)
        v_adc_true = v_rl_true * DIVIDER_GAIN
        v_adc_noisy = v_adc_true + rng.gauss(0.0, noise_v)
        # Kuantisasi 16-bit ADS1115 (PGA +-4.096 V)
        raw_code = int(round(_clamp(v_adc_noisy, 0.015, 4.095) / ADS1115_LSB_V))
        v_adc_q = max(0.015, raw_code * ADS1115_LSB_V)
        v_meas.append(v_adc_q)

        # Inversi ulang seperti yang dilakukan firmware ml_4sensor_test.ino
        v_rl_est = _clamp(v_adc_q / DIVIDER_GAIN, 0.02, VC_NOMINAL_V - 0.02)
        rs_est = RL_KOHM * (VC_NOMINAL_V - v_rl_est) / v_rl_est
        rs_meas.append(max(0.05, rs_est))

    t_meas = _clamp(temp_c + rng.gauss(0.0, cfg.sht_temp_noise_c), -5.0, 60.0)
    rh_meas = _clamp(rh_pct + rng.gauss(0.0, cfg.sht_rh_noise_pct), 10.0, 99.0)
    return (rs_meas, v_meas, t_meas, rh_meas)


# ==============================================================================
# Generator Dataset Utama
# ==============================================================================
def generate_dataset(
    samples_per_class: int = 600,
    seed: int = 2026,
    noise_cfg: Optional[NoiseConfig] = None,
) -> Tuple[List[List[float]], List[int], Dict[str, Any]]:
    """
    Membangkitkan dataset `(X, y, summary)` dari fisika 4 sensor MOS + 5 tahap noise modular.
    """
    cfg = noise_cfg if noise_cfg is not None else NOISE_PRESETS["realistic"]
    rng = random.Random(seed)
    sensors = (
        MQ135Sensor(seed=seed + 1),
        MQ3BSensor(seed=seed + 2),
        TGS2602Sensor(seed=seed + 3),
        TGS2620Sensor(seed=seed + 4),
    )

    X: List[List[float]] = []
    y: List[int] = []

    for cid, ckey in enumerate(CLASS_KEYS):
        for _ in range(samples_per_class):
            # Rentang kondisi suhu & RH nyata (Bandung 18-28 C / 65-92% RH & ruang sel 30-42 C / 40-75% RH)
            temp_c = rng.uniform(18.0, 42.0)
            rh_pct = rng.uniform(40.0, 92.0)

            # Tahap 1 & 2: Gas dengan boundary overlap + cross-interference
            gas = sample_gas_with_overlap(ckey, rng, cfg)
            gas = inject_cross_interference(gas, ckey, rng, cfg)

            # Hitung Rs steady-state & Rs udara bersih pada (temp_c, rh_pct)
            rs_ss = [s.steady_state_rs_kohm(gas, temp_c=temp_c, rh_pct=rh_pct) for s in sensors]
            rs_air = [s.steady_state_rs_kohm({}, temp_c=temp_c, rh_pct=rh_pct) for s in sensors]

            # Tahap 3: Respons transien (65%-100%)
            rs_cur = apply_transient_response(rs_ss, rs_air, rng, cfg)

            # Tahap 4: Drift & toleransi unit R0 (+-10..15%)
            rs_cur = apply_r0_drift(rs_cur, rng, cfg)

            # Tahap 5: Noise rangkaian listrik (ripple 5V, ADC +-14mV, kuantisasi) & jitter SHT31
            rs_meas, v_adc_meas, t_meas, rh_meas = apply_electrical_and_env_noise(
                rs_cur, temp_c, rh_pct, rng, cfg
            )

            fmap = build_feature_map({
                "rs_kohm": rs_meas,
                "r0_kohm": list(R0_NOMINAL),
                "v_adc": v_adc_meas,
                "t_cell_c": t_meas,
                "rh_cell_pct": rh_meas,
            })
            X.append([fmap[fn] for fn in FEATURE_NAMES])
            y.append(cid)

    summary = {
        "noise_profile": cfg.name,
        "noise_config": asdict(cfg),
        "samples_per_class": samples_per_class,
        "total_samples": len(y),
        "classes": list(DEFAULT_CLASSES),
        "feature_names": list(FEATURE_NAMES),
    }
    return X, y, summary


if __name__ == "__main__":
    for pname in ("clean", "realistic", "heavy"):
        X_s, y_s, info = generate_dataset(samples_per_class=50, seed=2026, noise_cfg=NOISE_PRESETS[pname])
        print(f"Preset '{pname:9s}': {info['total_samples']} sampel, {len(X_s[0])} fitur -> contoh[0]={[round(v, 3) for v in X_s[0][:4]]}")
