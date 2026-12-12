#!/usr/bin/env python3
"""
ads1115.py - Model IC ADC 16-bit I2C ADS1115 (Texas Instruments SBAS444E)
Dipakai pada bus I2C sebanyak 2 unit:
  - 0x48 (ADDR=GND): A0=MQ-135, A1=MQ-3B, A2=Referensi 5 V (pembagi 15k/22k), A3=cadangan
  - 0x49 (ADDR=VDD): A0=TGS2602, A1=TGS2620, A2/A3=cadangan

Spesifikasi datasheet ADS1115:
  - Pinout modul: VDD (3,3 V), GND, SCL, SDA, ADDR, ALRT, A0, A1, A2, A3
  - Mode sistem e-nose: single-ended, VDD = 3,3 V, PGA = +-4,096 V (0,125 mV/LSB), 128 SPS
  - Batas tegangan masukan absolut: GND - 0,3 V hingga VDD + 0,3 V (<= 3,6 V pada VDD=3,3 V)
"""

import random
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass
class ADS1115Spec:
    model: str = "ADS1115"
    manufacturer: str = "Texas Instruments"
    datasheet_ref: str = "ADS111x SBAS444E [16]"
    vdd_v: float = 3.3
    pga_fs_v: float = 4.096         # PGA +-4,096 V -> 0,125 mV/LSB
    lsb_v: float = 4.096 / 32768.0  # 0,000125 V
    sps: int = 128
    max_input_v: float = 3.6        # VDD + 0,3 V


class ADS1115Chip:
    """Objek satu chip ADC 16-bit ADS1115 pada bus I2C (0x48 atau 0x49)."""

    def __init__(
        self,
        i2c_addr: int = 0x48,
        channel_labels: Optional[Dict[int, str]] = None,
        noise_mv: float = 0.25,
        seed: Optional[int] = 1115,
    ):
        if i2c_addr not in (0x48, 0x49, 0x4A, 0x4B):
            raise ValueError("Alamat I2C ADS1115 harus 0x48..0x4B")
        self.spec = ADS1115Spec()
        self.i2c_addr = i2c_addr
        self.channel_labels = channel_labels or {0: "A0", 1: "A1", 2: "A2", 3: "A3"}
        self.noise_v = noise_mv * 1e-3
        self._rng = random.Random(seed)

    def read_channel(
        self,
        channel: int,
        input_voltage_v: Optional[float],
        vdd_v: float = 3.3,
        i2c_connected: bool = True,
        with_noise: bool = True,
    ) -> Dict[str, float]:
        """
        Membaca 1 kanal single-ended (A0..A3).
        - Jika I2C putus / VDD mati -> valid=False, fault="I2C_NACK"/"VDD_MATI".
        - Jika kanal mengambang (input_voltage_v is None) -> valid=False, fault="KANAL_PUTUS".
        - Jika tegangan > VDD+0,3 V (3,6 V) -> jenuh/overflow, fault="ADC_JENUH".
        """
        label = self.channel_labels.get(channel, f"A{channel}")
        if not i2c_connected or vdd_v < 2.0:
            return {
                "i2c_addr": hex(self.i2c_addr),
                "channel": channel,
                "label": label,
                "raw_16bit": 0,
                "voltage_v": 0.0,
                "valid": False,
                "fault": "I2C_NACK" if not i2c_connected else "VDD_MATI",
            }
        if input_voltage_v is None:
            return {
                "i2c_addr": hex(self.i2c_addr),
                "channel": channel,
                "label": label,
                "raw_16bit": 0,
                "voltage_v": 0.0,
                "valid": False,
                "fault": "KANAL_PUTUS",
            }

        v = input_voltage_v + (self._rng.gauss(0.0, self.noise_v) if with_noise else 0.0)
        saturated = v > (vdd_v + 0.3) or v < -0.1
        v_clamped = max(0.0, min(self.spec.pga_fs_v - self.spec.lsb_v, v))
        raw = int(round(v_clamped / self.spec.lsb_v))
        v_quant = raw * self.spec.lsb_v

        return {
            "i2c_addr": hex(self.i2c_addr),
            "channel": channel,
            "label": label,
            "raw_16bit": raw,
            "voltage_v": round(v_quant, 4),
            "valid": not saturated,
            "fault": "ADC_JENUH" if saturated else "",
        }


def _self_test():
    adc1 = ADS1115Chip(0x48, {0: "MQ135", 1: "MQ3B", 2: "VREF_5V", 3: "CADANGAN"}, seed=48)
    adc2 = ADS1115Chip(0x49, {0: "TGS2602", 1: "TGS2620", 2: "CADANGAN", 3: "CADANGAN"}, seed=49)
    print("=== UJI SATUAN ADS1115 (0x48 & 0x49, PGA +-4,096 V, 0,125 mV/LSB) ===")
    for chip, ch, vin in [
        (adc1, 0, 1.346),
        (adc1, 1, 1.701),
        (adc1, 2, 5.0 * 22.0 / 37.0),
        (adc2, 0, 1.404),
        (adc2, 1, 1.703),
        (adc1, 0, 3.95),   # Uji jenuh (> 3,6 V)
        (adc1, 0, None),   # Uji kabel kanal putus
    ]:
        r = chip.read_channel(ch, vin, with_noise=True)
        print(f"  {r['i2c_addr']} A{r['channel']} ({r['label']:8s}) -> raw={r['raw_16bit']:5d} | V={r['voltage_v']:.4f} V | valid={r['valid']} {r['fault']}")


if __name__ == "__main__":
    _self_test()
