#!/usr/bin/env python3
"""
export_tflite_keras.py - Skrip Pelatihan & Konversi Resmi TensorFlow/Keras -> .tflite

Jalankan skrip ini di Google Colab atau lingkungan Python yang memiliki `tensorflow` & `numpy`:
  pip install tensorflow numpy
  python3 testing/ml_4sensor/export_tflite_keras.py

Skrip akan menghasilkan:
  - testing/ml_4sensor/models/keras_enose_4sensor.tflite
  - testing/ml_4sensor/models/keras_enose_4sensor.tflite.meta.json

File `.tflite` tersebut langsung dikenali oleh simulator di panel Uji ML 4 Sensor Bau!
"""

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(os.path.dirname(THIS_DIR))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

try:
    import numpy as np
    import tensorflow as tf
except ImportError as exc:
    print(
        "Paket `tensorflow` dan `numpy` belum terpasang di Python ini.\n"
        "Pasang lewat `pip install tensorflow numpy` (atau jalankan skrip ini di Google Colab),\n"
        "lalu taruh file `.tflite` hasilnya ke `testing/ml_4sensor/models/`.\n"
        "Catatan: untuk menghasilkan `.tflite` tanpa TensorFlow, jalankan `python3 testing/ml_4sensor/train_model.py`."
    )
    sys.exit(1)

from testing.ml_4sensor.dataset_generator import FEATURE_NAMES, NOISE_PRESETS, generate_dataset
from testing.ml_4sensor.train_model import (
    DEFAULT_CLASSES,
    evaluate_predictions,
    fit_scaler,
    stratified_split,
)


def main():
    X, y, _ = generate_dataset(samples_per_class=600, seed=2026, noise_cfg=NOISE_PRESETS["realistic"])
    X_tr_raw, y_tr, X_te_raw, y_te = stratified_split(X, y, test_ratio=0.2, seed=42)
    means, scales = fit_scaler(X_tr_raw)

    X_tr = np.asarray(X_tr_raw, dtype=np.float32)
    y_tr_np = np.asarray(y_tr, dtype=np.int32)
    X_te = np.asarray(X_te_raw, dtype=np.float32)

    # Normalisasi langsung di dalam graf Keras sehingga file .tflite menerima 10 fitur mentah
    norm = tf.keras.layers.Normalization(
        axis=-1,
        mean=np.asarray(means, dtype=np.float32),
        variance=np.square(np.asarray(scales, dtype=np.float32)),
    )
    model = tf.keras.Sequential([
        tf.keras.layers.Input(shape=(len(FEATURE_NAMES),), name="enose_4sensor_input"),
        norm,
        tf.keras.layers.Dense(24, activation="relu"),
        tf.keras.layers.Dense(12, activation="relu"),
        tf.keras.layers.Dense(len(DEFAULT_CLASSES), activation="softmax", name="enose_class_probs"),
    ])
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=0.01),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )
    model.fit(X_tr, y_tr_np, epochs=80, batch_size=32, validation_split=0.15, verbose=1)

    # Konversi ke TensorFlow Lite (.tflite)
    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    tflite_bytes = converter.convert()

    models_dir = os.path.join(THIS_DIR, "models")
    os.makedirs(models_dir, exist_ok=True)
    out_tflite = os.path.join(models_dir, "keras_enose_4sensor.tflite")
    with open(out_tflite, "wb") as f:
        f.write(tflite_bytes)

    # Evaluasi langsung pada tf.lite.Interpreter
    interp = tf.lite.Interpreter(model_content=tflite_bytes)
    interp.allocate_tensors()
    in_det = interp.get_input_details()[0]
    out_det = interp.get_output_details()[0]
    preds = []
    for row in X_te:
        interp.set_tensor(in_det["index"], row.reshape(1, -1))
        interp.invoke()
        p = interp.get_tensor(out_det["index"])[0]
        preds.append(int(np.argmax(p)))

    metrics = evaluate_predictions(y_te, preds, len(DEFAULT_CLASSES))
    metrics["train_samples"] = len(X_tr)
    metrics["size_bytes"] = len(tflite_bytes)

    meta = {
        "name": "Keras TensorFlow Lite (4 Sensor)",
        "description": f"Diekspor via tf.lite.TFLiteConverter ({len(tflite_bytes)/1024:.1f} KB).",
        "classes": list(DEFAULT_CLASSES),
        "feature_names": list(FEATURE_NAMES),
        "metrics": metrics,
    }
    with open(out_tflite + ".meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    print(f"Berhasil! Tersimpan di {out_tflite} ({len(tflite_bytes)} byte), Akurasi={metrics['accuracy']*100:.2f}%")


if __name__ == "__main__":
    main()
