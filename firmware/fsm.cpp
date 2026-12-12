/*
 * fsm.cpp - Implementasi Mesin Keadaan 7 State (7 State + Galat) Gaya Arduino-ESP32
 * Seluruh interaksi perangkat keras melewati actuator.h, ui_panel.h, gas_features.h,
 * fallback_model.h, web_client.h, dan offline_queue.h.
 */
#include "fsm.h"
#include "actuator.h"
#include "fallback_model.h"
#include "offline_queue.h"
#include "web_client.h"

#include <Arduino.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

#define BASELINE_SEC      30
#define EXPOSURE_SEC      100
#define PURGE_MIN_SEC     60
#define PURGE_MAX_SEC     150
#define COND_TIMEOUT_SEC  380

static const char *STATE_NAMES[8] = {
    "SIAP", "PILIH_KODE", "PERIKSA_SUHU", "BACA_PAPARAN",
    "INFERENSI_SIMPAN", "BILAS", "BERSIHKAN", "GALAT"
};

static const char *CLASS_NAMES[3] = {"BAIK", "MARJINAL", "BURUK"};

static const char *FARMER_LIST[] = {
    "P-8H3W7K", "P-2K9M4Q", "P-5N1R8T", "P-7V3X2B", "P-4C6J9D"
};
#define N_FARMERS 5

static FsmStatus g_st;
static float g_r0_sum[SENSOR_N_GAS_CH];
static int   g_r0_cnt = 0;
static float g_r_exp[SENSOR_N_GAS_CH][FEAT_MAX_SAMPLES];
static int   g_exp_cnt = 0;

static void sync_farmer_code(void) {
    snprintf(g_st.farmer_code, sizeof(g_st.farmer_code), "%s", FARMER_LIST[g_st.farmer_idx]);
}

static void enter_siap(void) {
    g_st.state = FSM_SIAP;
    g_st.sub_phase = 0;
    g_st.phase_elapsed_s = 0;
    g_st.cycle_elapsed_s = 0;
    g_st.fault_reason[0] = '\0';
    sync_farmer_code();

    actuator_safe_off();
    ui_panel_set_led(UI_LED_OFF);

    char l0[48];
    snprintf(l0, sizeof(l0), "PETERNAK %-11.11s", g_st.farmer_code);
    ui_panel_lcd_screen(l0, "SIAP", "PASANG CAWAN", "TEKAN MULAI");
}

static void enter_galat(const char *reason) {
    g_st.state = FSM_GALAT;
    g_st.phase_elapsed_s = 0;
    snprintf(g_st.fault_reason, sizeof(g_st.fault_reason), "%.31s", reason ? reason : "UMUM");

    actuator_safe_off();
    ui_panel_set_led(UI_LED_OFF); /* Pada kondisi galat, tidak ada LED kelas yang menyala */

    char l0[48], l1[48];
    snprintf(l0, sizeof(l0), "ID %-17.17s", g_st.sample_id[0] ? g_st.sample_id : "SIAGA");
    snprintf(l1, sizeof(l1), "GALAT: %-13.13s", g_st.fault_reason);
    ui_panel_lcd_screen(l0, l1, "ATASI & TEKAN", "KEMBALI / RESET");
    Serial.printf("[FSM] Masuk GALAT: %s\n", g_st.fault_reason);
}

void fsm_init(void) {
    memset(&g_st, 0, sizeof(g_st));
    memset(g_r0_sum, 0, sizeof(g_r0_sum));
    memset(g_r_exp, 0, sizeof(g_r_exp));
    g_r0_cnt = 0;
    g_exp_cnt = 0;
    g_st.last_class = -1;
    snprintf(g_st.last_source, sizeof(g_st.last_source), "BELUM");
    snprintf(g_st.last_model_ver, sizeof(g_st.last_model_ver), "-");
    enter_siap();
    Serial.println("[FSM] Mesin keadaan 7 state siap pada state SIAP");
}

void fsm_step_1s(const SensorReading *sens, UiButtonEvent btn) {
    g_st.phase_elapsed_s++;
    if (g_st.state >= FSM_PERIKSA_SUHU && g_st.state <= FSM_BILAS) {
        g_st.cycle_elapsed_s++;
    }

    /* Cek pengaman panas perangkat keras independen (F5 -> GPIO19) di semua state aktif */
    if (!sens->trip_safe && g_st.state != FSM_GALAT && g_st.state != FSM_SIAP) {
        enter_galat("TRIP PANAS");
        return;
    }

    switch (g_st.state) {
        case FSM_SIAP:
            if (btn == UI_BTN_UP) {
                g_st.farmer_idx = (g_st.farmer_idx + 1) % N_FARMERS;
                enter_siap();
            } else if (btn == UI_BTN_DOWN) {
                g_st.farmer_idx = (g_st.farmer_idx + N_FARMERS - 1) % N_FARMERS;
                enter_siap();
            } else if (btn == UI_BTN_START) {
                g_st.state = FSM_PILIH_KODE;
                g_st.phase_elapsed_s = 0;
                char l0[48];
                snprintf(l0, sizeof(l0), "KODE %-15.15s", g_st.farmer_code);
                ui_panel_lcd_screen(l0, "ISI 50 ML & TUTUP", "TEKAN MULAI LAGI", "KEMBALI = BATAL");
                Serial.printf("[FSM] SIAP -> PILIH_KODE (%s)\n", g_st.farmer_code);
            } else {
                /* Jaga sel hangat siaga bila pengaman & sensor suhu normal */
                if (sens->trip_safe && sens->temp_valid) {
                    actuator_control_thermal(sens->t_milk_c, sens->t_plate_c, sens->t_cell_c, false, true);
                } else {
                    actuator_set_heaters(0.0f, 0.0f);
                }
                if (g_st.phase_elapsed_s % 2 == 0) {
                    offline_queue_flush(4);
                }
            }
            break;

        case FSM_PILIH_KODE:
            if (btn == UI_BTN_BACK) {
                enter_siap();
                Serial.println("[FSM] PILIH_KODE -> SIAP (dibatalkan)");
            } else if (btn == UI_BTN_START) {
                g_st.sample_seq++;
                snprintf(g_st.sample_id, sizeof(g_st.sample_id), "mcp01-%06d", g_st.sample_seq);
                g_st.state = FSM_PERIKSA_SUHU;
                g_st.phase_elapsed_s = 0;
                g_st.cycle_elapsed_s = 0;
                g_r0_cnt = 0;
                g_exp_cnt = 0;
                memset(g_r0_sum, 0, sizeof(g_r0_sum));
                Serial.printf("[FSM] PILIH_KODE -> PERIKSA_SUHU (%s)\n", g_st.sample_id);
            }
            break;

        case FSM_PERIKSA_SUHU: {
            if (!sens->lid_safe) {
                enter_galat("TUTUP");
                break;
            }
            if (!sens->temp_valid) {
                enter_galat("SENSOR SUHU");
                break;
            }
            actuator_set_air_path(AIR_PATH_OFF);
            actuator_control_thermal(sens->t_milk_c, sens->t_plate_c, sens->t_cell_c, true, true);

            char l0[48], l2[48], l3[48];
            snprintf(l0, sizeof(l0), "ID %-17.17s", g_st.sample_id);
            snprintf(l2, sizeof(l2), "SUHU SUSU: %4.1f C", sens->t_milk_c);
            snprintf(l3, sizeof(l3), "SEL:%4.1fC  %3ds", sens->t_cell_c, g_st.phase_elapsed_s);
            ui_panel_lcd_screen(l0, "PENGONDISIAN SUHU", l2, l3);

            if (sens->t_milk_c >= 29.5f && sens->t_cell_c >= 35.0f) {
                g_st.state = FSM_BACA_PAPARAN;
                g_st.sub_phase = 0; /* Garis dasar */
                g_st.phase_elapsed_s = 0;
                actuator_set_air_path(AIR_PATH_CLEAN_AIR);
                Serial.println("[FSM] PERIKSA_SUHU -> BACA_PAPARAN (garis dasar)");
            } else if (g_st.phase_elapsed_s >= COND_TIMEOUT_SEC) {
                enter_galat("SUHU TIMEOUT");
            }
            break;
        }

        case FSM_BACA_PAPARAN: {
            if (!sens->lid_safe) {
                enter_galat("TUTUP");
                break;
            }
            if (!sens->gas_valid) {
                enter_galat("SENSOR ADC");
                break;
            }
            if (!sens->temp_valid) {
                enter_galat("SENSOR SUHU");
                break;
            }
            actuator_control_thermal(sens->t_milk_c, sens->t_plate_c, sens->t_cell_c, true, true);

            char l0[48], l2[48], l3[48];
            snprintf(l0, sizeof(l0), "ID %-17.17s", g_st.sample_id);

            if (g_st.sub_phase == 0) {
                actuator_set_air_path(AIR_PATH_CLEAN_AIR);
                for (int ch = 0; ch < SENSOR_N_GAS_CH; ch++) {
                    g_r0_sum[ch] += sens->rs_kohm[ch];
                }
                g_r0_cnt++;
                snprintf(l2, sizeof(l2), "GARIS DASAR %2d/%2ds", g_st.phase_elapsed_s, BASELINE_SEC);
                snprintf(l3, sizeof(l3), "V1:ON V2:OFF P:ON");
                ui_panel_lcd_screen(l0, "PEMERIKSAAN", l2, l3);

                if (g_st.phase_elapsed_s >= BASELINE_SEC) {
                    for (int ch = 0; ch < SENSOR_N_GAS_CH; ch++) {
                        g_st.r0[ch] = g_r0_sum[ch] / (float)(g_r0_cnt > 0 ? g_r0_cnt : 1);
                    }
                    g_st.sub_phase = 1;
                    g_st.phase_elapsed_s = 0;
                    g_exp_cnt = 0;
                    actuator_set_air_path(AIR_PATH_SAMPLE_GAS);
                    Serial.println("[FSM] Garis dasar selesai -> mulai PAPARAN 100 s");
                }
            } else {
                actuator_set_air_path(AIR_PATH_SAMPLE_GAS);
                if (g_exp_cnt < EXPOSURE_SEC) {
                    for (int ch = 0; ch < SENSOR_N_GAS_CH; ch++) {
                        g_r_exp[ch][g_exp_cnt] = sens->rs_kohm[ch];
                    }
                    g_exp_cnt++;
                }
                snprintf(l2, sizeof(l2), "PAPARAN %3d/%3ds", g_exp_cnt, EXPOSURE_SEC);
                snprintf(l3, sizeof(l3), "V1:OFF V2:ON P:ON");
                ui_panel_lcd_screen(l0, "PEMERIKSAAN", l2, l3);

                if (g_exp_cnt >= EXPOSURE_SEC) {
                    g_st.state = FSM_INFERENSI_SIMPAN;
                    g_st.phase_elapsed_s = 0;
                    actuator_set_air_path(AIR_PATH_OFF);
                    Serial.println("[FSM] BACA_PAPARAN -> INFERENSI_SIMPAN");
                }
            }
            break;
        }

        case FSM_INFERENSI_SIMPAN: {
            float rh_hs = sens->rh_valid ? sens->rh_headspace_pct : 78.0f;
            float rh_cl = sens->rh_valid ? sens->rh_cell_pct : 54.0f;
            float t_amb = sens->rh_valid ? (sens->t_headspace_c - 8.0f) : 21.0f;
            features_extract(
                g_st.r0, g_r_exp, g_exp_cnt,
                sens->t_milk_c, sens->t_cell_c, rh_hs, rh_cl, t_amb,
                g_st.features
            );

            WebInferResult wres;
            int pred_cls = 0;
            float probs[3] = {0.34f, 0.33f, 0.33f};
            if (web_client_infer(g_st.sample_id, g_st.farmer_code, g_st.features, &wres)) {
                pred_cls = wres.class_id;
                memcpy(probs, wres.probs, sizeof(probs));
                snprintf(g_st.last_source, sizeof(g_st.last_source), "WEB");
                snprintf(g_st.last_model_ver, sizeof(g_st.last_model_ver), "%.23s", wres.model_version);
            } else {
                pred_cls = fallback_model_predict(g_st.features, probs);
                snprintf(g_st.last_source, sizeof(g_st.last_source), "LOKAL");
                snprintf(g_st.last_model_ver, sizeof(g_st.last_model_ver), "%s", FALLBACK_MODEL_VERSION);
            }

            g_st.last_class = pred_cls;
            memcpy(g_st.last_probs, probs, sizeof(probs));

            ui_panel_set_led((UiLedClass)pred_cls);
            char l0[48], l2[48], l3[48];
            snprintf(l0, sizeof(l0), "ID %-17.17s", g_st.sample_id);
            snprintf(l2, sizeof(l2), "HASIL: %-13.13s", CLASS_NAMES[pred_cls]);
            snprintf(l3, sizeof(l3), "SUMBER: %-12.12s", g_st.last_source);
            ui_panel_lcd_screen(l0, g_st.farmer_code, l2, l3);

            /* Simpan lokal D1 (Skema 2) & coba kirim segera */
            Schema2Record rec;
            rec.sample_id = g_st.sample_id;
            rec.device_id = "esp32-wroom32e-mcp01";
            rec.farmer_code = g_st.farmer_code;
            rec.measured_at = sens->rtc_valid ? sens->rtc_epoch : (uint32_t)(millis() / 1000UL);
            rec.class_id = pred_cls;
            memcpy(rec.probs, probs, sizeof(probs));
            rec.source = g_st.last_source;
            rec.model_version = g_st.last_model_ver;
            rec.t_milk_c = sens->t_milk_c;
            rec.t_cell_c = sens->t_cell_c;
            rec.rh_cell_pct = rh_cl;
            rec.cycle_s = g_st.cycle_elapsed_s;

            char payload[OFFLINE_MAX_PAYLOAD];
            web_client_build_record_json(&rec, payload, sizeof(payload));
            offline_queue_push(g_st.sample_id, payload);
            offline_queue_flush(8);

            g_st.state = FSM_BILAS;
            g_st.phase_elapsed_s = 0;
            actuator_set_air_path(AIR_PATH_CLEAN_AIR);
            Serial.printf("[FSM] Hasil %s (%s) -> mulai BILAS\n", CLASS_NAMES[pred_cls], g_st.last_source);
            break;
        }

        case FSM_BILAS: {
            actuator_control_thermal(sens->t_milk_c, sens->t_plate_c, sens->t_cell_c, false, true);
            actuator_set_air_path(AIR_PATH_CLEAN_AIR);
            if (g_st.phase_elapsed_s % 2 == 0) {
                offline_queue_flush(8);
            }

            float max_dev = 1.0f;
            if (sens->gas_valid) {
                max_dev = 0.0f;
                for (int ch = 0; ch < SENSOR_N_GAS_CH; ch++) {
                    float r0 = (g_st.r0[ch] > 0.1f) ? g_st.r0[ch] : 20.0f;
                    float dev = fabsf(sens->rs_kohm[ch] - r0) / r0;
                    if (dev > max_dev) max_dev = dev;
                }
            }
            g_st.last_purge_dev_pct = max_dev * 100.0f;

            char l3[48];
            snprintf(l3, sizeof(l3), "BILAS %3ds DEV:%4.1f%%", g_st.phase_elapsed_s, g_st.last_purge_dev_pct);
            ui_panel_lcd_line(3, l3);

            if ((g_st.phase_elapsed_s >= PURGE_MIN_SEC && max_dev <= 0.048f) ||
                g_st.phase_elapsed_s >= PURGE_MAX_SEC) {
                g_st.state = FSM_BERSIHKAN;
                g_st.phase_elapsed_s = 0;
                actuator_safe_off();
                ui_panel_lcd_line(1, "BILAS SELESAI");
                ui_panel_lcd_line(2, "BERSIHKAN CAWAN");
                ui_panel_lcd_line(3, "MULAI -> SIAP");
                Serial.printf("[FSM] BILAS -> BERSIHKAN (dev=%.2f%%)\n", g_st.last_purge_dev_pct);
            }
            break;
        }

        case FSM_BERSIHKAN:
            actuator_safe_off();
            if (g_st.phase_elapsed_s % 2 == 0) {
                offline_queue_flush(8);
            }
            if (btn == UI_BTN_START || btn == UI_BTN_BACK) {
                enter_siap();
                Serial.println("[FSM] BERSIHKAN -> SIAP");
            }
            break;

        case FSM_GALAT:
            actuator_safe_off();
            ui_panel_set_led(UI_LED_OFF);
            if (btn == UI_BTN_BACK || btn == UI_BTN_START) {
                enter_siap();
                Serial.println("[FSM] GALAT -> SIAP (direset petugas)");
            }
            break;
    }
}

const FsmStatus *fsm_get_status(void) {
    return &g_st;
}

const char *fsm_state_name(FsmState st) {
    if (st < 0 || st > FSM_GALAT) return "UNKNOWN";
    return STATE_NAMES[st];
}
