#!/usr/bin/env python3
"""
test_tahap2.py - Pengujian Terminal Terpadu Tahap 2C (Firmware C + Netlist + 4 Sensor Datasheet)

Menguji 5 skenario nyata seakan-akan memakai papan ESP32-WROOM-32E-N8 fisik:
  1) Siklus penuh susu Baik, Marjinal, & Buruk (mode WEB daring & LOKAL luring + antrean D1).
  2) Bukti pemisahan respons 4 sensor datasheet (MQ135, MQ-3B, TGS2602, TGS2620).
  3) Uji cabut kabel LED (led_green:A <-> esp32:GPIO13) -> LED fisik padam walau GPIO13 HIGH.
  4) Uji cabut kabel sakelar tutup (reed_lid:SIG <-> esp32:GPIO18) -> firmware masuk GALAT: TUTUP.
  5) Uji cabut kabel I2C SDA pada ADS1115 (ads1:SDA <-> esp32:GPIO21) -> firmware masuk GALAT: SENSOR ADC.
  6) Uji cabut kabel 1 probe DS18B20 (ds_milk:DQ <-> esp32:GPIO4) -> firmware masuk GALAT: SENSOR SUHU.
"""

import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.esp32_runtime import Esp32Simulator

DIAGRAM_PATH = os.path.join(ROOT, "diagrams", "milk_enose_full.json")


def load_preset():
    with open(DIAGRAM_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def remove_wire(diagram, pin_a, pin_b):
    d = copy.deepcopy(diagram)
    d["connections"] = [
        c for c in d["connections"]
        if not ({c[0], c[1]} == {pin_a, pin_b})
    ]
    return d


def run_one_cycle(sim: Esp32Simulator, max_steps: int = 420):
    """Menjalankan 1 siklus penuh dari SIAP -> ... -> BERSIHKAN dan mengembalikan jejak state."""
    visited = []
    # Tekan MULAI dua kali (SIAP -> PILIH_KODE -> PERIKSA_SUHU)
    sim.press_button("MULAI")
    visited.append(sim.get_firmware_status()["state"])
    sim.press_button("MULAI")
    visited.append(sim.get_firmware_status()["state"])

    peak_rs = None
    for _ in range(max_steps):
        sim.step(1)
        st = sim.get_firmware_status()
        sname = st["state"]
        if not visited or visited[-1] != sname:
            visited.append(sname)
        if sname == "BACA_PAPARAN" and st["sub_phase"] == 1:
            peak_rs = st["sensor"]["rs"]
        if sname in ("BERSIHKAN", "GALAT"):
            break
    return visited, peak_rs, sim.get_snapshot()


def main():
    preset = load_preset()
    print("=" * 78)
    print("PENGUJIAN TERPADU TAHAP 2C: ESP32-WROOM-32E-N8 + NETLIST + 4 SENSOR DATASHEET")
    print("=" * 78)

    # --- 1. Siklus penuh untuk 3 kelas susu (Web daring & Luring) ---
    print("\n[UJI 1] Siklus penuh 7-state & respons 4 sensor datasheet (MQ135, MQ-3B, TGS2602, TGS2620)")
    sim = Esp32Simulator(diagram=preset, milk_class="baik", seed=2026)

    for milk_cls, web_on in [("baik", True), ("marjinal", True), ("buruk", False)]:
        sim.web_online = web_on
        sim.reset(milk_class=milk_cls, t_milk_start_c=23.0)
        visited, peak_rs, snap = run_one_cycle(sim)
        fw = snap["firmware"]
        phys = snap["physical"]
        lit_leds = [v["label"] for v in phys["leds"].values() if v["lit"]]
        print(
            f"  Susu={milk_cls:8s} | Web={'DARING' if web_on else 'LURING':6s} -> "
            f"State akhir={fw['state']:9s} | Hasil={fw['last_class_name']:8s} ({fw['last_source']:5s}) | "
            f"Siklus={fw['cycle_elapsed_s']:3d}s | LED={lit_leds} | "
            f"Antrean pending={fw['queue']['pending']}, ack={fw['queue']['acked']}"
        )
        print(f"    Rs akhir paparan (kOhm) [MQ135, MQ-3B, TGS2602, TGS2620] = {peak_rs}")
        print(f"    Alur state: {' -> '.join(visited)}")
        assert fw["state"] == "BERSIHKAN", f"Gagal mencapai BERSIHKAN: {fw['state']} ({fw['fault_reason']})"
        assert len(lit_leds) == 1, f"LED harus eksklusif 1 menyala, aktual: {lit_leds}"
        if web_on:
            assert fw["last_source"] == "WEB"
            assert fw["queue"]["pending"] == 0 and fw["queue"]["acked"] >= 1
        else:
            assert fw["last_source"] == "LOKAL"
            assert fw["queue"]["pending"] >= 1  # Disimpan aman di D1 saat luring

    # Uji pemulihan antrean luring (D1) saat web kembali daring
    sim.web_online = True
    sim.step(4)
    fw_after = sim.get_firmware_status()
    print(f"  [Pemulihan Wi-Fi] Setelah web kembali daring -> pending={fw_after['queue']['pending']}, acked={fw_after['queue']['acked']}")
    assert fw_after["queue"]["pending"] == 0, "Antrean luring D1 gagal terkirim saat web pulih!"

    # --- 2. Uji cabut kabel LED hijau (GPIO13) ---
    print("\n[UJI 2] Cabut kabel LED Hijau (led_green:A <-> esp32:GPIO13)")
    sim.web_online = True
    sim.load_diagram(preset)
    sim.reset(milk_class="baik", t_milk_start_c=28.0)
    run_one_cycle(sim)
    snap_ok = sim.get_snapshot()
    print(f"  Kabel terpasang -> GPIO13={snap_ok['firmware']['ui']['led_g']} | LED fisik wired={snap_ok['physical']['leds']['led_green']['wired']}, lit={snap_ok['physical']['leds']['led_green']['lit']}")
    assert snap_ok["physical"]["leds"]["led_green"]["lit"] is True

    sim.load_diagram(remove_wire(preset, "led_green:A", "esp32:GPIO13"))
    snap_cut = sim.get_snapshot()
    print(f"  Kabel dicabut   -> GPIO13={snap_cut['firmware']['ui']['led_g']} | LED fisik wired={snap_cut['physical']['leds']['led_green']['wired']}, lit={snap_cut['physical']['leds']['led_green']['lit']}")
    assert snap_cut["firmware"]["ui"]["led_g"] == 1
    assert snap_cut["physical"]["leds"]["led_green"]["lit"] is False

    # --- 3. Uji cabut kabel sakelar tutup (GPIO18) ---
    print("\n[UJI 3] Cabut kabel sakelar tutup reed (reed_lid:SIG <-> esp32:GPIO18)")
    sim.load_diagram(remove_wire(preset, "reed_lid:SIG", "esp32:GPIO18"))
    sim.reset(milk_class="baik", t_milk_start_c=28.0)
    sim.press_button("MULAI")
    sim.press_button("MULAI")
    sim.step(2)
    fw_lid = sim.get_firmware_status()
    print(f"  State={fw_lid['state']} | Alasan={fw_lid['fault_reason']} | LCD[1]='{fw_lid['ui']['lcd'][1].strip()}'")
    assert fw_lid["state"] == "GALAT" and fw_lid["fault_reason"] == "TUTUP"

    # --- 4. Uji cabut kabel I2C SDA pada ADS1115 #1 (ads1:SDA <-> esp32:GPIO21) ---
    print("\n[UJI 4] Cabut kabel I2C SDA pada ADS1115 #1 (ads1:SDA <-> esp32:GPIO21)")
    sim.load_diagram(remove_wire(preset, "ads1:SDA", "esp32:GPIO21"))
    sim.reset(milk_class="baik", t_milk_start_c=29.6)
    sim.press_button("MULAI")
    sim.press_button("MULAI")
    sim.step(5)
    fw_adc = sim.get_firmware_status()
    print(f"  State={fw_adc['state']} | Alasan={fw_adc['fault_reason']} | gas_valid={fw_adc['sensor']['gas_valid']}")
    assert fw_adc["state"] == "GALAT" and fw_adc["fault_reason"] == "SENSOR ADC"

    # --- 5. Uji cabut kabel 1 probe DS18B20 (ds_milk:DQ <-> esp32:GPIO4) ---
    print("\n[UJI 5] Cabut kabel probe suhu susu DS18B20 (ds_milk:DQ <-> esp32:GPIO4)")
    sim.load_diagram(remove_wire(preset, "ds_milk:DQ", "esp32:GPIO4"))
    sim.reset(milk_class="baik", t_milk_start_c=28.0)
    sim.press_button("MULAI")
    sim.press_button("MULAI")
    sim.step(2)
    fw_temp = sim.get_firmware_status()
    print(f"  State={fw_temp['state']} | Alasan={fw_temp['fault_reason']} | temp_valid={fw_temp['sensor']['temp_valid']}")
    assert fw_temp["state"] == "GALAT" and fw_temp["fault_reason"] == "SENSOR SUHU"

    print("\n" + "=" * 78)
    print("SEMUA 5 PENGUJIAN TAHAP 2C LULUS 100%!")
    print("=" * 78)


if __name__ == "__main__":
    main()
