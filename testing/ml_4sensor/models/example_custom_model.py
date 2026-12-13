#!/usr/bin/env python3
"""
example_custom_model.py - Contoh Template Plugin Model Python Kustom

Taruh file `.py` buatan Anda di `testing/ml_4sensor/` atau `testing/ml_4sensor/models/`.
Simulator akan memuat file ini secara otomatis dan memanggil `predict(features)`.
Anda bebas memanggil PyTorch, TensorFlow, XGBoost, LightGBM, atau aturan fisis kustom di sini.
"""

import math
from typing import Dict

MODEL_INFO = {
    "name": "Template Plugin Python (Heuristik 4 Sensor)",
    "architecture": "python-plugin",
    "description": "Contoh skrip Python plug-in yang bisa diganti dengan PyTorch/XGBoost/LightGBM atau logika klasifikasi kustom.",
    "classes": ["Bersih", "Baik", "Marjinal", "Buruk"],
    "feature_names": ["mq135_y", "mq3b_y", "tgs2602_y", "tgs2620_y", "t_cell_c", "rh_cell_pct"],
}


def predict(features: Dict[str, float]) -> Dict[str, object]:
    """
    Menerima kamus fitur lengkap dari 4 sensor MOS + SHT31:
      - mq135_rs, mq3b_rs, tgs2602_rs, tgs2620_rs (kOhm)
      - mq135_y, mq3b_y, tgs2602_y, tgs2620_y     (respons relatif (R0-Rs)/R0)
      - mq135_log_rs_r0, ..., tgs2620_log_rs_r0   (log10(Rs/R0))
      - ratio_mq135_mq3b, ratio_tgs2602_tgs2620, ...
      - t_cell_c, rh_cell_pct
    """
    # Penurunan resistansi log10 rata-rata keempat sensor (dengan kompensasi suhu sederhana)
    t_c = float(features.get("t_cell_c", 22.0))
    temp_shift = 0.008 * (t_c - 22.0)
    neg_log = -(
        0.25 * float(features.get("mq135_log_rs_r0", 0.0))
        + 0.30 * float(features.get("mq3b_log_rs_r0", 0.0))
        + 0.25 * float(features.get("tgs2602_log_rs_r0", 0.0))
        + 0.20 * float(features.get("tgs2620_log_rs_r0", 0.0))
    ) - temp_shift

    # Pusat kelas (Bersih, Baik, Marjinal, Buruk) dalam ruang -log10(Rs/R0)
    centers = [0.05, 0.28, 0.72, 1.25]
    sigma = 0.20
    raw = [math.exp(-0.5 * ((neg_log - c) / sigma) ** 2) for c in centers]
    tot = sum(raw) or 1.0
    probs = [v / tot for v in raw]
    best = max(range(len(probs)), key=lambda i: probs[i])
    return {
        "class_id": best,
        "probs": probs,
    }
