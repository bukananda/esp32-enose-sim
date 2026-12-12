#!/usr/bin/env python3
"""
mq3b.py - Model Sensor Gas Winsen MQ-3B berdasarkan Manual Resmi v1.5 (2018-04-01)
Sumber data:
  - Table 1 : VH=5.0V, Vc=5.0V, RH=29 Ohm +-3 Ohm, PH<=900 mW, rentang 25-500 ppm alkohol,
              S = R0(air)/Rs(125 ppm C2H5OH) >= 5, Vs = 2,5-4,0 V (@ 125 ppm), alpha <= 0,6 (R300/R50).
  - Fig 3   : Kurva sensitivitas log-log Rs/R0 vs 50-500 ppm (R0 = udara bersih) untuk C2H5OH, CO, H2.
  - Fig 4   : Kurva koreksi suhu & kelembapan Rs/Rso (-10..50 C pada 20%, 40%, 55%, 85% RH).
  - Fig 5   : Kurva V_RL pada RL=4,7 kOhm (50 ppm -> ~2,2 V; 125 ppm -> ~3,3 V; 500 ppm -> ~4,2 V).
  - Fig 6   : Kurva respons naik (~6 s) & pemulihan dua tahap (~8 s cepat + ~35 s ekor).
  - Fig 8   : Pinout 6-pin (Pin 2 & 5 = Heater H; Pin 1,3 = Elektroda A; Pin 4,6 = Elektroda B).
"""

import sys
from pathlib import Path
from typing import Optional

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from component.sensors.base_mos import BaseMosSensor, MosSensorSpec

MQ3B_SPEC = MosSensorSpec(
    model="MQ-3B",
    manufacturer="Zhengzhou Winsen Electronics Technology Co., Ltd",
    datasheet_ref="MQ-3B Manual Version 1.5 (2018-04-01)",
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
    ph_typical_mw=780.0,     # Maks datasheet <= 900 mW
    ps_max_mw=15.0,
    rl_min_kohm=2.0,
    r0_ref_kohm=38.0,        # Konsisten dengan Fig 5 (125 ppm -> ~3,1-3,4 V @ RL=4,7k) & Fig 6 (air -> ~0,55 V)
    r0_definition="clean_air",
    air_ratio=1.0,
    std_temp_c=20.0,
    std_rh_pct=55.0,
    # Titik digitalisasi langsung dari Fig 3 (Typical Sensitivity Curve, Rs/R0 vs ppm)
    gas_curves={
        "ethanol": [(50.0, 0.18), (125.0, 0.076), (300.0, 0.035), (500.0, 0.022)],
        "c2h5oh": [(50.0, 0.18), (125.0, 0.076), (300.0, 0.035), (500.0, 0.022)],
        "co": [(50.0, 0.92), (500.0, 0.72)],
        "h2": [(50.0, 0.85), (500.0, 0.66)],
        # Interferensi rendah terhadap VOC non-alkohol / NH3 (sesuai profil tahan interferensi hal. 3)
        "voc": [(50.0, 0.82), (500.0, 0.55)],
        "nh3": [(50.0, 0.94), (500.0, 0.82)],
    },
    # Titik digitalisasi langsung dari Fig 4 (Typical Temperature/Humidity Characteristics)
    trh_table={
        20.0: [(-10.0, 1.83), (10.0, 1.48), (20.0, 1.32), (30.0, 1.20), (50.0, 1.06)],
        40.0: [(-10.0, 1.71), (10.0, 1.30), (20.0, 1.13), (30.0, 1.00), (50.0, 0.87)],
        55.0: [(-10.0, 1.62), (10.0, 1.18), (20.0, 1.00), (30.0, 0.89), (50.0, 0.79)],
        85.0: [(-10.0, 1.56), (10.0, 1.08), (20.0, 0.91), (30.0, 0.80), (50.0, 0.72)],
    },
    # Dinamika dari Fig 6 (Response and Resume @ 125 ppm C2H5OH)
    tau_rise_s=5.5,
    tau_rec_fast_s=7.5,
    tau_rec_slow_s=36.0,
    rec_fast_fraction=0.83,
    noise_rel_std=0.004,
)


class MQ3BSensor(BaseMosSensor):
    """Objek sensor gas alkohol Winsen MQ-3B."""

    def __init__(self, r0_unit_scale: float = 1.0, seed: Optional[int] = 3):
        super().__init__(MQ3B_SPEC, r0_unit_scale=r0_unit_scale, seed=seed)


def _self_test():
    s = MQ3BSensor(seed=3)
    print(f"=== UJI SATUAN {s.spec.model} ({s.spec.datasheet_ref}) ===")
    print(f"R0 udara bersih (20 C, 55% RH) = {s.r0_ref_kohm:.1f} kOhm | Pin = {s.spec.n_pins} | PH = {s.spec.ph_typical_mw:.0f} mW\n")

    print("1) Verifikasi terhadap Fig 5 & Table 1 (Etanol @ 20 C, 55% RH, RL = 4,7 kOhm):")
    rs_50 = rs_125 = rs_300 = 0.0
    for ppm in [0, 50, 125, 300, 500]:
        rs = s.steady_state_rs_kohm({"ethanol": ppm}, temp_c=20.0, rh_pct=55.0)
        if ppm == 50: rs_50 = rs
        if ppm == 125: rs_125 = rs
        if ppm == 300: rs_300 = rs
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=4.7, with_noise=False)
        print(f"   EtOH {ppm:3d} ppm -> Rs/R0={c['rs_over_r0_ref']:.3f} | Rs={c['rs_kohm']:6.2f} kOhm | V_RL={c['v_rl_v']:.3f} V")
    print(f"   Cek Table 1: S = R0/Rs(125) = {s.r0_ref_kohm/rs_125:.2f} (>=5) | alpha = R300/R50 = {rs_300/rs_50:.3f} (<=0.6)")

    print("\n2) Respons Etanol pada ruang sensor e-nose (36 C, 55% RH, Rb = 7,87 kOhm + 15k/22k -> ADS1115):")
    for ppm in [0, 5, 15, 50, 125, 300]:
        rs = s.steady_state_rs_kohm({"ethanol": ppm}, temp_c=36.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=7.87, with_noise=False)
        print(
            f"   EtOH {ppm:3d} ppm -> Rs={c['rs_kohm']:6.2f} kOhm | V_RL={c['v_rl_v']:.3f} V | "
            f"V_ADC={c['v_adc_v']:.3f} V (raw={c['adc_raw_16bit']:5d}) | Ps={c['ps_mw']:.2f} mW"
        )


if __name__ == "__main__":
    _self_test()
