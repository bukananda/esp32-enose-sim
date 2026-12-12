/*
 * offline_queue.cpp - Implementasi Ring Buffer 64 Catatan + CRC-16 CCITT (DFD D1, Arduino-ESP32)
 */
#include "offline_queue.h"
#include "web_client.h"

#include <Arduino.h>

#include <stdio.h>
#include <string.h>

typedef struct {
    bool     used;
    uint16_t crc16;
    char     sample_id[24];
    char     payload[OFFLINE_MAX_PAYLOAD];
} QueueSlot;

static QueueSlot g_slots[OFFLINE_QUEUE_CAPACITY];
static int g_head = 0;
static int g_tail = 0;
static OfflineQueueStats g_stats;

static uint16_t crc16_ccitt(const char *data, size_t len) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint8_t)data[i]) << 8;
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

void offline_queue_init(void) {
    memset(g_slots, 0, sizeof(g_slots));
    g_head = 0;
    g_tail = 0;
    memset(&g_stats, 0, sizeof(g_stats));
    g_stats.capacity = OFFLINE_QUEUE_CAPACITY;
}

bool offline_queue_push(const char *sample_id, const char *json_payload) {
    if (g_stats.pending >= OFFLINE_QUEUE_CAPACITY) {
        Serial.printf("[D1] Antrean luring penuh (%d/%d) - catatan %s ditolak\n",
                      g_stats.pending, OFFLINE_QUEUE_CAPACITY, sample_id);
        return false;
    }
    QueueSlot *s = &g_slots[g_tail];
    s->used = true;
    snprintf(s->sample_id, sizeof(s->sample_id), "%s", sample_id ? sample_id : "");
    snprintf(s->payload, sizeof(s->payload), "%s", json_payload ? json_payload : "");
    s->crc16 = crc16_ccitt(s->payload, strlen(s->payload));

    g_tail = (g_tail + 1) % OFFLINE_QUEUE_CAPACITY;
    g_stats.pending++;
    g_stats.total_pushed++;
    return true;
}

int offline_queue_flush(int max_items) {
    int sent = 0;
    while (g_stats.pending > 0 && sent < max_items) {
        QueueSlot *s = &g_slots[g_head];
        uint16_t chk = crc16_ccitt(s->payload, strlen(s->payload));
        if (chk != s->crc16) {
            Serial.printf("[D1] CRC-16 tidak cocok pada %s -> dilewati\n", s->sample_id);
            g_stats.crc_errors++;
            s->used = false;
            g_head = (g_head + 1) % OFFLINE_QUEUE_CAPACITY;
            g_stats.pending--;
            continue;
        }
        if (web_client_send_record_json(s->payload)) {
            Serial.printf("[D1] Sinkron %s -> ACK 200 OK (sisa antrean: %d)\n",
                          s->sample_id, g_stats.pending - 1);
            s->used = false;
            g_head = (g_head + 1) % OFFLINE_QUEUE_CAPACITY;
            g_stats.pending--;
            g_stats.total_acked++;
            sent++;
        } else {
            break;
        }
    }
    return sent;
}

OfflineQueueStats offline_queue_stats(void) {
    return g_stats;
}
