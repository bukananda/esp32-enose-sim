/*
 * web_client.cpp - Serialisasi JSON Skema 2 & Klien HTTP Gaya Arduino-ESP32 (HTTPClient.h)
 * Menggunakan HTTPClient resmi Arduino-ESP32 (berjalan di atas esp_http_client ESP-IDF).
 */
#include "web_client.h"
#include "board_pins.h"

#include <Arduino.h>
#include <HTTPClient.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *CLASS_LABELS[3] = {"BAIK", "MARJINAL", "BURUK"};

static int http_post_json(const char *path, const char *body, String &out_resp) {
    char url[160];
    snprintf(url, sizeof(url), "%s%s", WEB_SERVER_BASE_URL, path);

    HTTPClient http;
    if (!http.begin(url)) return -1;
    http.setTimeout(3000);
    http.addHeader("Content-Type", "application/json");
    int code = http.POST(body);
    if (code > 0) {
        out_resp = http.getString();
    } else {
        out_resp = String("");
    }
    http.end();
    return code;
}

/* Parser ringan tanpa pustaka eksternal untuk respons JSON inferensi dari F3b */
static bool parse_infer_response(const char *json, WebInferResult *out) {
    const char *p_cls = strstr(json, "\"class_id\"");
    const char *p_pr  = strstr(json, "\"probs\"");
    if (!p_cls || !p_pr) return false;

    const char *colon = strchr(p_cls, ':');
    if (!colon) return false;
    int cid = atoi(colon + 1);
    if (cid < 0 || cid > 2) return false;

    const char *br = strchr(p_pr, '[');
    if (!br) return false;
    float p0 = 0.0f, p1 = 0.0f, p2 = 0.0f;
    if (sscanf(br + 1, " %f , %f , %f", &p0, &p1, &p2) != 3) {
        return false;
    }

    out->class_id = cid;
    out->probs[0] = p0;
    out->probs[1] = p1;
    out->probs[2] = p2;
    snprintf(out->model_version, sizeof(out->model_version), "web-ens-4ch-v1");

    const char *p_ver = strstr(json, "\"model_version\"");
    if (p_ver) {
        const char *c2 = strchr(p_ver, ':');
        const char *q1 = c2 ? strchr(c2, '"') : nullptr;
        const char *q2 = q1 ? strchr(q1 + 1, '"') : nullptr;
        if (q1 && q2 && q2 > q1 + 1) {
            size_t len = (size_t)(q2 - (q1 + 1));
            if (len >= sizeof(out->model_version)) len = sizeof(out->model_version) - 1;
            memcpy(out->model_version, q1 + 1, len);
            out->model_version[len] = '\0';
        }
    }
    return true;
}

bool web_client_infer(
    const char *sample_id,
    const char *farmer_code,
    const float features[FEAT_TOTAL_LEN],
    WebInferResult *out_res
) {
    char body[1024];
    int n = snprintf(
        body, sizeof(body),
        "{\"schema\":2,\"sample_id\":\"%s\",\"farmer_code\":\"%s\",\"features\":[",
        sample_id, farmer_code
    );
    if (n < 0 || (size_t)n >= sizeof(body)) return false;

    for (int i = 0; i < FEAT_TOTAL_LEN; i++) {
        int w = snprintf(
            body + n, sizeof(body) - (size_t)n,
            "%s%.5f", (i == 0 ? "" : ","), features[i]
        );
        if (w < 0 || (size_t)(n + w) >= sizeof(body) - 4) return false;
        n += w;
    }
    snprintf(body + n, sizeof(body) - (size_t)n, "]}");

    String resp;
    int code = http_post_json("/api/v1/infer", body, resp);
    if (code != 200) {
        Serial.printf("[WEB] Inferensi %s gagal (HTTP %d) -> pindah ke model cadangan\n", sample_id, code);
        return false;
    }
    if (!parse_infer_response(resp.c_str(), out_res)) {
        Serial.printf("[WEB] Balasan inferensi %s tidak sah -> pindah ke model cadangan\n", sample_id);
        return false;
    }
    return true;
}

int web_client_build_record_json(const Schema2Record *rec, char *out_buf, size_t buf_size) {
    int cid = (rec->class_id >= 0 && rec->class_id <= 2) ? rec->class_id : 0;
    float max_p = fmaxf(rec->probs[0], fmaxf(rec->probs[1], rec->probs[2]));
    int low_conf = (max_p < 0.60f) ? 1 : 0;

    return snprintf(
        out_buf, buf_size,
        "{\"schema\":2,\"sample_id\":\"%s\",\"device_id\":\"%s\","
        "\"farmer_code\":\"%s\",\"measured_at\":%u,"
        "\"class\":\"%s\",\"scores\":[%.4f,%.4f,%.4f],"
        "\"source\":\"%s\",\"model_version\":\"%s\",\"low_confidence\":%s,"
        "\"t_milk\":%.2f,\"t_cell\":%.2f,\"rh_cell\":%.1f,\"cycle_s\":%d}",
        rec->sample_id,
        rec->device_id,
        rec->farmer_code,
        rec->measured_at,
        CLASS_LABELS[cid],
        rec->probs[0], rec->probs[1], rec->probs[2],
        rec->source,
        rec->model_version,
        low_conf ? "true" : "false",
        rec->t_milk_c, rec->t_cell_c, rec->rh_cell_pct,
        rec->cycle_s
    );
}

bool web_client_send_record_json(const char *json_payload) {
    String resp;
    int code = http_post_json("/api/v1/records", json_payload, resp);
    return (code == 200 && strstr(resp.c_str(), "\"ack\"") != nullptr);
}
