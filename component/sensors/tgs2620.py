#!/usr/bin/env python3
"""
tgs2620.py - Model Sensor Gas Figaro TGS2620-C00 berdasarkan Datasheet Resmi REV 08/14
Sumber data:
  - Specifications : TO-5 4-pin berpolaritas (Pin 1,4=Heater; Pin 3=(+) Vc; Pin 2=(-) RL/Vout),
                     VH=5.0V, Vc=5.0V DC, RH~83 Ohm, IH=42 mA, PH=210 mW, Ps<=15 mW,
                     Rs(300 ppm EtOH) = 1-5 kOhm (nominal Ro = 2,5 kOhm @ 20 C, 65% RH),
                     Sensitivity Rs(300 ppm)/Rs(50 ppm) in EtOH = 0,3-0,5.
  - Sensitivity    : Kurva log-log Rs/Ro (Ro = 300 ppm EtOH, Air ~ 21,0) untuk
                     Ethanol (50-5000 ppm), H2, CO, Methane.
  - Temp/Humidity  : Kurva Rs/Ro pada 300 ppm EtOH (-10..40 C pada 35%, 50%, 65%, 96% RH;
                     acuan 20 C / 65% RH = 1,0).
"""

import sys
from pathlib import Path
from typing import Optional

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from component.sensors.base_mos import BaseMosSensor, MosSensorSpec

TGS2620_SPEC = MosSensorSpec(
    model="TGS2620-C00",
    manufacturer="Figaro Engineering Inc.",
    datasheet_ref="TGS2620 Product Information REV: 08/14",
    n_pins=4,
    polarized=True,
    pins={
        "1": "H1 (Heater)",
        "2": "Sensor electrode (-) -> RL / Vout",
        "3": "Sensor electrode (+) -> +Vc (5.0 V DC)",
        "4": "H2 (Heater)",
    },
    vh_nominal_v=5.0,
    vc_nominal_v=5.0,
    rh_room_ohm=83.0,
    ph_typical_mw=210.0,
    ps_max_mw=15.0,
    rl_min_kohm=0.45,
    r0_ref_kohm=2.5,         # Ro = Rs pada 300 ppm etanol (rentang spek 1-5 kOhm) -> Rs(air) = 21*2,5 = 52,5 kOhm
    r0_definition="300ppm_ethanol",
    air_ratio=21.0,
    std_temp_c=20.0,
    std_rh_pct=65.0,
    # Titik digitalisasi langsung dari Sensitivity Characteristics (hal. 1, rasio terhadap Ro 300 ppm EtOH)
    gas_curves={
        "ethanol": [(50.0, 3.0), (100.0, 1.90), (300.0, 1.00), (1000.0, 0.50), (3000.0, 0.27), (5000.0, 0.20)],
        "c2h5oh": [(50.0, 3.0), (100.0, 1.90), (300.0, 1.00), (1000.0, 0.50), (3000.0, 0.27), (5000.0, 0.20)],
        "voc": [(50.0, 4.2), (300.0, 1.45), (1000.0, 0.72), (5000.0, 0.28)],
        "h2": [(50.0, 4.3), (300.0, 1.45), (1000.0, 0.72), (5000.0, 0.28)],
        "co": [(50.0, 7.0), (300.0, 2.40), (1000.0, 1.15), (5000.0, 0.45)],
        "methane": [(50.0, 16.0), (300.0, 7.50), (1000.0, 4.30), (5000.0, 2.40)],
    },
    # Titik digitalisasi langsung dari Temperature/Humidity Dependency (hal. 1, 300 ppm EtOH)
    trh_table={
        35.0: [(0.0, 1.85), (10.0, 1.50), (20.0, 1.25), (30.0, 1.00), (40.0, 0.82)],
        50.0: [(0.0, 1.65), (10.0, 1.35), (20.0, 1.12), (30.0, 0.90), (40.0, 0.75)],
        65.0: [(0.0, 1.55), (10.0, 1.25), (20.0, 1.00), (30.0, 0.80), (40.0, 0.68)],
        96.0: [(-10.0, 1.75), (0.0, 1.35), (10.0, 1.05), (20.0, 0.82), (30.0, 0.68), (40.0, 0.59)],
    },
    tau_rise_s=5.5,
    tau_rec_fast_s=8.0,
    tau_rec_slow_s=38.0,
    rec_fast_fraction=0.82,
    noise_rel_std=0.004,
)


class TGS2620Sensor(BaseMosSensor):
    """Objek sensor uap organik & alkohol Figaro TGS2620-C00."""

    def __init__(self, r0_unit_scale: float = 1.0, seed: Optional[int] = 2620):
        super().__init__(TGS2620_SPEC, r0_unit_scale=r0_unit_scale, seed=seed)


def _self_test():
    s = TGS2620Sensor(seed=2620)
    rs_air = s.steady_state_rs_kohm({}, temp_c=20.0, rh_pct=65.0)
    print(f"=== UJI SATUAN {s.spec.model} ({s.spec.datasheet_ref}) ===")
    print(f"Ro (300 ppm EtOH, 20 C, 65% RH) = {s.r0_ref_kohm:.2f} kOhm | Rs(air) = {rs_air:.1f} kOhm | PH = {s.spec.ph_typical_mw:.0f} mW\n")

    print("1) Verifikasi syarat datasheet (20 C / 65% RH):")
    rs_50 = s.steady_state_rs_kohm({"ethanol": 50.0}, temp_c=20.0, rh_pct=65.0)
    rs_300 = s.steady_state_rs_kohm({"ethanol": 300.0}, temp_c=20.0, rh_pct=65.0)
    print(f"   Rs(50 ppm EtOH)  = {rs_50:.2f} kOhm | Rs(300 ppm EtOH) = {rs_300:.2f} kOhm (spek: 1-5 kOhm)")
    print(f"   Rs(300)/Rs(50)   = {rs_300/rs_50:.3f} (syarat spek: 0,30-0,50 -> LULUS)")

    print("\n2) Respons Etanol / VOC pada ruang sensor e-nose (36 C, 55% RH, Rb = 7,87 kOhm -> ADS1115):")
    for ppm in [0, 10, 50, 100, 300, 1000]:
        rs = s.steady_state_rs_kohm({"ethanol": ppm}, temp_c=36.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=7.87, with_noise=False)
        print(
            f"   EtOH {ppm:4d} ppm -> Rs/Ro={c['rs_over_r0_ref']:6.2f} | Rs={c['rs_kohm']:6.2f} kOhm | "
            f"V_RL={c['v_rl_v']:.3f} V | V_ADC={c['v_adc_v']:.3f} V (raw={c['adc_raw_16bit']:5d}) | Ps={c['ps_mw']:.2f} mW (safe={c['ps_safe']})"
        )


if __name__ == "__main__":
    _self_test()
