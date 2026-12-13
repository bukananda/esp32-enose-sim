#!/usr/bin/env python3
"""
ml_runner.py - Mesin Inferensi Machine Learning Pluggable untuk Array 4 Sensor Bau

Memindai file model secara otomatis dari folder `testing/ml_4sensor/` dan
`testing/ml_4sensor/models/` sehingga pengguna cukup menaruh atau mengunggah
file model baru tanpa mengubah kode simulator maupun restart server.

Format model yang didukung:
  1. `.json`   - Model portabel murni Python (tanpa dependensi pip):
                 - `mlp` (Multi-Layer Perceptron + StandardScaler + Softmax)
                 - `logistic_regression` / `linear` (Softmax Multikelas)
                 - `random_forest` / `decision_tree` (Pohon Keputusan / Ensemble)
                 - `knn` (k-Nearest Neighbors berbobot jarak)
  2. `.py`     - Skrip Python kustom dengan fungsi `predict(features: dict) -> dict`
                 (bisa memanggil PyTorch, XGBoost, LightGBM, aturan kustom, dll.)
  3. `.pkl` / `.joblib` - Model scikit-learn (bila `joblib`/`pickle` & `sklearn` tersedia)
  4. `.onnx`   - Model ONNX (bila `onnxruntime` tersedia)
"""

import importlib.util
import json
import math
import os
import pickle
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from engine.tflite_pure import PureTFLiteInterpreter

DEFAULT_CLASSES = ["Bersih", "Baik", "Marjinal", "Buruk"]

DEFAULT_FEATURE_ORDER_10 = [
    "mq135_log_rs_r0",
    "mq3b_log_rs_r0",
    "tgs2602_log_rs_r0",
    "tgs2620_log_rs_r0",
    "ratio_mq135_mq3b",
    "ratio_tgs2602_tgs2620",
    "ratio_mq135_tgs2602",
    "ratio_mq3b_tgs2620",
    "t_cell_c",
    "rh_cell_pct",
]

DEFAULT_FEATURE_ORDER_6 = [
    "mq135_y",
    "mq3b_y",
    "tgs2602_y",
    "tgs2620_y",
    "t_cell_c",
    "rh_cell_pct",
]

DEFAULT_FEATURE_ORDER_4 = [
    "mq135_rs",
    "mq3b_rs",
    "tgs2602_rs",
    "tgs2620_rs",
]

SUPPORTED_EXTS = (".json", ".tflite", ".py", ".pkl", ".joblib", ".onnx")
IGNORED_JSON_NAMES = {"meta.json", "diagram.json"}
IGNORED_PY_NAMES = {"train_model.py", "export_tflite_keras.py", "dataset_generator.py", "__init__.py"}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _softmax(logits: List[float]) -> List[float]:
    if not logits:
        return []
    m = max(logits)
    exps = [math.exp(_clamp(z - m, -60.0, 60.0)) for z in logits]
    s = sum(exps)
    if s <= 1e-12:
        n = len(logits)
        return [1.0 / n] * n
    return [e / s for e in exps]


def _activate(v: float, name: str) -> float:
    act = (name or "linear").lower()
    if act == "relu":
        return v if v > 0.0 else 0.0
    if act == "leaky_relu":
        return v if v > 0.0 else 0.01 * v
    if act == "tanh":
        return math.tanh(_clamp(v, -30.0, 30.0))
    if act == "sigmoid":
        x = _clamp(v, -40.0, 40.0)
        return 1.0 / (1.0 + math.exp(-x))
    return v


def build_feature_map(payload: Dict[str, Any]) -> Dict[str, float]:
    """Menyusun kamus fitur lengkap dari payload pembacaan 4 sensor bau + SHT31."""
    rs = payload.get("rs_kohm") or [44.0, 38.0, 35.0, 52.5]
    r0 = payload.get("r0_kohm") or [44.0, 38.0, 35.0, 52.5]
    v_adc = payload.get("v_adc") or [0.45, 0.51, 0.54, 0.39]

    def _get(arr, i, default):
        try:
            val = float(arr[i])
            return val if math.isfinite(val) else default
        except Exception:
            return default

    names = ("mq135", "mq3b", "tgs2602", "tgs2620")
    r0_defs = (44.0, 38.0, 35.0, 52.5)
    fmap: Dict[str, float] = {}
    rs_vals: List[float] = []

    for i, nm in enumerate(names):
        r0_i = max(0.5, _get(r0, i, r0_defs[i]))
        rs_i = max(0.05, _get(rs, i, r0_i))
        va_i = max(0.0, _get(v_adc, i, 0.0))
        ratio = _clamp(rs_i / r0_i, 0.005, 5.0)
        y_rel = _clamp((r0_i - rs_i) / r0_i, -0.35, 0.995)
        log_r = math.log10(ratio)

        rs_vals.append(rs_i)
        fmap[f"{nm}_rs"] = rs_i
        fmap[f"{nm}_r0"] = r0_i
        fmap[f"{nm}_v_adc"] = va_i
        fmap[f"{nm}_rs_r0"] = ratio
        fmap[f"{nm}_y"] = y_rel
        fmap[f"{nm}_log_rs_r0"] = log_r

    # Rasio lintas sensor (log10) untuk memisahkan profil NH3/H2S/Etanol/VOC
    fmap["ratio_mq135_mq3b"] = math.log10(rs_vals[0] / max(0.05, rs_vals[1]))
    fmap["ratio_tgs2602_tgs2620"] = math.log10(rs_vals[2] / max(0.05, rs_vals[3]))
    fmap["ratio_mq135_tgs2602"] = math.log10(rs_vals[0] / max(0.05, rs_vals[2]))
    fmap["ratio_mq3b_tgs2620"] = math.log10(rs_vals[1] / max(0.05, rs_vals[3]))

    # Kovariat suhu & kelembapan ruang sensor (SHT31)
    fmap["t_cell_c"] = float(payload.get("t_cell_c", 22.0))
    fmap["rh_cell_pct"] = float(payload.get("rh_cell_pct", 78.0))
    return fmap


def _standardize(x: List[float], scaler: Optional[Dict[str, Any]]) -> List[float]:
    if not isinstance(scaler, dict):
        return list(x)
    means = scaler.get("mean")
    scales = scaler.get("scale")
    if not isinstance(means, list) or not isinstance(scales, list):
        return list(x)
    out: List[float] = []
    for i, val in enumerate(x):
        m = float(means[i]) if i < len(means) else 0.0
        s = float(scales[i]) if i < len(scales) else 1.0
        if abs(s) < 1e-9:
            s = 1.0
        out.append((val - m) / s)
    return out


def _eval_tree(node: Dict[str, Any], x: List[float], n_classes: int) -> List[float]:
    cur = node
    depth_guard = 0
    while isinstance(cur, dict) and depth_guard < 64:
        depth_guard += 1
        if "left" in cur and "right" in cur and "feature" in cur and "threshold" in cur:
            fidx = int(cur["feature"])
            thr = float(cur["threshold"])
            fval = x[fidx] if 0 <= fidx < len(x) else 0.0
            cur = cur["left"] if fval <= thr else cur["right"]
        else:
            break
    vals = cur.get("probs") or cur.get("value") if isinstance(cur, dict) else None
    if isinstance(vals, list) and vals:
        floats = [max(0.0, float(v)) for v in vals]
        tot = sum(floats)
        if tot > 1e-12:
            return [v / tot for v in floats]
    return [1.0 / max(1, n_classes)] * max(1, n_classes)


class LoadedModel:
    """Wrapper terpadu untuk satu file model ML yang aktif."""

    def __init__(self, model_id: str, path: str, rel_path: str):
        self.model_id = model_id
        self.path = path
        self.rel_path = rel_path
        self.mtime = os.path.getmtime(path) if os.path.isfile(path) else 0.0
        self.ext = os.path.splitext(path)[1].lower()
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.architecture = self.ext.lstrip(".")
        self.description = ""
        self.classes: List[str] = list(DEFAULT_CLASSES)
        self.feature_names: List[str] = list(DEFAULT_FEATURE_ORDER_10)
        self.metrics: Dict[str, Any] = {}
        self.load_error: Optional[str] = None

        self._json_spec: Optional[Dict[str, Any]] = None
        self._py_mod: Any = None
        self._sk_model: Any = None
        self._onnx_sess: Any = None
        self._tflite_interp: Any = None
        self._tflite_backend: str = ""
        self._load()

    def _load(self):
        try:
            if self.ext == ".json":
                with open(self.path, "r", encoding="utf-8") as f:
                    spec = json.load(f)
                if not isinstance(spec, dict):
                    raise ValueError("Root JSON harus berupa objek")
                mtype = str(spec.get("model_type") or spec.get("architecture") or spec.get("type") or "").lower()
                if mtype not in ("mlp", "logistic_regression", "linear", "random_forest", "decision_tree", "knn"):
                    raise ValueError(f"model_type '{mtype}' tidak dikenali")
                self._json_spec = spec
                self.name = str(spec.get("name") or self.name)
                self.architecture = mtype
                self.description = str(spec.get("description") or "")
                if isinstance(spec.get("classes"), list) and spec["classes"]:
                    self.classes = [str(c) for c in spec["classes"]]
                if isinstance(spec.get("feature_names"), list) and spec["feature_names"]:
                    self.feature_names = [str(c) for c in spec["feature_names"]]
                if isinstance(spec.get("metrics"), dict):
                    self.metrics = spec["metrics"]

            elif self.ext == ".py":
                mod_name = f"sim_user_ml_{abs(hash((self.path, self.mtime)))}"
                spec = importlib.util.spec_from_file_location(mod_name, self.path)
                if spec is None or spec.loader is None:
                    raise RuntimeError("Gagal membuat loader modul Python")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                if not callable(getattr(mod, "predict", None)):
                    raise AttributeError("Modul Python harus mendefinisikan fungsi predict(features: dict) -> dict")
                self._py_mod = mod
                info = getattr(mod, "MODEL_INFO", None)
                if isinstance(info, dict):
                    self.name = str(info.get("name") or self.name)
                    self.architecture = str(info.get("architecture") or "python-plugin")
                    self.description = str(info.get("description") or "")
                    if isinstance(info.get("classes"), list) and info["classes"]:
                        self.classes = [str(c) for c in info["classes"]]
                    if isinstance(info.get("feature_names"), list) and info["feature_names"]:
                        self.feature_names = [str(c) for c in info["feature_names"]]
                    if isinstance(info.get("metrics"), dict):
                        self.metrics = info["metrics"]
                else:
                    self.architecture = "python-plugin"

            elif self.ext in (".pkl", ".joblib"):
                obj = None
                if self.ext == ".joblib":
                    try:
                        import joblib  # type: ignore
                        obj = joblib.load(self.path)
                    except ImportError as exc:
                        raise ImportError(
                            "Paket 'joblib' belum terpasang di Python ini. Pasang `pip install joblib scikit-learn` "
                            "atau ekspor model ke format `.json` / `.py`."
                        ) from exc
                else:
                    try:
                        with open(self.path, "rb") as f:
                            obj = pickle.load(f)
                    except ModuleNotFoundError as exc:
                        raise ImportError(
                            f"Dependensi model tidak ditemukan ({exc}). Pasang paket terkait "
                            "atau ekspor model ke format `.json` / `.py`."
                        ) from exc
                # Bisa berupa estimator langsung atau dict {"model": est, "classes": [...], "feature_names": [...]}
                if isinstance(obj, dict) and "model" in obj:
                    self._sk_model = obj["model"]
                    if isinstance(obj.get("classes"), list):
                        self.classes = [str(c) for c in obj["classes"]]
                    if isinstance(obj.get("feature_names"), list):
                        self.feature_names = [str(c) for c in obj["feature_names"]]
                    if isinstance(obj.get("metrics"), dict):
                        self.metrics = obj["metrics"]
                    self.name = str(obj.get("name") or self.name)
                    self.description = str(obj.get("description") or "")
                else:
                    self._sk_model = obj
                    if hasattr(obj, "classes_"):
                        self.classes = [str(c) for c in list(obj.classes_)]
                    if hasattr(obj, "feature_names_in_"):
                        self.feature_names = [str(c) for c in list(obj.feature_names_in_)]
                    elif hasattr(obj, "n_features_in_"):
                        nf = int(obj.n_features_in_)
                        if nf == 4:
                            self.feature_names = list(DEFAULT_FEATURE_ORDER_4)
                        elif nf == 6:
                            self.feature_names = list(DEFAULT_FEATURE_ORDER_6)
                        else:
                            self.feature_names = list(DEFAULT_FEATURE_ORDER_10[:nf])
                self.architecture = type(self._sk_model).__name__

            elif self.ext == ".tflite":
                # 1. Utamakan interpreter resmi (ai_edge_litert / tflite_runtime / tensorflow.lite) bila terpasang
                interp = None
                backend = ""
                for mod_name, attr_path in (
                    ("ai_edge_litert.interpreter", ("Interpreter",)),
                    ("tflite_runtime.interpreter", ("Interpreter",)),
                    ("tensorflow", ("lite", "Interpreter")),
                ):
                    try:
                        m = __import__(mod_name, fromlist=[attr_path[-1]])
                        cls_obj = m
                        for a in attr_path:
                            cls_obj = getattr(cls_obj, a)
                        interp = cls_obj(model_path=self.path)
                        interp.allocate_tensors()
                        backend = "official"
                        break
                    except Exception:
                        interp = None
                # 2. Fallback otomatis ke interpreter FlatBuffers TFL3 murni Python (nol dependensi)
                if interp is None:
                    interp = PureTFLiteInterpreter(self.path)
                    backend = "pure-tfl3"
                self._tflite_interp = interp
                self._tflite_backend = backend

                in_dim = 0
                if backend == "official":
                    in_det = interp.get_input_details()[0]
                    in_dim = int(in_det["shape"][-1])
                else:
                    in_dim = interp.get_input_dim()

                if in_dim == 4:
                    self.feature_names = list(DEFAULT_FEATURE_ORDER_4)
                elif in_dim == 6:
                    self.feature_names = list(DEFAULT_FEATURE_ORDER_6)
                elif in_dim > 0:
                    self.feature_names = list(DEFAULT_FEATURE_ORDER_10[:in_dim])

                kb = os.path.getsize(self.path) / 1024.0
                self.architecture = f"tflite ({backend})"
                self.description = (
                    f"Model biner TensorFlow Lite (FlatBuffers TFL3, {kb:.1f} KB, input={in_dim} fitur). "
                    "Siap diuji di simulator dan siap di-deploy ke ESP32 via TFLite Micro."
                )

                # Baca sidecar metadata opsional `<file>.tflite.meta.json` bila tersedia
                meta_sidecar = self.path + ".meta.json"
                if os.path.isfile(meta_sidecar):
                    with open(meta_sidecar, "r", encoding="utf-8") as mf:
                        ms = json.load(mf)
                    if isinstance(ms, dict):
                        if ms.get("name"):
                            self.name = str(ms["name"])
                        if ms.get("description"):
                            self.description = str(ms["description"])
                        if isinstance(ms.get("classes"), list) and ms["classes"]:
                            self.classes = [str(c) for c in ms["classes"]]
                        if isinstance(ms.get("feature_names"), list) and ms["feature_names"]:
                            self.feature_names = [str(c) for c in ms["feature_names"]]
                        if isinstance(ms.get("metrics"), dict):
                            self.metrics = ms["metrics"]

            elif self.ext == ".onnx":
                try:
                    import onnxruntime as ort  # type: ignore
                except ImportError as exc:
                    raise ImportError(
                        "Paket 'onnxruntime' belum terpasang. Pasang `pip install onnxruntime numpy` "
                        "atau ekspor model ke format `.json` / `.py`."
                    ) from exc
                self._onnx_sess = ort.InferenceSession(self.path, providers=["CPUExecutionProvider"])
                self.architecture = "onnx"
            else:
                raise ValueError(f"Ekstensi file model '{self.ext}' tidak didukung")
        except Exception as exc:
            self.load_error = str(exc)

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "id": self.model_id,
            "name": self.name,
            "file": self.rel_path,
            "ext": self.ext,
            "architecture": self.architecture,
            "description": self.description,
            "classes": list(self.classes),
            "feature_names": list(self.feature_names),
            "n_features": len(self.feature_names),
            "metrics": self.metrics,
            "ok": self.load_error is None,
            "error": self.load_error,
        }

    def predict(self, fmap: Dict[str, float]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if self.load_error is not None:
            return {
                "ok": False,
                "error": self.load_error,
                "class_id": 0,
                "class_name": "ERROR",
                "classes": self.classes,
                "probs": [0.0] * len(self.classes),
                "confidence": 0.0,
                "latency_ms": 0.0,
                "model_id": self.model_id,
                "model_name": self.name,
                "architecture": self.architecture,
            }

        x = [float(fmap.get(fn, 0.0)) for fn in self.feature_names]
        probs: List[float] = []
        class_id = 0
        class_name = self.classes[0] if self.classes else "Unknown"

        try:
            if self.ext == ".json" and self._json_spec is not None:
                spec = self._json_spec
                mtype = self.architecture
                xs = _standardize(x, spec.get("scaler"))
                n_cls = len(self.classes)

                if mtype == "mlp":
                    h = xs
                    for layer in spec.get("layers", []):
                        weights = layer["weights"]  # [out_dim][in_dim]
                        bias = layer["bias"]
                        act = layer.get("activation", "linear")
                        nxt: List[float] = []
                        for oi, w_row in enumerate(weights):
                            acc = float(bias[oi]) if oi < len(bias) else 0.0
                            for ii, w in enumerate(w_row):
                                if ii < len(h):
                                    acc += float(w) * h[ii]
                            nxt.append(_activate(acc, act))
                        h = nxt
                    probs = _softmax(h)

                elif mtype in ("logistic_regression", "linear"):
                    coef = spec["coef"]  # [n_classes][n_features]
                    intercept = spec["intercept"]
                    logits: List[float] = []
                    for ci, w_row in enumerate(coef):
                        acc = float(intercept[ci]) if ci < len(intercept) else 0.0
                        for fi, w in enumerate(w_row):
                            if fi < len(xs):
                                acc += float(w) * xs[fi]
                        logits.append(acc)
                    probs = _softmax(logits)

                elif mtype == "decision_tree":
                    probs = _eval_tree(spec["tree"], xs, n_cls)

                elif mtype == "random_forest":
                    trees = spec.get("trees", [])
                    acc_p = [0.0] * n_cls
                    for tr in trees:
                        tp = _eval_tree(tr, xs, n_cls)
                        for ci in range(min(n_cls, len(tp))):
                            acc_p[ci] += tp[ci]
                    nt = max(1, len(trees))
                    probs = [v / nt for v in acc_p]

                elif mtype == "knn":
                    k = max(1, int(spec.get("k", 5)))
                    samples = spec.get("samples", [])
                    dists: List[Tuple[float, int]] = []
                    for smp in samples:
                        sx = smp["x"]
                        lbl = int(smp["label"])
                        d2 = sum((xs[i] - float(sx[i])) ** 2 for i in range(min(len(xs), len(sx))))
                        dists.append((math.sqrt(d2), lbl))
                    dists.sort(key=lambda t: t[0])
                    votes = [0.0] * n_cls
                    for d, lbl in dists[:k]:
                        if 0 <= lbl < n_cls:
                            votes[lbl] += 1.0 / (d + 1e-4)
                    tot = sum(votes)
                    probs = [v / tot for v in votes] if tot > 1e-12 else [1.0 / n_cls] * n_cls

            elif self.ext == ".py" and self._py_mod is not None:
                res = self._py_mod.predict(dict(fmap))
                if not isinstance(res, dict):
                    raise ValueError("Fungsi predict() harus mengembalikan dict")
                raw_probs = res.get("probs")
                if isinstance(raw_probs, dict):
                    probs = [max(0.0, float(raw_probs.get(c, 0.0))) for c in self.classes]
                    tot = sum(probs)
                    if tot > 1e-12:
                        probs = [p / tot for p in probs]
                elif isinstance(raw_probs, list):
                    probs = [max(0.0, float(p)) for p in raw_probs]
                    tot = sum(probs)
                    if tot > 1e-12:
                        probs = [p / tot for p in probs]
                else:
                    probs = [0.0] * len(self.classes)
                    cid = int(res.get("class_id", 0))
                    if 0 <= cid < len(probs):
                        probs[cid] = 1.0

            elif self.ext in (".pkl", ".joblib") and self._sk_model is not None:
                if hasattr(self._sk_model, "predict_proba"):
                    p_arr = self._sk_model.predict_proba([x])[0]
                    probs = [float(v) for v in p_arr]
                else:
                    pred = self._sk_model.predict([x])[0]
                    probs = [0.0] * len(self.classes)
                    if isinstance(pred, (int, float)) and 0 <= int(pred) < len(probs):
                        probs[int(pred)] = 1.0
                    elif str(pred) in self.classes:
                        probs[self.classes.index(str(pred))] = 1.0

            elif self.ext == ".tflite" and self._tflite_interp is not None:
                if self._tflite_backend == "official":
                    import numpy as np  # type: ignore
                    in_det = self._tflite_interp.get_input_details()[0]
                    out_det = self._tflite_interp.get_output_details()[0]
                    arr = np.asarray([x], dtype=in_det["dtype"])
                    self._tflite_interp.set_tensor(in_det["index"], arr)
                    self._tflite_interp.invoke()
                    raw_out = self._tflite_interp.get_tensor(out_det["index"])[0]
                    flat = [float(v) for v in raw_out]
                else:
                    flat = [float(v) for v in self._tflite_interp.invoke(x)]
                if flat and (min(flat) < -1e-4 or abs(sum(flat) - 1.0) > 0.05):
                    probs = _softmax(flat)
                else:
                    tot = sum(max(0.0, v) for v in flat) or 1.0
                    probs = [max(0.0, v) / tot for v in flat]

            elif self.ext == ".onnx" and self._onnx_sess is not None:
                import numpy as np  # type: ignore
                inp = self._onnx_sess.get_inputs()[0]
                arr = np.asarray([x], dtype=np.float32)
                outs = self._onnx_sess.run(None, {inp.name: arr})
                if len(outs) >= 2 and isinstance(outs[1], list) and isinstance(outs[1][0], dict):
                    pdict = outs[1][0]
                    probs = [float(pdict.get(i, pdict.get(c, 0.0))) for i, c in enumerate(self.classes)]
                else:
                    flat = [float(v) for v in outs[0][0]]
                    probs = _softmax(flat) if (min(flat) < 0.0 or abs(sum(flat) - 1.0) > 0.05) else flat

            if not probs:
                probs = [1.0 / max(1, len(self.classes))] * max(1, len(self.classes))
            class_id = max(range(len(probs)), key=lambda i: probs[i])
            class_name = self.classes[class_id] if class_id < len(self.classes) else f"Kelas-{class_id}"
            conf = float(probs[class_id]) if class_id < len(probs) else 0.0
            lat_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "ok": True,
                "error": None,
                "class_id": class_id,
                "class_name": class_name,
                "classes": list(self.classes),
                "probs": [round(float(p), 5) for p in probs],
                "confidence": round(conf, 5),
                "latency_ms": round(lat_ms, 3),
                "model_id": self.model_id,
                "model_name": self.name,
                "architecture": self.architecture,
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": f"Galat inferensi: {exc}",
                "class_id": 0,
                "class_name": "ERROR",
                "classes": list(self.classes),
                "probs": [0.0] * len(self.classes),
                "confidence": 0.0,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "model_id": self.model_id,
                "model_name": self.name,
                "architecture": self.architecture,
            }


class MLModelManager:
    """Manajer penemuan, hot-reload, unggah, dan inferensi model ML pada folder testing/ml_4sensor/."""

    def __init__(self, testing_ml_dir: str):
        self.root_dir = os.path.abspath(testing_ml_dir)
        self.models_dir = os.path.join(self.root_dir, "models")
        self._cache: Dict[str, LoadedModel] = {}
        self.active_model_id: Optional[str] = None
        self.last_inference: Optional[Dict[str, Any]] = None
        self.refresh_models()

    def _is_candidate_file(self, fname: str, fpath: str) -> bool:
        if not os.path.isfile(fpath) or fname.startswith("."):
            return False
        ext = os.path.splitext(fname)[1].lower()
        if ext not in SUPPORTED_EXTS:
            return False
        if ext == ".json":
            if fname in IGNORED_JSON_NAMES or fname.endswith(".meta.json"):
                return False
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    head = json.load(f)
                return isinstance(head, dict) and any(k in head for k in ("model_type", "architecture", "type"))
            except Exception:
                return False
        if ext == ".py":
            if fname in IGNORED_PY_NAMES:
                return False
            return True
        return True

    def refresh_models(self) -> List[Dict[str, Any]]:
        """Memindai ulang testing/ml_4sensor/ & testing/ml_4sensor/models/ dan hot-reload bila file berubah."""
        found: Dict[str, Tuple[str, str]] = {}
        scan_dirs = [self.root_dir, self.models_dir]

        for sdir in scan_dirs:
            if not os.path.isdir(sdir):
                continue
            for fname in sorted(os.listdir(sdir)):
                fpath = os.path.join(sdir, fname)
                if not self._is_candidate_file(fname, fpath):
                    continue
                rel = os.path.relpath(fpath, self.root_dir).replace("\\", "/")
                found[rel] = (fpath, rel)

        # Hapus cache yang filenya sudah dihapus
        for mid in list(self._cache.keys()):
            if mid not in found:
                del self._cache[mid]

        # Muat baru atau reload bila mtime berubah
        for mid, (fpath, rel) in found.items():
            mtime = os.path.getmtime(fpath)
            cached = self._cache.get(mid)
            if cached is None or abs(cached.mtime - mtime) > 1e-4:
                self._cache[mid] = LoadedModel(model_id=mid, path=fpath, rel_path=rel)

        # Pilih model default (prioritas default_enose_mlp.json di root)
        if self.active_model_id not in self._cache:
            preferred = [
                "default_enose_mlp.json",
                "models/default_enose_mlp.json",
            ]
            chosen = None
            for pref in preferred:
                if pref in self._cache and self._cache[pref].load_error is None:
                    chosen = pref
                    break
            if chosen is None:
                valid = [k for k, m in self._cache.items() if m.load_error is None]
                chosen = valid[0] if valid else (next(iter(self._cache.keys()), None))
            self.active_model_id = chosen

        return self.list_models()

    def list_models(self) -> List[Dict[str, Any]]:
        ordered_keys = sorted(
            self._cache.keys(),
            key=lambda k: (0 if "default_enose_mlp" in k else 1, k),
        )
        return [self._cache[k].to_metadata() for k in ordered_keys]

    def select_model(self, model_id: str) -> Tuple[bool, str]:
        self.refresh_models()
        if model_id in self._cache:
            self.active_model_id = model_id
            m = self._cache[model_id]
            if m.load_error:
                return (False, f"Model '{model_id}' dipilih namun gagal dimuat: {m.load_error}")
            return (True, f"Model aktif diganti ke '{m.name}' ({m.rel_path})")
        return (False, f"Model '{model_id}' tidak ditemukan di testing/ml_4sensor/")

    def save_uploaded_model(self, filename: str, raw_bytes: bytes) -> Tuple[bool, str, Optional[str]]:
        """Menyimpan file model unggahan ke testing/ml_4sensor/models/ dan langsung mengaktifkannya."""
        base = os.path.basename(filename or "").strip()
        if not base:
            return (False, "Nama file model kosong", None)
        ext = os.path.splitext(base)[1].lower()
        if ext not in SUPPORTED_EXTS:
            return (False, f"Ekstensi '{ext}' tidak didukung. Gunakan: {', '.join(SUPPORTED_EXTS)}", None)
        if base in IGNORED_JSON_NAMES or base in IGNORED_PY_NAMES:
            return (False, f"Nama file '{base}' dipesan oleh sistem, silakan gunakan nama lain.", None)
        safe_stem = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.splitext(base)[0])
        safe_name = f"{safe_stem}{ext}"
        os.makedirs(self.models_dir, exist_ok=True)
        dest_path = os.path.join(self.models_dir, safe_name)
        with open(dest_path, "wb") as f:
            f.write(raw_bytes)
        self.refresh_models()
        rel_id = f"models/{safe_name}"
        if rel_id not in self._cache:
            # Hapus bila ternyata JSON tidak punya model_type
            try:
                os.remove(dest_path)
            except OSError:
                pass
            return (
                False,
                "File JSON tidak memiliki kunci 'model_type' ('mlp', 'logistic_regression', 'random_forest', 'decision_tree', 'knn').",
                None,
            )
        m = self._cache[rel_id]
        self.active_model_id = rel_id
        if m.load_error:
            return (False, f"File tersimpan di {rel_id}, tetapi gagal dimuat: {m.load_error}", rel_id)
        return (True, f"Model '{m.name}' berhasil diunggah ke testing/ml_4sensor/{rel_id} dan diaktifkan!", rel_id)

    def get_active_model(self) -> Optional[LoadedModel]:
        # Cek mtime cepat agar perubahan file langsung aktif tanpa restart
        if self.active_model_id and self.active_model_id in self._cache:
            m = self._cache[self.active_model_id]
            if os.path.isfile(m.path):
                cur_mtime = os.path.getmtime(m.path)
                if abs(cur_mtime - m.mtime) > 1e-4:
                    self._cache[self.active_model_id] = LoadedModel(m.model_id, m.path, m.rel_path)
            else:
                self.refresh_models()
        else:
            self.refresh_models()
        return self._cache.get(self.active_model_id) if self.active_model_id else None

    def infer(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        model = self.get_active_model()
        fmap = build_feature_map(payload)
        if model is None:
            res = {
                "ok": False,
                "error": "Tidak ada file model ML di folder testing/ml_4sensor/",
                "class_id": 0,
                "class_name": "NO_MODEL",
                "classes": list(DEFAULT_CLASSES),
                "probs": [0.0] * len(DEFAULT_CLASSES),
                "confidence": 0.0,
                "latency_ms": 0.0,
                "model_id": "",
                "model_name": "Tidak Ada Model",
                "architecture": "none",
                "features": fmap,
                "gas_valid": bool(payload.get("gas_valid", True)),
                "sht_valid": bool(payload.get("sht_valid", True)),
            }
            self.last_inference = res
            return res

        res = model.predict(fmap)
        res["features"] = {k: round(v, 4) for k, v in fmap.items()}
        res["gas_valid"] = bool(payload.get("gas_valid", True))
        res["sht_valid"] = bool(payload.get("sht_valid", True))
        res["metrics"] = model.metrics
        self.last_inference = res
        return res

    def get_status(self) -> Dict[str, Any]:
        models = self.refresh_models()
        active = self.get_active_model()
        return {
            "active_model_id": self.active_model_id,
            "active_model": active.to_metadata() if active else None,
            "models": models,
            "last_inference": self.last_inference,
            "drop_folder": "testing/ml_4sensor/ (atau testing/ml_4sensor/models/)",
            "supported_exts": list(SUPPORTED_EXTS),
        }
