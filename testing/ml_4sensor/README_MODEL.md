# Panduan Mengganti Model Machine Learning (`testing/ml_4sensor/`)

Modul uji **Uji ML 4 Sensor Bau** (`testing/ml_4sensor/`) dirancang agar Anda bisa mengganti model klasifikasi secara fleksibel **tanpa mengedit kode simulator dan tanpa restart server**.

## Cara Mengganti Model
1. **Taruh file model** langsung ke folder:
   - `testing/ml_4sensor/<nama_model>.<ext>` atau
   - `testing/ml_4sensor/models/<nama_model>.<ext>`
   - Atau klik tombol **Unggah Model** di **Panel Uji Machine Learning** (kanan kanvas).
2. Klik tombol **Segarkan** di panel ML, lalu pilih model Anda pada dropdown **Model Aktif**.
3. Jika Anda menimpa file model yang sedang aktif, simulator otomatis mendeteksi `mtime` baru dan melakukan **hot-reload**.

## Format File Model yang Didukung
| Ekstensi | Keterangan | Dependensi |
| --- | --- | --- |
| `.tflite` | Model biner **TensorFlow Lite (FlatBuffers `TFL3`)** hasil `tf.lite.TFLiteConverter` / TFLite Micro (otomatis memakai `tensorflow.lite` / `tflite-runtime` bila terpasang, atau fallback ke interpreter `TFL3` murni Python bawaan simulator) | **Nol** (opsional `tensorflow` / `tflite-runtime` untuk operator kompleks) |
| `.json` | Model portabel (`mlp`, `logistic_regression`, `random_forest`, `decision_tree`, `knn`) + `StandardScaler` opsional | **Nol** (murni Python) |
| `.py` | Skrip Python dengan fungsi `predict(features: dict) -> dict` (lihat `models/example_custom_model.py`) | Sesuai paket yang Anda impor |
| `.pkl` / `.joblib` | Estimator `scikit-learn` (atau dict `{"model": est, "classes": [...], "feature_names": [...]}`) | `scikit-learn` / `joblib` |
| `.onnx` | Model ONNX standar | `onnxruntime`, `numpy` |

## Daftar Fitur Input yang Disediakan Otomatis
Setiap 1 detik, firmware membaca keempat sensor melalui **ADS1115 (`0x48` & `0x49`)** dan **SHT31 (`0x45`)**, lalu menyediakan fitur berikut ke mesin inferensi:

- Resistansi aktual (`kOhm`): `mq135_rs`, `mq3b_rs`, `tgs2602_rs`, `tgs2620_rs`
- Tegangan ADC (`V`): `mq135_v_adc`, `mq3b_v_adc`, `tgs2602_v_adc`, `tgs2620_v_adc`
- Rasio terhadap `R0`: `mq135_rs_r0`, `mq3b_rs_r0`, `tgs2602_rs_r0`, `tgs2620_rs_r0`
- Respons relatif `(R0 - Rs)/R0`: `mq135_y`, `mq3b_y`, `tgs2602_y`, `tgs2620_y`
- Log rasio `log10(Rs/R0)`: `mq135_log_rs_r0`, `mq3b_log_rs_r0`, `tgs2602_log_rs_r0`, `tgs2620_log_rs_r0`
- Rasio lintas sensor (`log10`): `ratio_mq135_mq3b`, `ratio_tgs2602_tgs2620`, `ratio_mq135_tgs2602`, `ratio_mq3b_tgs2620`
- Kovariat lingkungan: `t_cell_c`, `rh_cell_pct`

## Melatih Ulang Model Bawaan
```bash
python3 testing/ml_4sensor/train_model.py
```
Skrip ini menghasilkan ulang `default_enose_mlp.json` dan `models/enose_logreg_baseline.json` lengkap dengan metrik evaluasi (Akurasi, Macro-F1, dan Confusion Matrix 4x4).
