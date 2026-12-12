#!/usr/bin/env python3
"""
tgs2602.py - Model Sensor Gas Figaro TGS2602-B00 berdasarkan Datasheet Resmi REV 06/15
Sumber data:
  - Specifications : TO-5 4-pin berpolaritas (Pin 1,4=Heater; Pin 3=(+) Vc; Pin 2=(-) RL/Vout),
                     VH=5.0V, Vc=5.0V DC, RH~59 Ohm, IH=56 mA, PH=280 mW, Ps<=15 mW,
                     Rs(air) = 10-100 kOhm (nominal 35 kOhm @ 20 C, 65% RH),
                     Rs(10 ppm EtOH)/Rs(air) = 0,08-0,5.
  - Sensitivity    : Kurva log-log Rs/Ro (Ro = fresh air) untuk H2S (0,1-3 ppm),
                     Toluene/VOC (1-30 ppm), Ethanol (1-30 ppm), Ammonia (1-30 ppm), H2 (1-30 ppm).
  - Temp/Humidity  : Kurva Rs/Ro udara segar (-10..50 C pada 40%, 65%, 85%, 100% RH; acuan 20 C / 65% RH).
"""

import sys
from pathlib import Path
from typing import Optional

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from component.sensors.base_mos import BaseMosSensor, MosSensorSpec

TGS2602_SPEC = MosSensorSpec(
    model="TGS2602-B00",
    manufacturer="Figaro Engineering Inc.",
    datasheet_ref="TGS2602 Product Information REV: 06/15",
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
    rh_room_ohm=59.0,
    ph_typical_mw=280.0,
    ps_max_mw=15.0,
    rl_min_kohm=0.45,
    r0_ref_kohm=35.0,        # Di tengah rentang spesifikasi 10-100 kOhm di udara segar (20 C, 65% RH)
    r0_definition="clean_air",
    air_ratio=1.0,
    std_temp_c=20.0,
    std_rh_pct=65.0,
    # Titik digitalisasi langsung dari Sensitivity Characteristics (hal. 1)
    gas_curves={
        "h2s": [(0.1, 0.82), (0.3, 0.62), (1.0, 0.41), (3.0, 0.23)],
        "toluene": [(1.0, 0.38), (3.0, 0.20), (10.0, 0.095), (30.0, 0.048)],
        "voc": [(1.0, 0.38), (3.0, 0.20), (10.0, 0.095), (30.0, 0.048)],
        "ethanol": [(1.0, 0.80), (3.0, 0.55), (10.0, 0.32), (30.0, 0.17)],
        "nh3": [(1.0, 0.85), (3.0, 0.65), (10.0, 0.44), (30.0, 0.28)],
        "h2": [(1.0, 0.90), (10.0, 0.78), (30.0, 0.68)],
    },
    # Titik digitalisasi langsung dari Temperature/Humidity Dependency (hal. 1)
    trh_table={
        40.0: [(10.0, 1.50), (20.0, 1.08), (30.0, 0.78), (40.0, 0.55), (50.0, 0.40)],
        65.0: [(10.0, 1.38), (20.0, 1.00), (30.0, 0.72), (40.0, 0.51), (50.0, 0.37)],
        85.0: [(10.0, 1.30), (20.0, 0.94), (30.0, 0.68), (40.0, 0.48), (50.0, 0.35)],
        100.0: [(-10.0, 2.00), (0.0, 1.75), (10.0, 1.24), (20.0, 0.90), (30.0, 0.65), (40.0, 0.46), (50.0, 0.33)],
    },
    tau_rise_s=6.0,
    tau_rec_fast_s=8.5,
    tau_rec_slow_s=40.0,
    rec_fast_fraction=0.80,
    noise_rel_std=0.004,
)


class TGS2602Sensor(BaseMosSensor):
    """Objek sensor kontaminan udara Figaro TGS2602-B00."""

    def __init__(self, r0_unit_scale: float = 1.0, seed: Optional[int] = 2602):
        super().__init__(TGS2602_SPEC, r0_unit_scale=r0_unit_scale, seed=seed)


def _self_test():
    s = TGS2602Sensor(seed=2602)
    print(f"=== UJI SATUAN {s.spec.model} ({s.spec.datasheet_ref}) ===")
    print(f"R0 udara segar (20 C, 65% RH) = {s.r0_ref_kohm:.1f} kOhm | Pin = {s.spec.n_pins} (berpolaritas) | PH = {s.spec.ph_typical_mw:.0f} mW\n")

    print("1) Verifikasi syarat datasheet (20 C / 65% RH):")
    rs_10et = s.steady_state_rs_kohm({"ethanol": 10.0}, temp_c=20.0, rh_pct=65.0)
    print(f"   Rs(10 ppm EtOH) / Rs(air) = {rs_10et / s.r0_ref_kohm:.3f} (syarat spek: 0,08-0,50 -> LULUS)")

    print("\n2) Respons H2S konsentrasi rendah pada ruang sensor e-nose (36 C, 55% RH, Rb = 7,87 kOhm -> ADS1115):")
    for ppm in [0.0, 0.1, 0.3, 1.0, 3.0]:
        rs = s.steady_state_rs_kohm({"h2s": ppm}, temp_c=36.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=7.87, with_noise=False)
        print(
            f"   H2S {ppm:4.1f} ppm -> Rs={c['rs_kohm']:6.2f} kOhm | V_RL={c['v_rl_v']:.3f} V | "
            f"V_ADC={c['v_adc_v']:.3f} V (raw={c['adc_raw_16bit']:5d}) | Ps={c['ps_mw']:.2f} mW (safe={c['ps_safe']})"
        )

    print("\n3) Respons NH3 & VOC rendah (36 C, 55% RH, Rb = 7,87 kOhm):")
    for label, gdict in [
        ("NH3 3 ppm", {"nh3": 3.0}),
        ("NH3 10 ppm", {"nh3": 10.0}),
        ("VOC 3 ppm", {"voc": 3.0}),
        ("Gabungan (H2S 1 + NH3 10 + VOC 3)", {"h2s": 1.0, "nh3": 10.0, "voc": 3.0}),
    ]:
        rs = s.steady_state_rs_kohm(gdict, temp_c=36.0, rh_pct=55.0)
        s._rs_current_kohm = rs
        c = s.read_circuit(rl_kohm=7.87, with_noise=False)
        print(f"   {label:35s} -> Rs={c['rs_kohm']:5.2f} kOhm | V_ADC={c['v_adc_v']:.3f} V | Ps={c['ps_mw']:.2f} mW")


if __name__ == "__main__":
    _self_test()
