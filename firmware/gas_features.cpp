/*
 * gas_features.cpp - Implementasi Ekstraksi 20 Fitur Gas + 5 Kovariat (F3.2)
 * Normalisasi respons relatif: y(t) = [R0 - R(t)] / R0.
 */
#include "gas_features.h"

void features_extract(
    const float r0[FEAT_N_CHANNELS],
    const float r_exp[FEAT_N_CHANNELS][FEAT_MAX_SAMPLES],
    int n_samples,
    float t_milk,
    float t_cell,
    float rh_headspace,
    float rh_cell,
    float t_ambient,
    float out_features[FEAT_TOTAL_LEN]
) {
    int n = n_samples;
    if (n < 1) n = 1;
    if (n > FEAT_MAX_SAMPLES) n = FEAT_MAX_SAMPLES;

    for (int ch = 0; ch < FEAT_N_CHANNELS; ch++) {
        float base_r0 = (r0[ch] > 0.1f) ? r0[ch] : 20.0f;
        float y_buf[FEAT_MAX_SAMPLES];
        float peak = 0.0f;
        float sum_y = 0.0f;
        float sum_last10 = 0.0f;
        int last10_start = (n > 10) ? (n - 10) : 0;

        for (int t = 0; t < n; t++) {
            float y = (base_r0 - r_exp[ch][t]) / base_r0;
            if (y < 0.0f) y = 0.0f;
            if (y > 0.99f) y = 0.99f;
            y_buf[t] = y;
            if (y > peak) peak = y;
            sum_y += y;
            if (t >= last10_start) sum_last10 += y;
        }

        float integral = sum_y / (float)n;
        float mean_last10 = sum_last10 / (float)(n - last10_start);
        int i5 = (n > 5) ? 5 : 0;
        int i20 = (n > 20) ? 20 : (n - 1);
        float slope_5_20 = (i20 > i5) ? (y_buf[i20] - y_buf[i5]) / (float)(i20 - i5) : 0.0f;

        float thresh = 0.90f * peak;
        float t90 = (float)(n - 1);
        for (int t = 0; t < n; t++) {
            if (y_buf[t] >= thresh) {
                t90 = (float)t;
                break;
            }
        }

        int off = ch * FEAT_PER_CHANNEL;
        out_features[off + 0] = peak;
        out_features[off + 1] = integral;
        out_features[off + 2] = mean_last10;
        out_features[off + 3] = slope_5_20;
        out_features[off + 4] = t90;
    }

    out_features[20] = t_milk;
    out_features[21] = t_cell;
    out_features[22] = rh_headspace;
    out_features[23] = rh_cell;
    out_features[24] = t_ambient;
}
