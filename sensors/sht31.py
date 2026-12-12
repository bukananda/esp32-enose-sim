#!/usr/bin/env python3
"""
sht31.py - Model Sensor Suhu & Kelembapan Digital I2C SHT31 (Sensirion / DFRobot SEN0331)
Dipakai pada bus I2C sebanyak 2 unit:
  - 0x44 : ruang headspace di atas cawan susu
  - 0x45 : ruang sel sensor (untuk pemantauan titik embun & kovariat ML)

Spesifikasi datasheet SHT31-DIS:
  - Pinout (4 pin): VCC (3,3 V), GND, SDA, SCL (+ pin ADDR untuk pilih 0x44 / 0x45)
  - Resolusi 16-bit:
      T (C)  = -45 + 175 * raw_T / 65535
      RH (%) = 100 * raw_RH / 65535
  - Akurasi tipikal: +-0,2 C (suhu), +-2,0% RH (kelembapan)
"""

import math
import random
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass
class SHT31Spec:
    model: str = "SHT31-DIS (SEN0331)"
    manufacturer: str = "Sensirion / DFRobot"
    datasheet_ref: str = "Sensirion SHT3x-DIS Datasheet"
    vdd_min_v: float = 2.4
    vdd_max_v: float = 5.5
    temp_acc_c: float = 0.2
    rh_acc_pct: float = 2.0


def arden_buck_dew_point_c(temp_c: float, rh_pct: float) -> float:
    """Menghitung titik embun (deg C) dari suhu & RH menggunakan persamaan Arden Buck [20]."""
    rh = max(1.0, min(100.0, rh_pct))
    psat = 0.61121 * math.exp((18.678 - temp_c / 234.5) * (temp_c / (257.14 + temp_c)))
    pv = psat * (rh / 100.0)
    lo, hi = -20.0, 80.0
    for _ in range(36):
        mid = 0.5 * (lo + hi)
        pm = 0.61121 * math.exp((18.678 - mid / 234.5) * (mid / (257.14 + mid)))
        if pm < pv:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


class SHT31Sensor:
    """Objek satu sensor I2C SHT31 (alamat 0x44 atau 0x45)."""

    def __init__(
        self,
        i2c_addr: int = 0x44,
        role: str = "headspace",
        noise_t_c: float = 0.05,
        noise_rh_pct: float = 0.35,
        seed: Optional[int] = 31,
    ):
        if i2c_addr not in (0x44, 0x45):
            raise ValueError("Alamat I2C SHT31 hanya 0x44 atau 0x45")
        self.spec = SHT31Spec()
        self.i2c_addr = i2c_addr
        self.role = role
        self.noise_t_c = noise_t_c
        self.noise_rh_pct = noise_rh_pct
        self._rng = random.Random(seed)

    def read(
        self,
        true_temp_c: float,
        true_rh_pct: float,
        vdd_v: float = 3.3,
        i2c_connected: bool = True,
        with_noise: bool = True,
    ) -> Dict[str, float]:
        """Membaca suhu & RH 16-bit lewat I2C (mengembalikan valid=False bila SDA/SCL putus)."""
        if not i2c_connected or vdd_v < self.spec.vdd_min_v:
            return {
                "i2c_addr": hex(self.i2c_addr),
                "role": self.role,
                "raw_t": 0,
                "raw_rh": 0,
                "temp_c": float("nan"),
                "rh_pct": float("nan"),
                "dew_point_c": float("nan"),
                "valid": False,
                "fault": "I2C_NACK" if not i2c_connected else "VDD_MATI",
            }

        t_m = true_temp_c + (self._rng.gauss(0.0, self.noise_t_c) if with_noise else 0.0)
        rh_m = true_rh_pct + (self._rng.gauss(0.0, self.noise_rh_pct) if with_noise else 0.0)
        t_m = max(-40.0, min(125.0, t_m))
        rh_m = max(0.0, min(100.0, rh_m))

        # Konversi ke register 16-bit Sensirion lalu kembali ke nilai fisik
        raw_t = max(0, min(65535, int(round((t_m + 45.0) * 65535.0 / 175.0))))
        raw_rh = max(0, min(65535, int(round(rh_m * 65535.0 / 100.0))))
        t_out = -45.0 + 175.0 * raw_t / 65535.0
        rh_out = 100.0 * raw_rh / 65535.0
        td = arden_buck_dew_point_c(t_out, rh_out)

        return {
            "i2c_addr": hex(self.i2c_addr),
            "role": self.role,
            "raw_t": raw_t,
            "raw_rh": raw_rh,
            "temp_c": round(t_out, 2),
            "rh_pct": round(rh_out, 2),
            "dew_point_c": round(td, 2),
            "valid": True,
            "fault": "",
        }


def _self_test():
    s_hs = SHT31Sensor(i2c_addr=0x44, role="headspace", seed=44)
    s_cell = SHT31Sensor(i2c_addr=0x45, role="ruang_sensor", seed=45)
    print("=== UJI SATUAN SHT31 (0x44 Headspace & 0x45 Ruang Sensor) ===")
    r1 = s_hs.read(29.5, 82.0)
    r2 = s_cell.read(36.2, 54.0)
    print(f"  0x44 ({r1['role']:12s}): T={r1['temp_c']:5.2f} C | RH={r1['rh_pct']:5.2f}% | Td={r1['dew_point_c']:5.2f} C (rawT={r1['raw_t']}, rawRH={r1['raw_rh']})")
    print(f"  0x45 ({r2['role']:12s}): T={r2['temp_c']:5.2f} C | RH={r2['rh_pct']:5.2f}% | Td={r2['dew_point_c']:5.2f} C")
    print(f"  Margin dinding sel terhadap titik embun headspace = +{r2['temp_c'] - r1['dew_point_c']:.2f} C")
    r_err = s_hs.read(29.5, 82.0, i2c_connected=False)
    print(f"  Uji I2C putus -> valid={r_err['valid']}, fault={r_err['fault']}")


if __name__ == "__main__":
    _self_test()
