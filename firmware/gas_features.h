/*
 * gas_features.h - Ekstraksi Fitur 4 Kanal Sensor Gas + 5 Kovariat (F3.2)
 * Menghasilkan vektor 25 float32:
 *   - 4 kanal x 5 fitur (peak, integral, mean_last10, slope_5_20, t90) = 20 fitur
 *   - 5 kovariat kondisi ukur (t_milk, t_cell, rh_headspace, rh_cell, t_ambient)
 */
#ifndef GAS_FEATURES_H
#define GAS_FEATURES_H

#define FEAT_N_CHANNELS   4
#define FEAT_PER_CHANNEL  5
#define FEAT_N_COVARIATES 5
#define FEAT_TOTAL_LEN    25
#define FEAT_MAX_SAMPLES  120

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
);

#endif /* GAS_FEATURES_H */
