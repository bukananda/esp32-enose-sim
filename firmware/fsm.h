/*
 * fsm.h - Mesin Keadaan 7 State + Galat (F3.1 - 7 State + Galat)
 * State:
 *   0: SIAP -> 1: PILIH_KODE -> 2: PERIKSA_SUHU -> 3: BACA_PAPARAN
 *   -> 4: INFERENSI_SIMPAN -> 5: BILAS -> 6: BERSIHKAN (+ 7: GALAT)
 */
#ifndef FSM_H
#define FSM_H

#include <stdbool.h>
#include "gas_features.h"
#include "sensor.h"
#include "ui_panel.h"

typedef enum {
    FSM_SIAP = 0,
    FSM_PILIH_KODE = 1,
    FSM_PERIKSA_SUHU = 2,
    FSM_BACA_PAPARAN = 3,
    FSM_INFERENSI_SIMPAN = 4,
    FSM_BILAS = 5,
    FSM_BERSIHKAN = 6,
    FSM_GALAT = 7
} FsmState;

typedef struct {
    FsmState state;
    int      sub_phase;         /* 0 = garis dasar, 1 = paparan pada FSM_BACA_PAPARAN */
    int      phase_elapsed_s;
    int      cycle_elapsed_s;
    int      farmer_idx;
    int      sample_seq;
    char     farmer_code[16];
    char     sample_id[24];
    char     fault_reason[32];

    float    r0[SENSOR_N_GAS_CH];
    float    features[FEAT_TOTAL_LEN];
    int      last_class;        /* -1=belum, 0=Baik, 1=Marjinal, 2=Buruk */
    float    last_probs[3];
    char     last_source[12];   /* "WEB" atau "LOKAL" */
    char     last_model_ver[24];
    float    last_purge_dev_pct;
} FsmStatus;

void fsm_init(void);
void fsm_step_1s(const SensorReading *sens, UiButtonEvent btn);
const FsmStatus *fsm_get_status(void);
const char *fsm_state_name(FsmState st);

#endif /* FSM_H */
