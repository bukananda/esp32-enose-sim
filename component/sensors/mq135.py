#!/usr/bin/env python3
"""
mq135.py - Model Sensor Gas Winsen MQ135 berdasarkan Manual Resmi v1.4 (2015-03-10)
Sumber data:
  - Table 1 : VH=5.0V, Vc=5.0V, RH=29 Ohm +-3 Ohm, PH<=950 mW, kondisi uji 20 C / 55% RH.
  - Fig 3   : Kurva sensitivitas log-log Rs/R0 vs ppm (R0 = udara bersih) untuk NH3, Toluene/VOC, H2.
  - Fig 4   : Kurva koreksi suhu & kelembapan Rs/Rso (-10..50 C pada 30%, 60%, 85% RH).
  - Fig 5   : Kurva V_RL pada RL=4,7 kOhm (verifikasi R0 udara bersih ~ 44 kOhm).
  - Fig 6   : Kurva respons naik (~4 s) & pemulihan dua tahap (~8 s cepat + ~35 s ekor).
  - Fig 8   : Pinout 6-pin (Pin 2 & 5 = Heater H; Pin 1,3 = Elektroda A; Pin 4,6 = Elektroda B).
"""

import sys
from pathlib import Path
from typing import Optional

# Izinkan eksekusi langsung via `python3 component/sensors/mq135.py`
if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from component.sensors.base_mos import BaseMosSensor, MosSensorSpec

MQ135_SPEC = MosSensorSpec(
    model="MQ135",
    manufacturer="Zhengzhou Winsen Electronics Technology Co., Ltd",
    datasheet_ref="MQ135 Manual Version 1.4 (2015-03-10)",
    n_pins=6,
    polarized=False,
    pins={
        "1": "A1 (Elektroda A, terhubung internal ke pin 3)",
        "2": "H1 (Pemanas, 5.0 V)",
        "3": "A2 (Elektroda A, terhubung internal ke pin 1)",
        "4": "B1 (Elektroda B, terhubung internal ke pin 6)",
        "5": "H2 (Pemanas, GND)",
        "6": "B2 (Elektroda B, terhubung internal ke pin 4)",
    },
    vh_nominal_v=5.0,
    vc_nominal_v=5.0,
    rh_room_ohm=29.0,
    ph_typical_mw=800.0,     # Maks datasheet <= 950 mW; ~800 mW pada suhu kerja panas
    ps_max_mw=15.0,
    rl_min_kohm=2.0,
    r0_ref_kohm=44.0,        # Konsisten dengan Fig 5 (400 ppm H2, RL=4,7k -> VRL~2,55V) & Fig 6 (air -> VRL~0,48V)
    r0_definition="clean_air",
    air_ratio=1.0,
    std_temp_c=20.0,
    std_rh_pct=55.0,
    # Titik digitalisasi langsung dari Fig 3 (Typical Sensitivity Curve, Rs/R0 vs ppm)
    gas_curves={
        "nh3": [(10.0, 0.72), (30.0, 0.44), (100.0, 0.25), (300.0, 0.155), (1000.0, 0.095)],
        "toluene": [(10.0, 0.76), (30.0, 0.50), (100.0, 0.30), (300.0, 0.19), (1000.0, 0.12)],
        "voc": [(10.0, 0.76), (30.0, 0.50), (100.0, 0.30), (300.0, 0.19), (1000.0, 0.12)],
        "h2": [(10.0, 0.62), (30.0, 0.36), (100.0, 0.20), (400.0, 0.112), (1000.0, 0.072)],
        # Sensitivitas silang terhadap etanol & H2S (disebut sulfida & gas organik pada profil hal. 3)
        "ethanol": [(10.0, 0.78), (100.0, 0.34), (1000.0, 0.14)],
        "h2s": [(1.0, 0.88), (10.0, 0.60), (100.0, 0.24)],
    },
    # Titik digitalisasi langsung dari Fig 4 (Typical Temperature/Humidity Characteristics)
    trh_table={
        30.0: [(-10.0, 1.70), (0.0, 1.58), (10.0, 1.42), (20.0, 1.24), (30.0, 1.12), (40.0, 1.01), (50.0, 0.87)],
        60.0: [(-10.0, 1.45), (0.0, 1.33), (10.0, 1.21), (20.0, 1.06), (30.0, 0.98), (40.0, 0.88), (50.0, 0.76)],
        85.0: [(-10.0, 1.26), (0.0, 1.16), (10.0, 1.05), (20.0, 0.92), (30.0, 0.85), (40.0, 0.75), (50.0, 0.64)],
    },
    # Dinamika dari Fig 6 (Response and Resume)
    tau_rise_s=4.0,
    tau_rec_fast_s=6.5,
    tau_rec_slow_s=35.0,
    rec_fast_fraction=0.84,
    noise_rel_std=0.004,
)


class MQ135Sensor(BaseMosSensor):
    """Objek sensor gas Winsen MQ135."""

    def __init__(self, r0_unit_scale: float = 1.0, seed: Optional[int] = 135):
        super().__init__(MQ135_SPEC, r0_unit_scale=r0_unit_scale, seed=seed)


def _self_test():
    s = MQ135Sensor(seed=135)
    print(f"=== UJI SATUAN {s.spec.model} ({s.spec.datasheet_ref}) ===")
    print(f"R0 udara bersih (20 C, 55% RH) = {s.r0_ref_kohm:.1f} kOhm | Pin = {s.spec.n_pins} | PH = {s.spec.ph_typical_mw:.0f} mW\n")

    print("1) Verifikasi terhadap Fig 5 & Table 1 (H2 @ 20 C, 55% RH, RL = 4,7 kOhm):")
    for ppm in [0, 10, 100, 400, 1000]:
        rs = s.steady_state_rs_kohm({"h2": ppm}, temp_c=20.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=4.7, with_noise=False)
        print(f"   H2 {ppm:4d} ppm -> Rs/R0={c['rs_over_r0_ref']:.3f} | Rs={c['rs_kohm']:6.2f} kOhm | V_RL={c['v_rl_v']:.3f} V")

    print("\n2) Respons NH3 pada kondisi ruang sensor e-nose (36 C, 55% RH, Rb = 7,87 kOhm + 15k/22k -> ADS1115):")
    for ppm in [0, 5, 10, 30, 100, 300]:
        rs = s.steady_state_rs_kohm({"nh3": ppm}, temp_c=36.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=7.87, with_noise=False)
        print(
            f"   NH3 {ppm:3d} ppm -> Rs={c['rs_kohm']:6.2f} kOhm | V_RL={c['v_rl_v']:.3f} V | "
            f"V_ADC={c['v_adc_v']:.3f} V (raw={c['adc_raw_16bit']:5d}) | Ps={c['ps_mw']:.2f} mW"
        )

    print("\n3) Verifikasi kurva suhu/RH (Fig 4, faktor relatif terhadap 20 C / 55% RH):")
    for rh in [30.0, 60.0, 85.0]:
        vals = "  ".join(f"{t:3.0f}C:{s.trh_factor(t, rh):.2f}" for t in [-10, 0, 20, 36, 50])
        print(f"   RH {rh:4.0f}% -> {vals}")


if __name__ == "__main__":
    _self_test()
