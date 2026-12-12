/*
 * fallback_weights.h - Parameter Regresi Logistik 3 Kelas x 25 Fitur (128 float32 = 512 byte)
 * Sesuai Audit MCU hal. 3: mean[25] + scale[25] + intercept[3] + coef[3][25] = 128 float32.
 * Dapat diperbarui otomatis dari hasil pelatihan dataset 4-datasheet di Tahap 3.
 */
#ifndef FALLBACK_WEIGHTS_H
#define FALLBACK_WEIGHTS_H

#define FB_N_FEATURES 25
#define FB_N_CLASSES  3

static const float FB_MEAN[FB_N_FEATURES] = {
    0.32f, 0.24f, 0.30f, 0.008f, 38.0f,
    0.28f, 0.21f, 0.26f, 0.007f, 40.0f,
    0.38f, 0.29f, 0.36f, 0.010f, 35.0f,
    0.30f, 0.22f, 0.28f, 0.008f, 39.0f,
    30.0f, 36.2f, 78.0f, 54.0f, 21.0f
};

static const float FB_SCALE[FB_N_FEATURES] = {
    0.18f, 0.14f, 0.17f, 0.005f, 12.0f,
    0.18f, 0.14f, 0.17f, 0.005f, 12.0f,
    0.20f, 0.16f, 0.19f, 0.006f, 12.0f,
    0.18f, 0.14f, 0.17f, 0.005f, 12.0f,
    1.0f,  1.0f,  6.0f,  5.0f,  3.0f
};

static const float FB_INTERCEPT[FB_N_CLASSES] = {
    -0.15f, 0.35f, -0.20f
};

static const float FB_COEF[FB_N_CLASSES][FB_N_FEATURES] = {
    /* Kelas 0: Baik (respons puncak & integral rendah, t90 lebih lambat) */
    {
        -1.10f, -0.90f, -0.95f, -0.50f,  0.25f,
        -1.05f, -0.85f, -0.90f, -0.45f,  0.20f,
        -1.35f, -1.10f, -1.15f, -0.60f,  0.30f,
        -1.00f, -0.80f, -0.85f, -0.45f,  0.20f,
         0.02f,  0.02f,  0.01f,  0.01f,  0.00f
    },
    /* Kelas 1: Marjinal (respons menengah) */
    {
         0.05f,  0.04f,  0.05f,  0.02f, -0.02f,
         0.05f,  0.04f,  0.05f,  0.02f, -0.02f,
         0.08f,  0.06f,  0.06f,  0.03f, -0.03f,
         0.04f,  0.03f,  0.04f,  0.02f, -0.02f,
         0.00f,  0.00f,  0.00f,  0.00f,  0.00f
    },
    /* Kelas 2: Buruk (respons puncak & integral tinggi, kemiringan tajam) */
    {
         1.05f,  0.86f,  0.90f,  0.48f, -0.23f,
         1.00f,  0.81f,  0.85f,  0.43f, -0.18f,
         1.27f,  1.04f,  1.09f,  0.57f, -0.27f,
         0.96f,  0.77f,  0.81f,  0.43f, -0.18f,
        -0.02f, -0.02f, -0.01f, -0.01f,  0.00f
    }
};

#endif /* FALLBACK_WEIGHTS_H */
