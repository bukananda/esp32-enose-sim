#!/usr/bin/env python3
"""
train_model.py - Pelatihan & Ekspor Model Machine Learning 4 Sensor Bau (Murni Python)

Melatih 2 model klasifikasi mutu sampel udara/susu (4 kelas: Bersih, Baik, Marjinal, Buruk)
menggunakan data simulasi fisika dari 4 datasheet sensor resmi:
  - Winsen MQ-135   (NH3, Toluena, VOC)
  - Winsen MQ-3B    (Etanol)
  - Figaro TGS2602  (H2S, NH3, VOC, Toluena)
  - Figaro TGS2620  (Etanol, Uap Organik)
  + Kompensasi suhu & kelembapan (SHT31)

Keluaran otomatis:
  1. testing/ml_4sensor/default_enose_mlp.json         (MLP 2-Hidden-Layer, model utama)
  2. testing/ml_4sensor/models/enose_logreg_baseline.json (Logistic Regression baseline)

Jalankan ulang kapan saja dengan:
  python3 testing/ml_4sensor/train_model.py
"""

import argparse
import json
import math
import os
import random
import sys
import time
from typing import Any, Dict, List, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(os.path.dirname(THIS_DIR))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from engine.ml_runner import DEFAULT_CLASSES, DEFAULT_FEATURE_ORDER_10
from engine.tflite_pure import (
    PureTFLiteInterpreter,
    export_mlp_to_tflite,
    export_tflite_c_header,
)
from testing.ml_4sensor.dataset_generator import (
    FEATURE_NAMES,
    NOISE_PRESETS,
    NoiseConfig,
    generate_dataset,
)


def stratified_split(
    X: List[List[float]], y: List[int], test_ratio: float = 0.2, seed: int = 42
) -> Tuple[List[List[float]], List[int], List[List[float]], List[int]]:
    rng = random.Random(seed)
    by_cls: Dict[int, List[int]] = {}
    for idx, lbl in enumerate(y):
        by_cls.setdefault(lbl, []).append(idx)
    tr_idx: List[int] = []
    te_idx: List[int] = []
    for lbl, idxs in sorted(by_cls.items()):
        rng.shuffle(idxs)
        n_te = max(1, int(round(len(idxs) * test_ratio)))
        te_idx.extend(idxs[:n_te])
        tr_idx.extend(idxs[n_te:])
    rng.shuffle(tr_idx)
    rng.shuffle(te_idx)
    return (
        [X[i] for i in tr_idx],
        [y[i] for i in tr_idx],
        [X[i] for i in te_idx],
        [y[i] for i in te_idx],
    )


def fit_scaler(X: List[List[float]]) -> Tuple[List[float], List[float]]:
    n = len(X)
    d = len(X[0])
    means = [sum(row[j] for row in X) / n for j in range(d)]
    scales = []
    for j in range(d):
        var = sum((row[j] - means[j]) ** 2 for row in X) / n
        sd = math.sqrt(var)
        scales.append(sd if sd > 1e-8 else 1.0)
    return means, scales


def apply_scaler(X: List[List[float]], means: List[float], scales: List[float]) -> List[List[float]]:
    return [[(row[j] - means[j]) / scales[j] for j in range(len(means))] for row in X]


def softmax(z: List[float]) -> List[float]:
    m = max(z)
    ex = [math.exp(max(-50.0, min(50.0, v - m))) for v in z]
    s = sum(ex)
    return [v / s for v in ex]


def evaluate_predictions(y_true: List[int], y_pred: List[int], n_classes: int) -> Dict[str, Any]:
    cm = [[0 for _ in range(n_classes)] for _ in range(n_classes)]
    for yt, yp in zip(y_true, y_pred):
        cm[yt][yp] += 1
    correct = sum(cm[i][i] for i in range(n_classes))
    acc = correct / max(1, len(y_true))
    per_class = []
    f1s = []
    for c in range(n_classes):
        tp = cm[c][c]
        fp = sum(cm[r][c] for r in range(n_classes) if r != c)
        fn = sum(cm[c][k] for k in range(n_classes) if k != c)
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 1e-12 else 0.0
        f1s.append(f1)
        per_class.append({
            "class": DEFAULT_CLASSES[c],
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": sum(cm[c]),
        })
    return {
        "accuracy": round(acc, 4),
        "macro_f1": round(sum(f1s) / n_classes, 4),
        "test_samples": len(y_true),
        "confusion_matrix": cm,
        "per_class": per_class,
    }


def train_mlp(
    X_tr: List[List[float]],
    y_tr: List[int],
    X_te: List[List[float]],
    y_te: List[int],
    dims: List[int],
    epochs: int = 120,
    lr: float = 0.012,
    l2: float = 1e-4,
    batch_size: int = 32,
    seed: int = 2026,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Melatih MLP Multi-Layer (ReLU + Softmax) menggunakan Adam optimizer murni Python."""
    rng = random.Random(seed)
    n_layers = len(dims) - 1
    W: List[List[List[float]]] = []
    b: List[List[float]] = []
    mW: List[List[List[float]]] = []
    vW: List[List[List[float]]] = []
    mb: List[List[float]] = []
    vb: List[List[float]] = []

    for l in range(n_layers):
        din, dout = dims[l], dims[l + 1]
        std = math.sqrt(2.0 / din) if l < n_layers - 1 else math.sqrt(1.0 / din)
        W.append([[rng.gauss(0.0, std) for _ in range(din)] for _ in range(dout)])
        b.append([0.0 for _ in range(dout)])
        mW.append([[0.0] * din for _ in range(dout)])
        vW.append([[0.0] * din for _ in range(dout)])
        mb.append([0.0] * dout)
        vb.append([0.0] * dout)

    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0
    idxs = list(range(len(X_tr)))

    for ep in range(epochs):
        rng.shuffle(idxs)
        for start in range(0, len(idxs), batch_size):
            batch = idxs[start : start + batch_size]
            bs = float(len(batch))
            gW = [[[0.0] * dims[l] for _ in range(dims[l + 1])] for l in range(n_layers)]
            gb = [[0.0] * dims[l + 1] for l in range(n_layers)]

            for idx in batch:
                x0 = X_tr[idx]
                yt = y_tr[idx]
                acts = [x0]
                pre = []
                cur = x0
                for l in range(n_layers):
                    Wl = W[l]
                    bl = b[l]
                    z = [bl[o] + sum(Wl[o][i] * cur[i] for i in range(len(cur))) for o in range(len(bl))]
                    pre.append(z)
                    if l < n_layers - 1:
                        cur = [v if v > 0.0 else 0.0 for v in z]
                    else:
                        cur = softmax(z)
                    acts.append(cur)

                # Backprop output layer (softmax + cross-entropy)
                delta = list(acts[-1])
                delta[yt] -= 1.0

                for l in range(n_layers - 1, -1, -1):
                    ain = acts[l]
                    dout = dims[l + 1]
                    din = dims[l]
                    for o in range(dout):
                        do = delta[o]
                        gb[l][o] += do
                        row_g = gW[l][o]
                        for i in range(din):
                            row_g[i] += do * ain[i]
                    if l > 0:
                        Wl = W[l]
                        prev_z = pre[l - 1]
                        nxt_delta = [0.0] * din
                        for i in range(din):
                            if prev_z[i] > 0.0:
                                s = 0.0
                                for o in range(dout):
                                    s += Wl[o][i] * delta[o]
                                nxt_delta[i] = s
                        delta = nxt_delta

            step += 1
            b1_corr = 1.0 - beta1 ** step
            b2_corr = 1.0 - beta2 ** step
            lr_t = lr * (0.985 ** (ep // 10))
            for l in range(n_layers):
                dout, din = dims[l + 1], dims[l]
                for o in range(dout):
                    go = gb[l][o] / bs
                    mb[l][o] = beta1 * mb[l][o] + (1.0 - beta1) * go
                    vb[l][o] = beta2 * vb[l][o] + (1.0 - beta2) * (go * go)
                    b[l][o] -= lr_t * (mb[l][o] / b1_corr) / (math.sqrt(vb[l][o] / b2_corr) + eps)
                    for i in range(din):
                        gw = gW[l][o][i] / bs + l2 * W[l][o][i]
                        mW[l][o][i] = beta1 * mW[l][o][i] + (1.0 - beta1) * gw
                        vW[l][o][i] = beta2 * vW[l][o][i] + (1.0 - beta2) * (gw * gw)
                        W[l][o][i] -= lr_t * (mW[l][o][i] / b1_corr) / (math.sqrt(vW[l][o][i] / b2_corr) + eps)

    # Evaluasi pada test set
    y_pred: List[int] = []
    for x0 in X_te:
        cur = x0
        for l in range(n_layers):
            z = [b[l][o] + sum(W[l][o][i] * cur[i] for i in range(len(cur))) for o in range(len(b[l]))]
            cur = [v if v > 0.0 else 0.0 for v in z] if l < n_layers - 1 else softmax(z)
        y_pred.append(max(range(len(cur)), key=lambda c: cur[c]))

    metrics = evaluate_predictions(y_te, y_pred, dims[-1])
    metrics["train_samples"] = len(X_tr)
    metrics["epochs"] = epochs

    layers_out = []
    for l in range(n_layers):
        layers_out.append({
            "weights": [[round(v, 6) for v in row] for row in W[l]],
            "bias": [round(v, 6) for v in b[l]],
            "activation": "relu" if l < n_layers - 1 else "linear",
        })
    return layers_out, metrics


def run_training_pipeline(
    samples_per_class: int = 600,
    noise_profile: str = "realistic",
    epochs: int = 90,
    seed: int = 2026,
    verbose: bool = True,
) -> Dict[str, Any]:
    """Membangkitkan dataset sesuai jumlah & profil noise, melatih ulang 3 model (MLP, LogReg, TFLite), lalu menyimpan ke disk."""
    t0 = time.perf_counter()
    spc = max(40, min(2000, int(samples_per_class)))
    ep = max(30, min(200, int(epochs)))
    prof_key = noise_profile if noise_profile in NOISE_PRESETS else "realistic"
    noise_cfg: NoiseConfig = NOISE_PRESETS[prof_key]

    if verbose:
        print(f"=== Melatih Model ML 4 Sensor Bau (Preset Noise: {noise_cfg.name.upper()}, {spc}/kelas) ===")
    X, y, ds_info = generate_dataset(samples_per_class=spc, seed=seed, noise_cfg=noise_cfg)
    X_tr_raw, y_tr, X_te_raw, y_te = stratified_split(X, y, test_ratio=0.2, seed=42)
    means, scales = fit_scaler(X_tr_raw)
    X_tr = apply_scaler(X_tr_raw, means, scales)
    X_te = apply_scaler(X_te_raw, means, scales)
    if verbose:
        print(
            f"Dataset siap: {len(X_tr)} latih / {len(X_te)} uji ({len(FEATURE_NAMES)} fitur, 4 kelas) | "
            f"overlap={noise_cfg.enable_overlap}, interf={noise_cfg.enable_interference}, "
            f"trans={noise_cfg.enable_transient}, drift={noise_cfg.enable_r0_drift}, elec={noise_cfg.enable_elec_env_noise}"
        )

    # 1) Model Utama: MLP 10 -> 24 -> 12 -> 4
    mlp_layers, mlp_metrics = train_mlp(
        X_tr, y_tr, X_te, y_te,
        dims=[len(FEATURE_NAMES), 24, 12, len(DEFAULT_CLASSES)],
        epochs=ep, lr=0.012, l2=3.5e-4, batch_size=32, seed=seed,
    )
    mlp_metrics["noise_profile"] = noise_cfg.name
    mlp_metrics["total_samples"] = len(y)
    mlp_metrics["samples_per_class"] = spc
    if verbose:
        print(
            f"[MLP 10-24-12-4] Test Accuracy = {mlp_metrics['accuracy']*100:.2f}% | "
            f"Macro-F1 = {mlp_metrics['macro_f1']*100:.2f}% | CM = {mlp_metrics['confusion_matrix']}"
        )
    mlp_doc = {
        "name": "E-Nose 4-Sensor MLP (Bawaan)",
        "model_type": "mlp",
        "version": "1.1.0",
        "description": (
            f"MLP (10->24->12->4) terlatih pada {len(y)} sampel ({spc}/kelas), 5 tahap noise '{noise_cfg.name}'."
        ),
        "classes": list(DEFAULT_CLASSES),
        "feature_names": list(FEATURE_NAMES),
        "scaler": {
            "mean": [round(m, 6) for m in means],
            "scale": [round(s, 6) for s in scales],
        },
        "layers": mlp_layers,
        "metrics": mlp_metrics,
        "dataset": ds_info,
    }
    mlp_path = os.path.join(THIS_DIR, "default_enose_mlp.json")
    with open(mlp_path, "w", encoding="utf-8") as f:
        json.dump(mlp_doc, f, indent=2)
    if verbose:
        print(f"Tersimpan: {mlp_path}")

    # 2) Model Baseline: Logistic Regression Multikelas (10 -> 4)
    lr_layers, lr_metrics = train_mlp(
        X_tr, y_tr, X_te, y_te,
        dims=[len(FEATURE_NAMES), len(DEFAULT_CLASSES)],
        epochs=ep, lr=0.018, l2=5e-4, batch_size=32, seed=seed + 1,
    )
    lr_metrics["noise_profile"] = noise_cfg.name
    lr_metrics["total_samples"] = len(y)
    lr_metrics["samples_per_class"] = spc
    if verbose:
        print(
            f"[LogReg 10-4]    Test Accuracy = {lr_metrics['accuracy']*100:.2f}% | "
            f"Macro-F1 = {lr_metrics['macro_f1']*100:.2f}% | CM = {lr_metrics['confusion_matrix']}"
        )
    models_dir = os.path.join(THIS_DIR, "models")
    os.makedirs(models_dir, exist_ok=True)
    lr_doc = {
        "name": "E-Nose 4-Sensor Logistic Regression (Baseline)",
        "model_type": "logistic_regression",
        "version": "1.1.0",
        "description": (
            f"Softmax Logistic Regression (10->4) terlatih pada {len(y)} sampel ({spc}/kelas), noise '{noise_cfg.name}'."
        ),
        "classes": list(DEFAULT_CLASSES),
        "feature_names": list(FEATURE_NAMES),
        "scaler": {
            "mean": [round(m, 6) for m in means],
            "scale": [round(s, 6) for s in scales],
        },
        "coef": lr_layers[0]["weights"],
        "intercept": lr_layers[0]["bias"],
        "metrics": lr_metrics,
        "dataset": ds_info,
    }
    lr_path = os.path.join(models_dir, "enose_logreg_baseline.json")
    with open(lr_path, "w", encoding="utf-8") as f:
        json.dump(lr_doc, f, indent=2)
    if verbose:
        print(f"Tersimpan: {lr_path}")

    # 3) Model TensorFlow Lite (.tflite / FlatBuffers TFL3) + Header C TFLite Micro (ESP32)
    tflite_bytes = export_mlp_to_tflite(
        layers=mlp_layers,
        scaler=mlp_doc["scaler"],
        description=f"E-Nose 4-Sensor MLP (TFLite TFL3, {len(y)} sampel, noise {noise_cfg.name})",
    )
    tflite_path = os.path.join(models_dir, "enose_4sensor_mlp.tflite")
    with open(tflite_path, "wb") as f:
        f.write(tflite_bytes)

    tfl_interp = PureTFLiteInterpreter(tflite_path)
    tfl_preds: List[int] = []
    for raw_x in X_te_raw:
        out_p = tfl_interp.invoke(raw_x)
        tfl_preds.append(max(range(len(out_p)), key=lambda c: out_p[c]))
    tfl_metrics = evaluate_predictions(y_te, tfl_preds, len(DEFAULT_CLASSES))
    tfl_metrics["train_samples"] = len(X_tr)
    tfl_metrics["total_samples"] = len(y)
    tfl_metrics["samples_per_class"] = spc
    tfl_metrics["size_bytes"] = len(tflite_bytes)
    tfl_metrics["noise_profile"] = noise_cfg.name
    if verbose:
        print(
            f"[TFLite TFL3]    Test Accuracy = {tfl_metrics['accuracy']*100:.2f}% | "
            f"Macro-F1 = {tfl_metrics['macro_f1']*100:.2f}% | Ukuran = {len(tflite_bytes)} byte ({len(tflite_bytes)/1024:.2f} KB)"
        )

    tfl_meta_path = tflite_path + ".meta.json"
    tfl_meta = {
        "name": "E-Nose 4-Sensor TensorFlow Lite (TFL3)",
        "description": (
            f"Model biner TensorFlow Lite FlatBuffers TFL3 ({len(tflite_bytes)} byte / {len(tflite_bytes)/1024:.1f} KB), "
            f"FC(10->24, ReLU)->FC(24->12, ReLU)->FC(12->4)->Softmax terlatih pada {len(y)} sampel (noise '{noise_cfg.name}')."
        ),
        "classes": list(DEFAULT_CLASSES),
        "feature_names": list(FEATURE_NAMES),
        "metrics": tfl_metrics,
    }
    with open(tfl_meta_path, "w", encoding="utf-8") as f:
        json.dump(tfl_meta, f, indent=2)

    hdr_path = os.path.join(models_dir, "enose_4sensor_mlp_tflite.h")
    with open(hdr_path, "w", encoding="utf-8") as f:
        f.write(export_tflite_c_header(tflite_bytes, var_name="g_enose_4sensor_mlp_tflite"))
    if verbose:
        print(f"Tersimpan: {tflite_path} + {tfl_meta_path} + {hdr_path}")

    elapsed_s = round(time.perf_counter() - t0, 2)
    return {
        "ok": True,
        "samples_per_class": spc,
        "total_samples": len(y),
        "train_samples": len(X_tr),
        "test_samples": len(X_te),
        "noise_profile": noise_cfg.name,
        "epochs": ep,
        "elapsed_s": elapsed_s,
        "mlp": {"accuracy": mlp_metrics["accuracy"], "macro_f1": mlp_metrics["macro_f1"]},
        "logreg": {"accuracy": lr_metrics["accuracy"], "macro_f1": lr_metrics["macro_f1"]},
        "tflite": {
            "accuracy": tfl_metrics["accuracy"],
            "macro_f1": tfl_metrics["macro_f1"],
            "size_bytes": len(tflite_bytes),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Latih & ekspor model ML 4 sensor bau (JSON + TFLite)")
    parser.add_argument(
        "--noise",
        choices=list(NOISE_PRESETS.keys()),
        default="realistic",
        help="Preset 5 tahap noise: clean | realistic (default) | heavy",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=600,
        help="Jumlah sampel per kelas (default: 600 -> total 2400 sampel)",
    )
    parser.add_argument(
        "--epochs",
        type=int,
        default=100,
        help="Jumlah epoch pelatihan (default: 100)",
    )
    args = parser.parse_args()
    run_training_pipeline(
        samples_per_class=args.samples,
        noise_profile=args.noise,
        epochs=args.epochs,
        seed=2026,
        verbose=True,
    )


if __name__ == "__main__":
    main()
