#!/usr/bin/env python3
"""
ds18b20.py - Model Sensor Suhu Digital 1-Wire DS18B20 (Analog Devices / Maxim)
Dipakai pada bus 1-Wire GPIO4 (pull-up 4,7 kOhm) untuk 3 probe:
  - probe_susu  : SS316L (target B200 #4: galat <= 0,5 C pada 10-40 C)
  - probe_pelat : probe permukaan pelat pemanas
  - probe_sel   : probe permukaan sel sensor

Spesifikasi datasheet:
  - Pinout (3 pin): VDD (3,3 V), DQ (1-Wire data), GND
  - Resolusi 12-bit: 0,0625 C / LSB (waktu konversi maks 750 ms)
  - Akurasi pabrik: +-0,5 C (-10..+85 C); dapat dikoreksi offset kalibrasi 1 titik/linear
  - Rentang ukur: -55..+125 C; nilai 85,0 C (power-on reset) atau -127,0 C (putus kabel)
"""

import random
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass
class DS18B20Spec:
    model: str = "DS18B20"
    manufacturer: str = "Analog Devices (Maxim Integrated)"
    datasheet_ref: str = "DS18B20 Programmable Resolution 1-Wire Digital Thermometer [17]"
    resolution_bits: int = 12
    lsb_c: float = 0.0625
    accuracy_c: float = 0.5
    t_min_c: float = -55.0
    t_max_c: float = 125.0
    conversion_time_ms: int = 750


class DS18B20Sensor:
    """Objek satu probe DS18B20 pada bus 1-Wire (GPIO4)."""

    def __init__(
        self,
        rom_id: str = "28-000001A2B3C4",
        role: str = "probe_susu",
        calibration_offset_c: float = 0.0,
        intrinsic_bias_c: float = 0.08,
        noise_std_c: float = 0.04,
        seed: Optional[int] = 1820,
    ):
        self.spec = DS18B20Spec()
        self.rom_id = rom_id
        self.role = role
        self.calibration_offset_c = calibration_offset_c
        self.intrinsic_bias_c = intrinsic_bias_c
        self.noise_std_c = noise_std_c
        self._rng = random.Random(seed)

    def read(
        self,
        true_temp_c: float,
        vdd_v: float = 3.3,
        bus_connected: bool = True,
        with_noise: bool = True,
    ) -> Dict[str, float]:
        """
        Membaca suhu 12-bit (terkuantisasi 0,0625 C/LSB) sesuai protokol 1-Wire DS18B20.
        Jika kabel DQ putus atau VDD mati -> mengembalikan -127,0 C dan valid=False.
        """
        if not bus_connected or vdd_v < 3.0:
            return {
                "rom_id": self.rom_id,
                "role": self.role,
                "raw_12bit": -2032,
                "temp_c": -127.0,
                "valid": False,
                "fault": "BUS_PUTUS" if not bus_connected else "VDD_MATI",
            }

        t_meas = true_temp_c + self.intrinsic_bias_c + self.calibration_offset_c
        if with_noise and self.noise_std_c > 0.0:
            t_meas += self._rng.gauss(0.0, self.noise_std_c)

        t_clamped = max(self.spec.t_min_c, min(self.spec.t_max_c, t_meas))
        raw_12bit = int(round(t_clamped / self.spec.lsb_c))
        temp_q = raw_12bit * self.spec.lsb_c

        return {
            "rom_id": self.rom_id,
            "role": self.role,
            "raw_12bit": raw_12bit,
            "temp_c": round(temp_q, 4),
            "valid": True,
            "fault": "",
        }


def _self_test():
    # Uji 5 titik kalibrasi B200 #4 (10, 18, 25, 32, 40 C)
    p = DS18B20Sensor(rom_id="28-00000A1B2C01", role="probe_susu", calibration_offset_c=-0.08, seed=42)
    print(f"=== UJI SATUAN {p.spec.model} ({p.role}, ROM={p.rom_id}) ===")
    max_err = 0.0
    for t_ref in [10.0, 18.0, 25.0, 32.0, 40.0]:
        r = p.read(t_ref, with_noise=True)
        err = abs(r["temp_c"] - t_ref)
        max_err = max(max_err, err)
        print(f"  Acuan {t_ref:5.1f} C -> baca={r['temp_c']:7.4f} C (raw={r['raw_12bit']:4d}) | |galat|={err:.4f} C (<=0,5 C)")
    disc = p.read(25.0, bus_connected=False)
    print(f"  Uji kabel putus -> temp={disc['temp_c']} C, valid={disc['valid']}, fault={disc['fault']}")
    print(f"  Galat maksimum = {max_err:.4f} C -> Lulus B200 #4: {max_err <= 0.5}")


if __name__ == "__main__":
    _self_test()
