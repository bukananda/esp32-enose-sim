/*
 * testing/mq135/mq135_test.ino - Uji Sensor MQ-135 + ADS1115 + SHT31 (Arduino-ESP32)
 * Dituning untuk kelembapan tinggi Bandung (>= 70% RH, tipikal 22 C / 78% RH).
 *
 * Cara kerja:
 *   1) Membaca V_ADC MQ-135 lewat ADS1115 (0x48 AIN0) -> hitung V_RL dan Rs (kOhm).
 *   2) Membaca Suhu & RH aktual dari SHT31 (0x45/0x44) pada bus I2C yang sama.
 *      (Jika SHT31 dicabut, otomatis memakai acuan bawaan Bandung: 22 C, 78% RH.)
 *   3) Menghitung faktor koreksi T/RH dari Fig 4 datasheet Winsen MQ-135 v1.4 sehingga
 *      R0 efektif (R0_eff = 44.0 * k_TRH) tetap akurat pada kelembapan 70-95% RH.
 *   4) Menghitung NH3-eq (ppm) dengan invers tepat kurva Fig 3 datasheet.
 */
#include <Arduino.h>
#include <Wire.h>
#include <math.h>

#define ADS1115_ADDR     0x48
#define PIN_SDA          21
#define PIN_SCL          22

/* Konstanta rangkaian pembagi: Rb = 7,87 kOhm + pembagi 15k/22k ke ADS1115 */
static const float VC_VOLT       = 5.0f;
static const float RL_KOHM       = 7.87f;
static const float DIVIDER_GAIN  = 22.0f / 37.0f;   /* 0,594595 */
static const float MQ135_R0_STD  = 44.0f;           /* R0 datasheet pada 20 C, 55% RH */

/* Acuan bawaan lingkungan Bandung (>= 70% RH) bila SHT31 tidak terhubung */
static const float BANDUNG_DEF_TEMP_C = 22.0f;
static const float BANDUNG_DEF_RH_PCT = 78.0f;

/* Tabel titik Fig 3 datasheet Winsen MQ-135 v1.4: (ppm, Rs/R0) */
static const int N_GAS_PTS = 5;
static const float GAS_PPM_PTS[N_GAS_PTS]   = { 10.0f,  30.0f,  100.0f, 300.0f, 1000.0f };
static const float NH3_RATIO_PTS[N_GAS_PTS] = { 0.72f,  0.44f,  0.25f,  0.155f, 0.095f  };
static const float TOL_RATIO_PTS[N_GAS_PTS] = { 0.76f,  0.50f,  0.30f,  0.190f, 0.120f  };

/* Tabel Fig 4 datasheet Winsen MQ-135 v1.4 (suhu -10..50 C pada 30%, 60%, 85% RH) */
static const int N_TRH_T = 7;
static const float TRH_T[N_TRH_T]     = { -10.0f, 0.0f, 10.0f, 20.0f, 30.0f, 40.0f, 50.0f };
static const float TRH_RH[3]          = { 30.0f, 60.0f, 85.0f };
static const float TRH_VAL[3][N_TRH_T] = {
  { 1.70f, 1.58f, 1.42f, 1.24f, 1.12f, 1.01f, 0.87f }, /* 30% RH */
  { 1.45f, 1.33f, 1.21f, 1.06f, 0.98f, 0.88f, 0.76f }, /* 60% RH */
  { 1.26f, 1.16f, 1.05f, 0.92f, 0.85f, 0.75f, 0.64f }, /* 85% RH */
};

static float interp1d(float x, const float *xs, const float *ys, int n) {
  if (x <= xs[0]) return ys[0];
  if (x >= xs[n - 1]) return ys[n - 1];
  for (int i = 0; i < n - 1; i++) {
    if (x >= xs[i] && x <= xs[i + 1]) {
      float t = (x - xs[i]) / (xs[i + 1] - xs[i]);
      return ys[i] + t * (ys[i + 1] - ys[i]);
    }
  }
  return ys[n - 1];
}

static float mq135_trh_raw(float temp_c, float rh_pct) {
  if (rh_pct <= TRH_RH[0]) return interp1d(temp_c, TRH_T, TRH_VAL[0], N_TRH_T);
  if (rh_pct >= TRH_RH[2]) return interp1d(temp_c, TRH_T, TRH_VAL[2], N_TRH_T);
  int idx = (rh_pct < TRH_RH[1]) ? 0 : 1;
  float f0 = interp1d(temp_c, TRH_T, TRH_VAL[idx], N_TRH_T);
  float f1 = interp1d(temp_c, TRH_T, TRH_VAL[idx + 1], N_TRH_T);
  float t = (rh_pct - TRH_RH[idx]) / (TRH_RH[idx + 1] - TRH_RH[idx]);
  return f0 + t * (f1 - f0);
}

static float mq135_trh_factor(float temp_c, float rh_pct) {
  float ref = mq135_trh_raw(20.0f, 55.0f);
  return mq135_trh_raw(temp_c, rh_pct) / ref;
}

static bool sht31_try_read(uint8_t addr, float *out_t, float *out_rh) {
  Wire.beginTransmission(addr);
  Wire.write(0x2C);
  Wire.write(0x06);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(addr, (size_t)6) != 6) return false;
  uint8_t b[6];
  for (int i = 0; i < 6; i++) b[i] = (uint8_t)Wire.read();
  uint16_t raw_t  = (uint16_t)((b[0] << 8) | b[1]);
  uint16_t raw_rh = (uint16_t)((b[3] << 8) | b[4]);
  *out_t  = -45.0f + 175.0f * ((float)raw_t / 65535.0f);
  *out_rh = 100.0f * ((float)raw_rh / 65535.0f);
  return true;
}

static bool ads1115_read_ain0(int16_t *out_raw) {
  /* Konfigurasi ADS1115: single-shot AIN0 vs GND, PGA +/-4.096V, 128 SPS -> 0xC383 */
  Wire.beginTransmission(ADS1115_ADDR);
  Wire.write(0x01);
  Wire.write(0xC3);
  Wire.write(0x83);
  if (Wire.endTransmission(true) != 0) return false;

  /* Baca 2 byte register konversi (0x00) dengan repeated-start */
  Wire.beginTransmission(ADS1115_ADDR);
  Wire.write(0x00);
  if (Wire.endTransmission(false) != 0) return false;

  if (Wire.requestFrom((uint8_t)ADS1115_ADDR, (size_t)2) != 2) return false;
  uint8_t msb = (uint8_t)Wire.read();
  uint8_t lsb = (uint8_t)Wire.read();
  *out_raw = (int16_t)((msb << 8) | lsb);
  return true;
}

/* Invers tepat kurva gas Fig 3 datasheet Winsen MQ-135 v1.4 (dipakai untuk NH3 & Toluena) */
static float estimate_gas_ppm(float rs_over_r0, const float *ppm_pts, const float *ratio_pts, int n_pts) {
  if (rs_over_r0 >= 0.998f) return 0.0f;

  float r_min = ratio_pts[0]; /* rasio pada 10 ppm */
  if (rs_over_r0 > r_min) {
    float g_air  = 1.0f;
    float g_cmin = 1.0f / r_min;
    float g_val  = 1.0f / rs_over_r0;
    float frac   = (g_val - g_air) / (g_cmin - g_air);
    if (frac < 0.0f) frac = 0.0f;
    return frac * ppm_pts[0];
  }

  float log_r = log10f(rs_over_r0 < 0.02f ? 0.02f : rs_over_r0);
  for (int i = 0; i < n_pts - 1; i++) {
    float r0 = ratio_pts[i];
    float r1 = ratio_pts[i + 1];
    if (rs_over_r0 <= r0 && rs_over_r0 >= r1) {
      float lr0 = log10f(r0);
      float lr1 = log10f(r1);
      float lc0 = log10f(ppm_pts[i]);
      float lc1 = log10f(ppm_pts[i + 1]);
      float t = (log_r - lr0) / (lr1 - lr0);
      return powf(10.0f, lc0 + t * (lc1 - lc0));
    }
  }

  float lr0 = log10f(ratio_pts[n_pts - 2]);
  float lr1 = log10f(ratio_pts[n_pts - 1]);
  float lc0 = log10f(ppm_pts[n_pts - 2]);
  float lc1 = log10f(ppm_pts[n_pts - 1]);
  float t = (log_r - lr1) / (lr1 - lr0);
  float ppm = powf(10.0f, lc1 + t * (lc1 - lc0));
  return (ppm > 1000.0f) ? 1000.0f : ppm;
}

static int g_tick = 0;

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);

  Wire.begin(PIN_SDA, PIN_SCL, 100000U);
  float k_bdg = mq135_trh_factor(BANDUNG_DEF_TEMP_C, BANDUNG_DEF_RH_PCT);
  Serial.println("[MQ135] Uji MQ-135 + ADS1115 (0x48) + Kompensasi T/RH SHT31 (Mode Bandung >=70% RH)");
  Serial.printf("[MQ135] R0_std(20C,55%%)=%.1f kOhm -> R0_Bandung(%.0fC,%.0f%%)=%.2f kOhm (k_TRH=%.3f)\n",
                MQ135_R0_STD, BANDUNG_DEF_TEMP_C, BANDUNG_DEF_RH_PCT, MQ135_R0_STD * k_bdg, k_bdg);
}

void loop() {
  delay(1000);
  g_tick++;

  int16_t raw = 0;
  if (!ads1115_read_ain0(&raw)) {
    digitalWrite(LED_BUILTIN, LOW);
    Serial.printf("[MQ135] #%03d GALAT: ADS1115 0x48 NACK - periksa kabel SDA(G21)/SCL(G22)/VDD/GND!\n", g_tick);
    return;
  }

  digitalWrite(LED_BUILTIN, (g_tick % 2) ? HIGH : LOW);

  float v_adc = ((float)raw * 4.096f) / 32768.0f;
  if (v_adc < 0.005f) {
    Serial.printf("[MQ135] #%03d RAW=%5d | V_ADC=%.3f V -> Sinyal 0V (cek catu 5V VH/VC & kabel AOUT->A0!)\n",
                  g_tick, (int)raw, v_adc);
    return;
  }

  float v_rl = v_adc / DIVIDER_GAIN;
  if (v_rl > VC_VOLT - 0.02f) v_rl = VC_VOLT - 0.02f;
  float rs_kohm = RL_KOHM * (VC_VOLT - v_rl) / v_rl;

  /* Baca SHT31 aktual (0x45/0x44); bila tidak terhubung, fallback ke kondisi Bandung 22 C / 82% RH */
  float t_c = BANDUNG_DEF_TEMP_C;
  float rh_pct = BANDUNG_DEF_RH_PCT;
  bool has_sht = sht31_try_read(0x45, &t_c, &rh_pct) || sht31_try_read(0x44, &t_c, &rh_pct);
  float trh_k = mq135_trh_factor(t_c, rh_pct);
  float r0_eff = MQ135_R0_STD * trh_k;

  float ratio = rs_kohm / r0_eff;
  float nh3_eq = estimate_gas_ppm(ratio, GAS_PPM_PTS, NH3_RATIO_PTS, N_GAS_PTS);
  float tol_eq = estimate_gas_ppm(ratio, GAS_PPM_PTS, TOL_RATIO_PTS, N_GAS_PTS);

  Serial.printf("[MQ135] #%03d V=%.3fV | Rs=%5.2fk | %s %.1fC %.0f%% (R0=%.1fk) | Rs/R0=%.3f | NH3-eq=%5.1f | Tol-eq=%5.1f ppm\n",
                g_tick, v_adc, rs_kohm, has_sht ? "SHT31" : "DEF  ", t_c, rh_pct, r0_eff, ratio, nh3_eq, tol_eq);
}
