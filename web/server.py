#!/usr/bin/env python3
"""
server.py - Server Web Kanvas Pengkabelan + Serial Monitor + Tab Testing ESP32

Menyajikan kanvas putih interaktif (index.html), katalog komponen, preset rangkaian lengkap,
auto-discovery modul uji di folder testing/, dan API simulasi langsung ke firmware C.
"""

import atexit
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(WEB_DIR)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from engine.components import COMPONENT_CATALOG, list_catalog
from engine.esp32_runtime import DEFAULT_LIB_PATH, Esp32Simulator
from engine.ml_runner import MLModelManager

PRESET_FULL_PATH = os.path.join(ROOT_DIR, "diagrams", "milk_enose_full.json")
TESTING_DIR = os.path.join(ROOT_DIR, "testing")
ESP_IDF_SIM_DIR = os.path.join(ROOT_DIR, "esp_idf_sim")
INDEX_HTML_PATH = os.path.join(WEB_DIR, "index.html")

# Direktori sementara unik per-proses untuk salinan .so berversi agar Linux dlopen()
# benar-benar memuat biner baru ke RAM tanpa perlu restart server.py
_HOT_RELOAD_DIR = tempfile.mkdtemp(prefix="sim_esp32_so_")
atexit.register(lambda: shutil.rmtree(_HOT_RELOAD_DIR, ignore_errors=True))
_SOURCE_EXTS = (".ino", ".cpp", ".cc", ".c", ".h", ".hpp")


def _newest_source_mtime(dir_path: str) -> float:
    """Mengembalikan mtime terbaru dari berkas sumber di dir_path & esp_idf_sim/."""
    newest = 0.0
    if os.path.isdir(dir_path):
        for fname in os.listdir(dir_path):
            if fname == "Makefile" or fname.endswith(_SOURCE_EXTS):
                fpath = os.path.join(dir_path, fname)
                if os.path.isfile(fpath):
                    newest = max(newest, os.path.getmtime(fpath))
    if os.path.isdir(ESP_IDF_SIM_DIR):
        for root, _, files in os.walk(ESP_IDF_SIM_DIR):
            for fname in files:
                if fname.endswith(_SOURCE_EXTS):
                    fpath = os.path.join(root, fname)
                    newest = max(newest, os.path.getmtime(fpath))
    return newest


def discover_tests() -> List[Dict[str, Any]]:
    """Memindai folder testing/*/ yang memiliki meta.json + (lib*.so atau Makefile)."""
    items: List[Dict[str, Any]] = []
    if not os.path.isdir(TESTING_DIR):
        return items
    for name in sorted(os.listdir(TESTING_DIR)):
        tdir = os.path.join(TESTING_DIR, name)
        meta_path = os.path.join(tdir, "meta.json")
        if not os.path.isdir(tdir) or not os.path.isfile(meta_path):
            continue
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            lib_file = meta.get("lib", f"lib{name}_fw.so")
            lib_path = os.path.join(tdir, lib_file)
            makefile_path = os.path.join(tdir, "Makefile")
            diag_path = os.path.join(tdir, "diagram.json")
            if os.path.isfile(lib_path) or os.path.isfile(makefile_path):
                items.append({
                    "id": meta.get("id", name),
                    "mode": f"testing/{meta.get('id', name)}",
                    "name": meta.get("name", name),
                    "description": meta.get("description", ""),
                    "lib_path": lib_path,
                    "diagram_path": diag_path if os.path.isfile(diag_path) else None,
                    "default_env": meta.get("default_env"),
                })
        except Exception:
            continue
    return items


class SimSession:
    """Menyimpan 1 sesi aktif Esp32Simulator (firmware utama atau testing/*) + Serial Monitor."""

    def __init__(self):
        self.lock = threading.Lock()
        self.serial_buf: List[Dict[str, Any]] = []
        self.serial_seq: int = 0
        self.max_lines: int = 600
        self.mode: str = "main"
        self.mode_name: str = "Firmware Utama (E-Nose 4 Kanal)"
        self.last_diagram: Optional[Dict[str, Any]] = None
        self.main_diagram: Optional[Dict[str, Any]] = None
        self.active_lib_path: str = DEFAULT_LIB_PATH
        self.active_default_env: Optional[Dict[str, Any]] = None
        self.active_pid_cfg: Optional[Dict[str, Any]] = None
        self.active_run_owner: Optional[str] = None
        self.last_auto_step_ts: float = 0.0
        self._tft_png_cache: Dict[str, tuple] = {}
        self._loaded_so_cache: Dict[str, Tuple[float, str]] = {}
        self._so_gen: int = 0
        self._train_lock = threading.Lock()
        self.ml_manager = MLModelManager(os.path.join(TESTING_DIR, "ml_4sensor"))

        load_path, _, _ = self._ensure_fresh_lib(DEFAULT_LIB_PATH)
        self.sim = self._create_sim(load_path, {"parts": [], "connections": []})
        self._emit("SYS", "Serial Monitor 115200 baud siap. Auto-compile & hot-reload aktif - edit .ino lalu klik Reset/Jalankan!")

    def _http_handler(self, path: str, body: str) -> Tuple[int, str]:
        if path == "/api/v1/ml_infer":
            try:
                payload = json.loads(body) if body else {}
            except Exception as exc:
                return (400, json.dumps({"ok": False, "error": f"JSON tidak valid: {exc}"}))
            res = self.ml_manager.infer(payload)
            return (200, json.dumps(res, ensure_ascii=False))
        if hasattr(self, "sim") and self.sim is not None:
            if self.sim.web_online:
                return self.sim._default_web_mock(path, body)
            return (-7, "")
        return (404, '{"error":"not_found"}')

    def _create_sim(
        self,
        lib_path: str,
        diagram: Dict[str, Any],
        default_env: Optional[Dict[str, Any]] = None,
    ) -> Esp32Simulator:
        sim = Esp32Simulator(
            diagram=diagram,
            milk_class="baik",
            lib_path=lib_path,
            http_handler=self._http_handler,
            seed=2026,
            default_env=default_env,
        )
        sim.on_log = self._append_fw_log
        sim.web_online = True
        return sim

    def _ensure_fresh_lib(self, lib_path: str, force_build: bool = False) -> Tuple[str, bool, bool]:
        """
        Otomatis menjalankan `make` jika berkas sumber (.ino/.cpp/.c/.h) lebih baru daripada .so,
        lalu menyalin .so ke path berversi unik agar Linux dlopen() benar-benar memuat versi baru.
        Mengembalikan (path_muat, build_sukses, ada_biner_baru).
        """
        dir_path = os.path.dirname(os.path.abspath(lib_path))
        makefile = os.path.join(dir_path, "Makefile")
        rel_dir = os.path.relpath(dir_path, ROOT_DIR)
        so_exists = os.path.isfile(lib_path)
        so_mtime = os.path.getmtime(lib_path) if so_exists else 0.0
        src_mtime = _newest_source_mtime(dir_path)

        rebuilt_ok = True
        need_build = force_build or (not so_exists) or (src_mtime > so_mtime + 1e-3)
        if need_build and os.path.isfile(makefile):
            self._emit("BOOT", f"[BUILD] Perubahan kode terdeteksi di {rel_dir}/ -> mengompilasi ulang...")
            cmd = ["make", "-C", dir_path, "clean", "all"]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
                if proc.returncode != 0:
                    rebuilt_ok = False
                    self._emit("ERR", f"[BUILD] Kompilasi {rel_dir}/ GAGAL (kode {proc.returncode}):")
                    err_text = (proc.stderr or proc.stdout or "").strip()
                    for ln in err_text.splitlines()[:14]:
                        if ln.strip():
                            self._emit("ERR", f"  {ln}")
                else:
                    self._emit("INFO", f"[BUILD] Kompilasi {rel_dir}/ berhasil (0 galat) - memuat biner terbaru ke RAM!")
            except Exception as exc:
                rebuilt_ok = False
                self._emit("ERR", f"[BUILD] Gagal menjalankan make di {rel_dir}/: {exc}")

        if not os.path.isfile(lib_path):
            return (lib_path, False, False)

        new_mtime = os.path.getmtime(lib_path)
        cached = self._loaded_so_cache.get(lib_path)
        if cached and abs(cached[0] - new_mtime) < 1e-4 and os.path.isfile(cached[1]):
            return (cached[1], rebuilt_ok, False)

        # Salin ke nama unik per-generasi agar dlopen() tidak mengembalikan handle cache lama
        self._so_gen += 1
        stem = os.path.splitext(os.path.basename(lib_path))[0]
        copy_path = os.path.join(_HOT_RELOAD_DIR, f"{stem}_g{self._so_gen}.so")
        shutil.copy2(lib_path, copy_path)
        self._loaded_so_cache[lib_path] = (new_mtime, copy_path)
        return (copy_path, rebuilt_ok, True)

    def _emit(self, level: str, text: str):
        self.serial_seq += 1
        self.serial_buf.append({"seq": self.serial_seq, "level": level, "text": text})
        if len(self.serial_buf) > self.max_lines:
            self.serial_buf = self.serial_buf[-self.max_lines:]

    def _append_fw_log(self, line: str):
        lvl = "ERR" if ("GALAT" in line or "NACK" in line or "gagal" in line.lower()) else "FW"
        self._emit(lvl, line)

    def _since(self, cursor: int) -> Dict[str, Any]:
        lines = [item for item in self.serial_buf if item["seq"] > cursor]
        return {"cursor": self.serial_seq, "lines": lines, "mode": self.mode, "mode_name": self.mode_name}

    def _load_full_preset(self) -> Dict[str, Any]:
        with open(PRESET_FULL_PATH, "r", encoding="utf-8") as f:
            return json.load(f)

    def switch_mode(self, mode: str, diagram: Optional[Dict[str, Any]] = None, cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            self.active_run_owner = None
            prev_mode = self.mode
            if (
                prev_mode == "main"
                and isinstance(diagram, dict)
                and diagram.get("parts")
                and diagram.get("connections")
            ):
                self.main_diagram = diagram

            target_diag = diagram
            if mode == "main":
                self.mode = "main"
                self.mode_name = "Firmware Utama (E-Nose 4 Kanal)"
                # Gunakan diagram yang dikirim bila sudah berkabel; jika kembali dari testing/*, pulihkan main_diagram berkabel atau Preset Lengkap
                if isinstance(target_diag, dict) and target_diag.get("parts") and target_diag.get("connections"):
                    use_diag = target_diag
                elif self.main_diagram and self.main_diagram.get("parts") and self.main_diagram.get("connections"):
                    use_diag = self.main_diagram
                else:
                    use_diag = self._load_full_preset()
                self.main_diagram = use_diag
                self.last_diagram = use_diag
                self.active_lib_path = DEFAULT_LIB_PATH
                self.active_default_env = None
                self.active_pid_cfg = None
                self._tft_png_cache.clear()
                load_path, _, _ = self._ensure_fresh_lib(DEFAULT_LIB_PATH)
                self.sim = self._create_sim(load_path, use_diag)
                self._emit("BOOT", "--- Pindah ke Firmware Utama (E-Nose 4 Kanal - ESP32-WROOM-32E-N8) ---")
                self.sim.step(1)
                snap = self.sim.get_snapshot()
                self._emit_wiring_summary(snap)
                out = self._since(cursor)
                out["snapshot"] = snap
                out["diagram"] = use_diag
                return out

            tests = {t["mode"]: t for t in discover_tests()}
            if mode not in tests:
                self._emit("ERR", f"Mode testing tidak ditemukan: {mode}")
                out = self._since(cursor)
                out["snapshot"] = self.sim.get_snapshot()
                return out

            tinfo = tests[mode]
            loaded_diag = None
            if tinfo["diagram_path"]:
                with open(tinfo["diagram_path"], "r", encoding="utf-8") as f:
                    loaded_diag = json.load(f)
            use_diag = loaded_diag if loaded_diag is not None else (target_diag or {"parts": [], "connections": []})
            self.last_diagram = use_diag

            self.mode = tinfo["mode"]
            self.mode_name = f"Testing: {tinfo['name']}"
            self.active_lib_path = tinfo["lib_path"]
            self.active_default_env = tinfo.get("default_env") if isinstance(tinfo.get("default_env"), dict) else None
            self.active_pid_cfg = None
            self._emit("BOOT", f"--- Memuat Firmware Uji: {tinfo['name']} ({tinfo['mode']}) ---")
            if self.mode == "testing/ml_4sensor":
                ml_st = self.ml_manager.get_status()
                am = ml_st.get("active_model")
                if am:
                    self._emit(
                        "INFO",
                        f"[ML] Model aktif: {am['name']} ({am['file']}) | {len(ml_st['models'])} model ditemukan di testing/ml_4sensor/"
                    )
            self._tft_png_cache.clear()
            load_path, _, _ = self._ensure_fresh_lib(self.active_lib_path)
            self.sim = self._create_sim(load_path, use_diag, default_env=self.active_default_env)
            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            if self.mode == "testing/ml_4sensor":
                out["ml_status"] = self.ml_manager.get_status()
            if loaded_diag is not None:
                out["diagram"] = loaded_diag
            return out

    def get_ml_status(self) -> Dict[str, Any]:
        with self.lock:
            return self.ml_manager.get_status()

    def select_ml_model(self, model_id: str, cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            ok, msg = self.ml_manager.select_model(model_id)
            self._emit("INFO" if ok else "ERR", f"[ML] {msg}")
            if ok and self.mode == "testing/ml_4sensor" and self.sim.sim_time_s > 0:
                self.sim.step(1)
                self._tft_png_cache.clear()
            out = self._since(cursor)
            out["ok"] = ok
            out["message"] = msg
            out["ml_status"] = self.ml_manager.get_status()
            out["snapshot"] = self.sim.get_snapshot()
            return out

    def upload_ml_model(self, filename: str, content_b64: str, cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            try:
                raw_bytes = base64.b64decode(content_b64 or "", validate=False)
            except Exception as exc:
                msg = f"Gagal mendekode file model: {exc}"
                self._emit("ERR", f"[ML] {msg}")
                out = self._since(cursor)
                out["ok"] = False
                out["message"] = msg
                out["ml_status"] = self.ml_manager.get_status()
                out["snapshot"] = self.sim.get_snapshot()
                return out
            if len(raw_bytes) > 10 * 1024 * 1024:
                msg = "Ukuran file model melebihi batas 10 MB."
                self._emit("ERR", f"[ML] {msg}")
                out = self._since(cursor)
                out["ok"] = False
                out["message"] = msg
                out["ml_status"] = self.ml_manager.get_status()
                out["snapshot"] = self.sim.get_snapshot()
                return out
            ok, msg, _ = self.ml_manager.save_uploaded_model(filename, raw_bytes)
            self._emit("INFO" if ok else "ERR", f"[ML] {msg}")
            if ok and self.mode == "testing/ml_4sensor" and self.sim.sim_time_s > 0:
                self.sim.step(1)
                self._tft_png_cache.clear()
            out = self._since(cursor)
            out["ok"] = ok
            out["message"] = msg
            out["ml_status"] = self.ml_manager.get_status()
            out["snapshot"] = self.sim.get_snapshot()
            return out

    def train_ml_models(
        self,
        samples_per_class: int = 600,
        noise_profile: str = "realistic",
        epochs: int = 90,
        cursor: int = 0,
    ) -> Dict[str, Any]:
        if not self._train_lock.acquire(blocking=False):
            with self.lock:
                out = self._since(cursor)
                out["ok"] = False
                out["message"] = "Pelatihan model sedang berjalan, harap tunggu selesai."
                out["ml_status"] = self.ml_manager.get_status()
                out["snapshot"] = self.sim.get_snapshot()
                return out
        try:
            spc = max(40, min(2000, int(samples_per_class)))
            ep = max(30, min(200, int(epochs)))
            prof = str(noise_profile or "realistic").lower()
            if prof not in ("clean", "realistic", "heavy"):
                prof = "realistic"
            with self.lock:
                self._emit(
                    "BOOT",
                    f"[ML-TRAIN] Membangkitkan {spc * 4} sampel ({spc}/kelas, noise={prof}, epoch={ep}) & melatih MLP + LogReg + TFLite...",
                )
            from testing.ml_4sensor.train_model import run_training_pipeline

            summary = run_training_pipeline(
                samples_per_class=spc,
                noise_profile=prof,
                epochs=ep,
                seed=2026,
                verbose=False,
            )
            with self.lock:
                self.ml_manager.refresh_models()
                if self.mode == "testing/ml_4sensor" and self.sim.sim_time_s > 0:
                    self.sim.step(1)
                    self._tft_png_cache.clear()
                msg = (
                    f"Pelatihan selesai ({summary['elapsed_s']}s | {summary['total_samples']} sampel, noise={prof}): "
                    f"MLP={summary['mlp']['accuracy']*100:.1f}%, "
                    f"LogReg={summary['logreg']['accuracy']*100:.1f}%, "
                    f"TFLite={summary['tflite']['accuracy']*100:.1f}% ({summary['tflite']['size_bytes']/1024:.2f} KB)"
                )
                self._emit("INFO", f"[ML-TRAIN] {msg}")
                out = self._since(cursor)
                out["ok"] = True
                out["message"] = msg
                out["training"] = summary
                out["ml_status"] = self.ml_manager.get_status()
                out["snapshot"] = self.sim.get_snapshot()
                return out
        except Exception as exc:
            with self.lock:
                msg = f"Pelatihan model gagal: {exc}"
                self._emit("ERR", f"[ML-TRAIN] {msg}")
                out = self._since(cursor)
                out["ok"] = False
                out["message"] = msg
                out["ml_status"] = self.ml_manager.get_status()
                out["snapshot"] = self.sim.get_snapshot()
                return out
        finally:
            self._train_lock.release()

    def _apply_pid_cfg_locked(self, cfg: Dict[str, Any], process_now: bool = True):
        """Mengirim konfigurasi PID ke firmware melalui buffer RX Serial (UART0)."""
        if not isinstance(cfg, dict):
            return
        lines: List[str] = []
        if "setpoint" in cfg:
            lines.append(f"SET {float(cfg['setpoint']):.2f}")
        if all(k in cfg for k in ("kp", "ki", "kd")):
            lines.append(f"PID {float(cfg['kp']):.3f} {float(cfg['ki']):.3f} {float(cfg['kd']):.3f}")
        if "t_plate_max" in cfg:
            lines.append(f"PMAX {float(cfg['t_plate_max']):.1f}")
        if "enabled" in cfg:
            lines.append(f"RUN {1 if cfg['enabled'] else 0}")
        if lines:
            for i, ln in enumerate(lines):
                self.sim.send_serial(ln, process_now=(process_now and i == len(lines) - 1))
            self._tft_png_cache.clear()

    def update_pid(self, cfg: Dict[str, Any], cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            if isinstance(cfg, dict):
                merged = dict(self.active_pid_cfg or {})
                merged.update(cfg)
                self.active_pid_cfg = merged
                self._apply_pid_cfg_locked(cfg, process_now=True)
            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def update_env(self, env_cfg: Dict[str, Any], cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            if isinstance(env_cfg, dict):
                self.sim.plant.apply_env(env_cfg)
                if "web_online" in env_cfg:
                    self.sim.web_online = bool(env_cfg["web_online"])
                # Jika mode paparan langsung dan simulasi sedang diam, segarkan state chamber cepat agar terasa responsif
                if self.sim.plant.state.gas_mode == "direct" and self.sim.sim_time_s == 0:
                    st = self.sim.plant.state
                    for k, v in st.custom_gas_ppm.items():
                        st.gas_chamber_ppm[k] = float(v)
            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def sync_diagram(
        self,
        diagram: Dict[str, Any],
        cursor: int = 0,
        run_owner: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.lock:
            self.last_diagram = diagram
            if run_owner is not None:
                self.active_run_owner = run_owner
                self.last_auto_step_ts = 0.0
                load_path, _, changed = self._ensure_fresh_lib(self.active_lib_path)
                if changed:
                    prev_online = self.sim.web_online
                    self.sim = self._create_sim(load_path, diagram, default_env=self.active_default_env)
                    self.sim.web_online = prev_online
                    if self.active_pid_cfg:
                        self._apply_pid_cfg_locked(self.active_pid_cfg, process_now=True)
                    snap = self.sim.get_snapshot()
                    out = self._since(cursor)
                    out["snapshot"] = snap
                    return out
            if (
                self.mode == "main"
                and isinstance(diagram, dict)
                and diagram.get("parts")
                and diagram.get("connections")
            ):
                self.main_diagram = diagram
            self.sim.load_diagram(diagram, reboot=False)
            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def reset(
        self,
        diagram: Dict[str, Any],
        cursor: int = 0,
        run_owner: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.lock:
            self.last_diagram = diagram
            if run_owner is not None:
                self.active_run_owner = run_owner
                self.last_auto_step_ts = time.monotonic()
            self._emit("BOOT", f"--- rst:0x1 (POWERON_RESET) | {self.mode_name} ---")
            self._tft_png_cache.clear()
            load_path, _, changed = self._ensure_fresh_lib(self.active_lib_path)
            if changed:
                prev_online = self.sim.web_online
                self.sim = self._create_sim(load_path, diagram, default_env=self.active_default_env)
                self.sim.web_online = prev_online
            else:
                self.sim.load_diagram(diagram, reboot=False)
                self.sim.reset(default_env=self.active_default_env)
            if self.active_pid_cfg:
                self._apply_pid_cfg_locked(self.active_pid_cfg, process_now=True)
            if self.mode == "main":
                self.sim.step(1)
                snap = self.sim.get_snapshot()
                self._emit_wiring_summary(snap)
            else:
                snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def _emit_wiring_summary(self, snap: Dict[str, Any]):
        s = snap["firmware"]["sensor"]
        ui = snap["firmware"]["ui"]
        parts_n = len(self.sim.netlist.parts)
        wires_n = len(self.sim.netlist.connections)
        self._emit(
            "INFO",
            f"Cek kabel ({parts_n} komponen, {wires_n} kabel): "
            f"ADC={'OK' if s['gas_valid'] else 'PUTUS'} | "
            f"1-Wire DS18B20={'OK' if s['temp_valid'] else 'PUTUS'} | "
            f"SHT31={'OK' if s['rh_valid'] else 'PUTUS'} | "
            f"LCD 0x27={'OK' if ui['lcd_ok'] else 'NACK'} | "
            f"Tutup={'AMAN' if s['lid_safe'] else 'BUKA/PUTUS'} | "
            f"TripF5={'AMAN' if s['trip_safe'] else 'TRIP/PUTUS'}"
        )

    def step(
        self,
        diagram: Dict[str, Any],
        seconds: int = 1,
        cursor: int = 0,
        auto: bool = False,
        run_owner: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.lock:
            if auto:
                # Cegah 2 tab/timer berbeda memajukan jam 2x lebih cepat pada sesi yang sama
                if self.active_run_owner is not None and run_owner != self.active_run_owner:
                    out = self._since(cursor)
                    out["stale"] = True
                    out["snapshot"] = self.sim.get_snapshot()
                    return out
                now = time.monotonic()
                cur_state = self.sim.get_firmware_status().get("state", "")
                min_gap = 0.22 if (self.mode == "testing/st7796s" and cur_state == "VIDEO_NYAN") else 0.75
                if (now - self.last_auto_step_ts) < min_gap:
                    out = self._since(cursor)
                    out["snapshot"] = self.sim.get_snapshot()
                    return out
                self.last_auto_step_ts = now
            if diagram is not None:
                self.last_diagram = diagram
                self.sim.load_diagram(diagram, reboot=False)
            n = max(1, min(60, int(seconds)))
            prev_state = self.sim.get_firmware_status()["state"]
            self.sim.step(n)
            snap = self.sim.get_snapshot()
            fw = snap["firmware"]
            if self.mode == "main":
                s = fw["sensor"]
                if fw["state"] != prev_state or (self.sim.sim_time_s % 5 == 0):
                    rs_str = ", ".join(f"{v:.2f}" for v in s["rs"]) if s["gas_valid"] else "PUTUS/NACK"
                    temp_str = f"Tsusu={s['t_milk']:.1f}C Tsel={s['t_cell']:.1f}C" if s["temp_valid"] else "1-Wire PUTUS"
                    self._emit(
                        "TEL",
                        f"[t={self.sim.sim_time_s:4d}s] state={fw['state']} | {temp_str} | "
                        f"Rs(kOhm)=[{rs_str}] | tutup={'OK' if s['lid_safe'] else 'OPEN'}"
                    )
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def press_button(self, diagram: Dict[str, Any], label: str, cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            if diagram is not None:
                self.sim.load_diagram(diagram, reboot=False)
            self._emit("CMD", f">> Tombol fisik ditekan: {label.upper()}")
            self.sim.press_button(label)
            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out

    def get_tft_png(self, part_id: str) -> Optional[bytes]:
        with self.lock:
            disp = self.sim.netlist.tft_displays.get(part_id)
            if disp is None:
                return None
            # Pastikan status power/backlight mutakhir sebelum render
            self.sim.netlist._sync_tft_power_pins()
            key_sig = (
                disp.frame_revision,
                disp.is_powered(),
                disp.backlight_on,
                disp.display_on,
                disp.sleep_out,
                disp.inversion_on,
                disp.idle_mode,
                disp.partial_mode,
            )
            cached = self._tft_png_cache.get(part_id)
            if cached and cached[0] == key_sig:
                return cached[1]
            png = disp.export_png_bytes(scale_div=1, landscape_mount=True)
            self._tft_png_cache[part_id] = (key_sig, png)
            return png

    def run_command(self, diagram: Dict[str, Any], cmd_text: str, cursor: int = 0) -> Dict[str, Any]:
        with self.lock:
            if diagram is not None:
                self.sim.load_diagram(diagram, reboot=False)
            raw = (cmd_text or "").strip()
            if not raw:
                out = self._since(cursor)
                out["snapshot"] = self.sim.get_snapshot()
                return out

            self._emit("CMD", f"> {raw}")
            toks = raw.lower().split()
            cmd = toks[0]

            if cmd in ("help", "?"):
                self._emit("INFO", "Perintah Serial Monitor:")
                self._emit("INFO", "  status               - cek ringkasan state & sambungan kabel")
                self._emit("INFO", "  sensor               - baca nilai 4 sensor gas, DS18B20, SHT31, tutup, trip")
                self._emit("INFO", "  mulai / kembali / atas / bawah - tekan tombol fisik panel")
                self._emit("INFO", "  step <detik>         - majukan simulasi (mis. step 10)")
                self._emit("INFO", "  susu baik|marjinal|buruk - ubah sampel susu mentah di cawan")
                self._emit("INFO", "  tutup buka|tutup     - simulasi buka/tutup cawan reed switch")
                self._emit("INFO", "  trip on|off          - simulasi relai trip panas F5")
                self._emit("INFO", "  web on|off           - simulasi Wi-Fi/web daring atau luring")
                self._emit("INFO", "  build                - paksa kompilasi ulang firmware aktif & hot-reload")
                self._emit("INFO", "  reset                - reboot ESP32 (otomatis compile ulang jika .ino berubah)")
            elif cmd == "status":
                snap = self.sim.get_snapshot()
                fw = snap["firmware"]
                if self.mode == "main":
                    self._emit(
                        "INFO",
                        f"MCU={fw['mcu']} | t={self.sim.sim_time_s}s | State={fw['state']} "
                        f"(sub={fw['sub_phase']}, fase={fw['phase_elapsed_s']}s) | "
                        f"Peternak={fw['farmer_code']} | Hasil={fw['last_class_name']} ({fw['last_source']})"
                    )
                    self._emit_wiring_summary(snap)
                else:
                    leds = snap["physical"]["leds"]
                    led_desc = ", ".join(
                        f"{k}({'NYALA' if v['lit'] else 'MATI'}, {'TERHUBUNG' if v['wired'] else 'PUTUS'})"
                        for k, v in leds.items()
                    ) or "tidak ada LED eksternal"
                    tfts = snap["physical"].get("tft_displays") or {}
                    tft_desc = ""
                    if tfts:
                        tft_parts = [
                            f"{k}({v['width']}x{v['height']} {v['power_level']} {v['current_ma']}mA cmd={v['cmd_count']})"
                            for k, v in tfts.items()
                        ]
                        tft_desc = " | TFT: " + ", ".join(tft_parts)
                    self._emit(
                        "INFO",
                        f"Mode={self.mode} | t={self.sim.sim_time_s}s | State={fw['state']} | "
                        f"LED D2(GPIO2)={'NYALA' if snap['physical'].get('esp32_d2_led') else 'MATI'} | {led_desc}{tft_desc}"
                    )
            elif cmd in ("inv", "idle") and len(toks) > 1 and self.sim.netlist.tft_displays:
                on = toks[1] in ("on", "1", "true")
                cmd_byte = (0x21 if on else 0x20) if cmd == "inv" else (0x39 if on else 0x38)
                for disp in self.sim.netlist.tft_displays.values():
                    disp.spi_write_cmd(cmd_byte)
                self._tft_png_cache.clear()
                self._emit("INFO", f"ST7796S {'INVON (0x21)' if (cmd == 'inv' and on) else 'INVOFF (0x20)' if cmd == 'inv' else 'IDMON 8-warna (0x39)' if on else 'IDMOFF (0x38)'} diterapkan.")
            elif cmd == "sensor":
                snap = self.sim.get_snapshot()
                s = snap["firmware"]["sensor"]
                self._emit("INFO", f"Gas valid={s['gas_valid']} | Rs [MQ135, MQ-3B, TGS2602, TGS2620] = {s['rs']} kOhm")
                self._emit("INFO", f"Suhu valid={s['temp_valid']} | T_susu={s['t_milk']} C, T_pelat={s['t_plate']} C, T_sel={s['t_cell']} C")
                self._emit(
                    "INFO",
                    f"SHT31 valid={s['rh_valid']} | RH_headspace={s['rh_hs']}%, RH_sel={s['rh_cell']}% | "
                    f"Tutup={'AMAN' if s['lid_safe'] else 'BUKA/PUTUS'} | TripF5={'AMAN' if s['trip_safe'] else 'TRIP/PUTUS'}"
                )
            elif cmd in ("mulai", "kembali", "atas", "bawah", "ganti", "next", "layar", "tekan", "mode"):
                btn_lbl = "MODE" if cmd == "mode" else ("GANTI" if cmd in ("ganti", "next", "layar", "tekan") else cmd.upper())
                self.sim.press_button(btn_lbl)
            elif cmd == "step":
                sec = int(toks[1]) if len(toks) > 1 and toks[1].isdigit() else 5
                sec = max(1, min(300, sec))
                self.sim.step(sec)
                fw = self.sim.get_firmware_status()
                self._emit("INFO", f"Maju +{sec}s -> t={self.sim.sim_time_s}s, state={fw['state']}")
            elif cmd == "susu" and len(toks) > 1 and toks[1] in ("baik", "marjinal", "buruk"):
                self.sim.plant.set_milk_class(toks[1])
                self._emit("INFO", f"Sampel susu di cawan diatur ke kelas: {toks[1].upper()}")
            elif cmd == "tutup" and len(toks) > 1:
                self.sim.plant.state.lid_closed = (toks[1] == "tutup")
                self._emit("INFO", f"Tutup cawan: {'TERTUTUP' if self.sim.plant.state.lid_closed else 'TERBUKA'}")
            elif cmd == "trip" and len(toks) > 1:
                self.sim.plant.state.manual_thermal_trip = (toks[1] == "on")
                self._emit("INFO", f"Relai trip panas F5: {'TRIP AKTIF' if self.sim.plant.state.manual_thermal_trip else 'NORMAL'}")
            elif cmd == "web" and len(toks) > 1:
                self.sim.web_online = (toks[1] == "on")
                self._emit("INFO", f"Koneksi web server: {'DARING (ONLINE)' if self.sim.web_online else 'LURING (OFFLINE)'}")
            elif cmd in ("set", "pid", "run", "pmax") and self.sim.send_serial(raw.upper(), process_now=True):
                self._tft_png_cache.clear()
            elif cmd in ("build", "compile"):
                self._tft_png_cache.clear()
                load_path, _, changed = self._ensure_fresh_lib(self.active_lib_path, force_build=True)
                if changed:
                    prev_online = self.sim.web_online
                    cur_diag = diagram or self.last_diagram or {"parts": [], "connections": []}
                    self.sim = self._create_sim(load_path, cur_diag, default_env=self.active_default_env)
                    self.sim.web_online = prev_online
                    if self.active_pid_cfg:
                        self._apply_pid_cfg_locked(self.active_pid_cfg, process_now=True)
                    if self.mode == "main":
                        self.sim.step(1)
            elif cmd == "reset":
                self._emit("BOOT", f"--- rst:0x3 (SW_RESET) | {self.mode_name} ---")
                self._tft_png_cache.clear()
                load_path, _, changed = self._ensure_fresh_lib(self.active_lib_path)
                if changed:
                    prev_online = self.sim.web_online
                    cur_diag = diagram or self.last_diagram or {"parts": [], "connections": []}
                    self.sim = self._create_sim(load_path, cur_diag, default_env=self.active_default_env)
                    self.sim.web_online = prev_online
                else:
                    self.sim.reset(default_env=self.active_default_env)
                if self.active_pid_cfg:
                    self._apply_pid_cfg_locked(self.active_pid_cfg, process_now=True)
                if self.mode == "main":
                    self.sim.step(1)
            else:
                self._emit("ERR", f"Perintah tidak dikenal: '{raw}'. Ketik 'help' untuk daftar perintah.")

            snap = self.sim.get_snapshot()
            out = self._since(cursor)
            out["snapshot"] = snap
            return out


SESSION = SimSession()


class WiringHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/api/sim/step" not in msg and "/api/sim/tft/" not in msg:
            print(f"[WEB] {self.address_string()} - {msg}", flush=True)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, path):
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if path_only in ("/", "/index.html"):
            self._send_html(INDEX_HTML_PATH)
            return
        if path_only.startswith("/api/sim/tft/") and path_only.endswith(".png"):
            part_id = path_only[len("/api/sim/tft/"):-len(".png")]
            png = SESSION.get_tft_png(part_id)
            if png is None:
                self._send_json({"error": f"TFT '{part_id}' tidak ditemukan"}, status=404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(png)
            return
        if path_only == "/api/catalog":
            self._send_json({"catalog": COMPONENT_CATALOG, "list": list_catalog()})
            return
        if self.path == "/api/preset/full":
            with open(PRESET_FULL_PATH, "r", encoding="utf-8") as f:
                self._send_json(json.load(f))
            return
        if path_only == "/api/ml/models":
            self._send_json(SESSION.get_ml_status())
            return
        if self.path == "/api/testing/list":
            tests = [
                {"id": t["id"], "mode": t["mode"], "name": t["name"], "description": t["description"]}
                for t in discover_tests()
            ]
            self._send_json({"tests": tests, "active_mode": SESSION.mode})
            return
        if self.path.startswith("/api/sim/logs"):
            with SESSION.lock:
                payload = {
                    "cursor": SESSION.serial_seq,
                    "mode": SESSION.mode,
                    "mode_name": SESSION.mode_name,
                    "lines": list(SESSION.serial_buf),
                    "snapshot": SESSION.sim.get_snapshot(),
                }
                if SESSION.last_diagram and SESSION.last_diagram.get("parts"):
                    payload["diagram"] = SESSION.last_diagram
                if SESSION.mode == "testing/ml_4sensor":
                    payload["ml_status"] = SESSION.ml_manager.get_status()
                self._send_json(payload)
            return
        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json({"error": f"JSON tidak valid: {exc}"}, status=400)
            return

        cursor = int(body.get("cursor", 0))
        diagram = body.get("diagram")

        if self.path == "/api/sim/mode":
            mode = str(body.get("mode", "main"))
            self._send_json(SESSION.switch_mode(mode, diagram=diagram, cursor=cursor))
            return
        if self.path == "/api/sim/reset":
            run_owner = body.get("run_owner")
            self._send_json(SESSION.reset(
                diagram or {"parts": [], "connections": []},
                cursor=cursor,
                run_owner=str(run_owner) if run_owner else None,
            ))
            return
        if self.path == "/api/sim/sync":
            run_owner = body.get("run_owner")
            self._send_json(SESSION.sync_diagram(
                diagram or {"parts": [], "connections": []},
                cursor=cursor,
                run_owner=str(run_owner) if run_owner else None,
            ))
            return
        if self.path == "/api/sim/step":
            sec = int(body.get("seconds", 1))
            auto = bool(body.get("auto", False))
            run_owner = body.get("run_owner")
            self._send_json(SESSION.step(
                diagram,
                seconds=sec,
                cursor=cursor,
                auto=auto,
                run_owner=str(run_owner) if run_owner else None,
            ))
            return
        if self.path == "/api/sim/button":
            label = str(body.get("label", "MULAI"))
            self._send_json(SESSION.press_button(diagram, label=label, cursor=cursor))
            return
        if self.path == "/api/sim/command":
            cmd = str(body.get("command", ""))
            self._send_json(SESSION.run_command(diagram, cmd_text=cmd, cursor=cursor))
            return
        if self.path == "/api/sim/env":
            env_cfg = body.get("env", {})
            self._send_json(SESSION.update_env(env_cfg, cursor=cursor))
            return
        if self.path == "/api/sim/pid":
            pid_cfg = body.get("pid", {})
            self._send_json(SESSION.update_pid(pid_cfg, cursor=cursor))
            return
        if self.path == "/api/ml/select":
            model_id = str(body.get("model_id", ""))
            self._send_json(SESSION.select_ml_model(model_id, cursor=cursor))
            return
        if self.path == "/api/ml/upload":
            filename = str(body.get("filename", ""))
            content_b64 = str(body.get("content_b64", ""))
            self._send_json(SESSION.upload_ml_model(filename, content_b64, cursor=cursor))
            return
        if self.path == "/api/ml/train":
            spc = int(body.get("samples_per_class", 600))
            prof = str(body.get("noise_profile", "realistic"))
            ep = int(body.get("epochs", 90))
            self._send_json(SESSION.train_ml_models(spc, prof, ep, cursor=cursor))
            return
        self._send_json({"error": "Not found"}, status=404)


def run_server(host: str = "127.0.0.1", port: int = 8765):
    server = ThreadingHTTPServer((host, port), WiringHandler)
    print(f"Kanvas Pengkabelan + Serial Monitor + Testing ESP32 berjalan di http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    port_arg = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    run_server(port=port_arg)
