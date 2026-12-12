/*
 * fallback_model.cpp - Inferensi Regresi Logistik 3 Kelas x 25 Fitur (FPU float32 ESP32)
 */
#include "fallback_model.h"
#include "fallback_weights.h"

#include <math.h>

int fallback_model_predict(const float features[FEAT_TOTAL_LEN], float out_probs[3]) {
    float logits[FB_N_CLASSES];
    float max_l = -1e30f;

    for (int c = 0; c < FB_N_CLASSES; c++) {
        float acc = FB_INTERCEPT[c];
        for (int j = 0; j < FB_N_FEATURES; j++) {
            float sc = (FB_SCALE[j] > 1e-6f) ? FB_SCALE[j] : 1.0f;
            float z = (features[j] - FB_MEAN[j]) / sc;
            acc += FB_COEF[c][j] * z;
        }
        logits[c] = acc;
        if (acc > max_l) max_l = acc;
    }

    float sum_e = 0.0f;
    for (int c = 0; c < FB_N_CLASSES; c++) {
        out_probs[c] = expf(logits[c] - max_l);
        sum_e += out_probs[c];
    }

    int best = 0;
    for (int c = 0; c < FB_N_CLASSES; c++) {
        out_probs[c] /= (sum_e > 1e-12f) ? sum_e : 1.0f;
        if (out_probs[c] > out_probs[best]) best = c;
    }
    return best;
}
