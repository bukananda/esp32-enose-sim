/*
 * web_client.h - Antarmuka Komunikasi ESP32 <-> Layanan Web (F3a<=>F3b & F4a<=>F4b)
 * Mengelola:
 *   - POST /api/v1/infer   : kirim 25 fitur -> terima class_id, 3 skor, model_version
 *   - POST /api/v1/records : kirim JSON Skema 2 (kode pseudonim, tanpa identitas langsung) -> ACK 200
 */
#ifndef WEB_CLIENT_H
#define WEB_CLIENT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "gas_features.h"

typedef struct {
    int   class_id;          /* 0=Baik, 1=Marjinal, 2=Buruk */
    float probs[3];
    char  model_version[24];
} WebInferResult;

typedef struct {
    const char *sample_id;
    const char *device_id;
    const char *farmer_code; /* Kode pseudonim (UU PDP / B200 #7) */
    uint32_t    measured_at;
    int         class_id;
    float       probs[3];
    const char *source;      /* "WEB" atau "LOKAL" */
    const char *model_version;
    float       t_milk_c;
    float       t_cell_c;
    float       rh_cell_pct;
    int         cycle_s;
} Schema2Record;

bool web_client_infer(
    const char *sample_id,
    const char *farmer_code,
    const float features[FEAT_TOTAL_LEN],
    WebInferResult *out_res
);

int web_client_build_record_json(
    const Schema2Record *rec,
    char *out_buf,
    size_t buf_size
);

bool web_client_send_record_json(const char *json_payload);

#endif /* WEB_CLIENT_H */
