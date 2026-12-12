/*
 * offline_queue.h - Jurnal & Antrean Luring Lokal D1 (F4.2 - Ring Buffer 64 Catatan + CRC-16)
 * Kapasitas desain 64 catatan (>= 20 syarat B200 #8), pemeriksaan integritas CRC-16 CCITT,
 * dan pengiriman ulang hanya menghapus entri setelah menerima ACK 200 dari server.
 */
#ifndef OFFLINE_QUEUE_H
#define OFFLINE_QUEUE_H

#include <stdbool.h>
#include <stdint.h>

#define OFFLINE_QUEUE_CAPACITY 64
#define OFFLINE_MAX_PAYLOAD    512

typedef struct {
    int pending;
    int capacity;
    int total_pushed;
    int total_acked;
    int crc_errors;
} OfflineQueueStats;

void offline_queue_init(void);
bool offline_queue_push(const char *sample_id, const char *json_payload);
int  offline_queue_flush(int max_items);
OfflineQueueStats offline_queue_stats(void);

#endif /* OFFLINE_QUEUE_H */
