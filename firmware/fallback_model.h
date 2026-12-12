/*
 * fallback_model.h - Model Cadangan Lokal ESP32 (F3.3 lokal, 512 byte float32)
 * Dipakai otomatis saat layanan web (F3b) gagal/timeout agar pemeriksaan di pos tetap jalan.
 */
#ifndef FALLBACK_MODEL_H
#define FALLBACK_MODEL_H

#include "gas_features.h"

#define FALLBACK_MODEL_VERSION "esp32-logreg-512B-v1"

int fallback_model_predict(const float features[FEAT_TOTAL_LEN], float out_probs[3]);

#endif /* FALLBACK_MODEL_H */
