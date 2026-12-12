/*
 * esp_idf_sim_runtime.c - Runtime Kompatibilitas ESP-IDF v5.x + Spesifikasi ESP32-WROOM-32 V2.9
 *
 * Menjalankan fungsi standar ESP-IDF `void app_main(void)` secara deterministik
 * dengan sinkronisasi pthread pada `vTaskDelay()`, sekaligus menegakkan aturan fisik
 * dari Datasheet ESP32-WROOM-32 V2.9 (Bab 2.2, 2.3 Tabel 3, 3.2, 4, dan 5.1-5.3).
 */
#define HAL_SIM_BUILD
#include "../../firmware/hal.h"

#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_err.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "onewire_bus.h"

#include <pthread.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Entry point standar ESP-IDF yang didefinisikan oleh firmware (main.c) */
extern void app_main(void);

/* ==================== Callback HAL Simulator ==================== */
static HalSimCallbacks g_cb;
static bool g_cb_bound = false;

void hal_sim_bind(const HalSimCallbacks *callbacks) {
    if (callbacks) {
        g_cb = *callbacks;
        g_cb_bound = true;
    } else {
        memset(&g_cb, 0, sizeof(g_cb));
        g_cb_bound = false;
    }
}

static void sim_emit_log(const char *tag, const char *fmt, ...) {
    char buf[384];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (g_cb_bound && g_cb.log_msg) {
        g_cb.log_msg(tag ? tag : "IDF", buf);
    } else {
        fprintf(stderr, "[%s] %s\n", tag ? tag : "IDF", buf);
    }
}

/* ==================== Aturan Hardware ESP32-WROOM-32 V2.9 ==================== */

/* GPIO yang tidak ada pada silikon ESP32-D0WD */
static bool is_valid_esp32_gpio(int g) {
    if (g < 0 || g > 39) return false;
    if (g == 20 || g == 24 || (g >= 28 && g <= 31) || g == 37 || g == 38) return false;
    return true;
}

/* Bab 2.2, 3.2, 4: GPIO6-11 terpakai SPI Flash internal modul WROOM-32 */
static bool is_spi_flash_gpio(int g) {
    return (g >= 6 && g <= 11);
}

/* Tabel 2: GPIO34, 35, 36 (SENSOR_VP), 39 (SENSOR_VN) adalah input-only & tanpa pull internal */
static bool is_input_only_gpio(int g) {
    return (g == 34 || g == 35 || g == 36 || g == 39);
}

/* Bab 2.3 & Tabel 3: 5 Strapping Pins ESP32 */
static bool is_strapping_gpio(int g) {
    return (g == 0 || g == 2 || g == 5 || g == 12 || g == 15);
}

/* ==================== Status Boot & Thread Deterministik app_main ==================== */

typedef enum {
    BOOT_SPI_OK = 0,
    BOOT_HELD_IN_RESET = 1,   /* Pin EN (CHIP_PU) LOW <= 0,6 V */
    BOOT_ERR_MTDI_1V8 = 2,    /* GPIO12 (MTDI) HIGH saat boot -> Flash 3,3V gagal */
    BOOT_DOWNLOAD_MODE = 3,   /* GPIO0 LOW saat boot -> UART Download Boot */
    BOOT_PANIC_ABORT = 4      /* ESP_ERROR_CHECK gagal */
} WroomBootState;

static pthread_mutex_t g_mtx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t  g_cv  = PTHREAD_COND_INITIALIZER;
static pthread_t       g_thread;
static bool            g_thread_alive   = false;
static bool            g_worker_paused  = true;
static bool            g_worker_exited  = false;
static bool            g_stop_requested = false;

static uint64_t        g_sim_ms         = 0;
static uint64_t        g_wake_ms        = 0;
static uint64_t        g_limit_ms       = 999;
static WroomBootState  g_boot_state     = BOOT_SPI_OK;
static char            g_fault_msg[96]  = "";
static uint8_t         g_strapping_bits = 0;

/* Cache status keluaran GPIO & LEDC */
static uint8_t  g_gpio_out_state[40];
static uint32_t g_ledc_timer_max_duty[2][4];
static int      g_ledc_ch_gpio[2][8];
static int      g_ledc_ch_timer[2][8];
static uint32_t g_ledc_ch_pending_duty[2][8];

static void stop_worker_if_running(void) {
    if (!g_thread_alive) return;
    pthread_mutex_lock(&g_mtx);
    g_stop_requested = true;
    pthread_cond_broadcast(&g_cv);
    pthread_mutex_unlock(&g_mtx);

    pthread_join(g_thread, NULL);
    g_thread_alive = false;
}

static void *app_main_worker(void *arg) {
    (void)arg;
    app_main();

    pthread_mutex_lock(&g_mtx);
    g_worker_exited = true;
    g_worker_paused = true;
    pthread_cond_broadcast(&g_cv);
    pthread_mutex_unlock(&g_mtx);
    return NULL;
}

/* ==================== Implementasi esp_err.h & esp_log.h ==================== */

const char *esp_err_to_name(esp_err_t code) {
    switch (code) {
        case ESP_OK:                   return "ESP_OK";
        case ESP_FAIL:                 return "ESP_FAIL";
        case ESP_ERR_NO_MEM:           return "ESP_ERR_NO_MEM";
        case ESP_ERR_INVALID_ARG:      return "ESP_ERR_INVALID_ARG";
        case ESP_ERR_INVALID_STATE:    return "ESP_ERR_INVALID_STATE";
        case ESP_ERR_INVALID_SIZE:     return "ESP_ERR_INVALID_SIZE";
        case ESP_ERR_NOT_FOUND:        return "ESP_ERR_NOT_FOUND";
        case ESP_ERR_NOT_SUPPORTED:    return "ESP_ERR_NOT_SUPPORTED";
        case ESP_ERR_TIMEOUT:          return "ESP_ERR_TIMEOUT";
        case ESP_ERR_INVALID_RESPONSE: return "ESP_ERR_INVALID_RESPONSE";
        default:                       return "ESP_ERR_UNKNOWN";
    }
}

void _esp_error_check_failed(esp_err_t rc, const char *file, int line, const char *expr) {
    sim_emit_log("ESP_ERR", "ESP_ERROR_CHECK gagal: %s (0x%x) pada %s:%d -> %s",
                 esp_err_to_name(rc), (unsigned)rc, file, line, expr);
    pthread_mutex_lock(&g_mtx);
    g_boot_state = BOOT_PANIC_ABORT;
    snprintf(g_fault_msg, sizeof(g_fault_msg), "ABORT %s (%s)", esp_err_to_name(rc), expr);
    g_worker_exited = true;
    g_worker_paused = true;
    pthread_cond_broadcast(&g_cv);
    pthread_mutex_unlock(&g_mtx);
    pthread_exit(NULL);
}

void esp_log_write_sim(esp_log_level_t level, const char *tag, const char *fmt, ...) {
    static const char LCH[6] = {' ', 'E', 'W', 'I', 'D', 'V'};
    char msg[320];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);

    char out_tag[48];
    char ch = (level >= 0 && level <= ESP_LOG_VERBOSE) ? LCH[level] : 'I';
    snprintf(out_tag, sizeof(out_tag), "%c (%llu) %s", ch, (unsigned long long)g_sim_ms, tag ? tag : "APP");
    sim_emit_log(out_tag, "%s", msg);
}

/* ==================== Implementasi FreeRTOS & esp_timer ==================== */

TickType_t xTaskGetTickCount(void) {
    return (TickType_t)g_sim_ms;
}

int64_t esp_timer_get_time(void) {
    return (int64_t)(g_sim_ms * 1000ULL);
}

void vTaskDelay(const TickType_t xTicksToDelay) {
    pthread_mutex_lock(&g_mtx);
    if (g_stop_requested) {
        pthread_mutex_unlock(&g_mtx);
        pthread_exit(NULL);
    }
    uint64_t wait_ms = (xTicksToDelay > 0) ? (uint64_t)xTicksToDelay : 1ULL;
    uint64_t target = g_sim_ms + wait_ms;
    /* Delay singkat (< batas slot 1 detik, mis. reset/init SPI 20-120 ms) langsung tuntas di slot yang sama */
    if (target <= g_limit_ms) {
        g_sim_ms = target;
        pthread_mutex_unlock(&g_mtx);
        return;
    }

    g_wake_ms = target;
    g_worker_paused = true;
    pthread_cond_broadcast(&g_cv);

    while (!g_stop_requested && g_limit_ms < g_wake_ms) {
        pthread_cond_wait(&g_cv, &g_mtx);
    }
    if (g_stop_requested) {
        pthread_mutex_unlock(&g_mtx);
        pthread_exit(NULL);
    }
    g_sim_ms = g_wake_ms;
    g_worker_paused = false;
    pthread_mutex_unlock(&g_mtx);
}

/* ==================== Implementasi driver/gpio.h (ESP-IDF v5.x) ==================== */

esp_err_t gpio_config(const gpio_config_t *cfg) {
    if (!cfg || cfg->pin_bit_mask == 0) return ESP_ERR_INVALID_ARG;

    for (int g = 0; g < GPIO_NUM_MAX; g++) {
        if (!((cfg->pin_bit_mask >> g) & 1ULL)) continue;

        if (!is_valid_esp32_gpio(g)) {
            sim_emit_log("WROOM", "DITOLAK: GPIO%d tidak tersedia pada ESP32-WROOM-32!", g);
            return ESP_ERR_INVALID_ARG;
        }
        if (is_spi_flash_gpio(g)) {
            sim_emit_log("WROOM", "DITOLAK (Bab 2.2/3.2): GPIO%d terpakai SPI Flash internal!", g);
            return ESP_ERR_INVALID_ARG;
        }
        bool wants_out = (cfg->mode == GPIO_MODE_OUTPUT || cfg->mode == GPIO_MODE_OUTPUT_OD ||
                          cfg->mode == GPIO_MODE_INPUT_OUTPUT || cfg->mode == GPIO_MODE_INPUT_OUTPUT_OD);
        if (is_input_only_gpio(g)) {
            if (wants_out) {
                sim_emit_log("WROOM", "DITOLAK (Tabel 2): GPIO%d khusus INPUT-ONLY, tidak bisa OUTPUT!", g);
                return ESP_ERR_INVALID_ARG;
            }
            if (cfg->pull_up_en == GPIO_PULLUP_ENABLE || cfg->pull_down_en == GPIO_PULLDOWN_ENABLE) {
                sim_emit_log("WROOM", "DITOLAK (Tabel 2): GPIO%d tidak punya pull-up/pull-down internal!", g);
                return ESP_ERR_INVALID_ARG;
            }
        }
        if (is_strapping_gpio(g)) {
            sim_emit_log("WROOM", "Catatan (Bab 2.3): GPIO%d adalah strapping pin boot ESP32-WROOM-32", g);
        }

        int pull = HAL_PULL_NONE;
        if (cfg->pull_up_en == GPIO_PULLUP_ENABLE) pull = HAL_PULL_UP;
        else if (cfg->pull_down_en == GPIO_PULLDOWN_ENABLE) pull = HAL_PULL_DOWN;

        if (g_cb_bound && g_cb.gpio_config) {
            g_cb.gpio_config(g, wants_out ? HAL_GPIO_OUTPUT : HAL_GPIO_INPUT, pull);
        }
    }
    return ESP_OK;
}

esp_err_t gpio_reset_pin(gpio_num_t gpio_num) {
    int g = (int)gpio_num;
    if (!is_valid_esp32_gpio(g) || is_spi_flash_gpio(g)) return ESP_ERR_INVALID_ARG;
    g_gpio_out_state[g] = 0;
    if (g_cb_bound && g_cb.gpio_config) {
        g_cb.gpio_config(g, HAL_GPIO_INPUT, HAL_PULL_NONE);
    }
    return ESP_OK;
}

esp_err_t gpio_set_direction(gpio_num_t gpio_num, gpio_mode_t mode) {
    gpio_config_t c = {
        .pin_bit_mask = (gpio_num >= 0 && gpio_num < GPIO_NUM_MAX) ? (1ULL << gpio_num) : 0ULL,
        .mode = mode,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE
    };
    return gpio_config(&c);
}

esp_err_t gpio_set_pull_mode(gpio_num_t gpio_num, gpio_pull_mode_t pull) {
    int g = (int)gpio_num;
    if (!is_valid_esp32_gpio(g) || is_spi_flash_gpio(g)) return ESP_ERR_INVALID_ARG;
    if (is_input_only_gpio(g) && pull != GPIO_FLOATING) return ESP_ERR_INVALID_ARG;
    int hp = (pull == GPIO_PULLUP_ONLY) ? HAL_PULL_UP : ((pull == GPIO_PULLDOWN_ONLY) ? HAL_PULL_DOWN : HAL_PULL_NONE);
    if (g_cb_bound && g_cb.gpio_config) g_cb.gpio_config(g, HAL_GPIO_INPUT, hp);
    return ESP_OK;
}

esp_err_t gpio_set_level(gpio_num_t gpio_num, uint32_t level) {
    int g = (int)gpio_num;
    if (!is_valid_esp32_gpio(g) || is_spi_flash_gpio(g) || is_input_only_gpio(g)) {
        return ESP_ERR_INVALID_ARG;
    }
    g_gpio_out_state[g] = level ? 1 : 0;
    if (g_cb_bound && g_cb.gpio_write) {
        g_cb.gpio_write(g, level ? 1 : 0);
    }
    return ESP_OK;
}

int gpio_get_level(gpio_num_t gpio_num) {
    int g = (int)gpio_num;
    if (!is_valid_esp32_gpio(g) || is_spi_flash_gpio(g)) return 0;
    if (g_cb_bound && g_cb.gpio_read) return g_cb.gpio_read(g) ? 1 : 0;
    return 0;
}

/* ==================== Implementasi driver/ledc.h (ESP-IDF v5.x) ==================== */

esp_err_t ledc_timer_config(const ledc_timer_config_t *tc) {
    if (!tc || tc->speed_mode >= LEDC_SPEED_MODE_MAX || tc->timer_num >= LEDC_TIMER_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    uint32_t bits = (uint32_t)tc->duty_resolution;
    if (bits < 1 || bits > 16) return ESP_ERR_INVALID_ARG;
    g_ledc_timer_max_duty[tc->speed_mode][tc->timer_num] = (1U << bits) - 1U;
    return ESP_OK;
}

esp_err_t ledc_channel_config(const ledc_channel_config_t *cc) {
    if (!cc || cc->speed_mode >= LEDC_SPEED_MODE_MAX || cc->channel >= LEDC_CHANNEL_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    if (!is_valid_esp32_gpio(cc->gpio_num) || is_spi_flash_gpio(cc->gpio_num) || is_input_only_gpio(cc->gpio_num)) {
        return ESP_ERR_INVALID_ARG;
    }
    g_ledc_ch_gpio[cc->speed_mode][cc->channel] = cc->gpio_num;
    g_ledc_ch_timer[cc->speed_mode][cc->channel] = cc->timer_sel;
    g_ledc_ch_pending_duty[cc->speed_mode][cc->channel] = cc->duty;

    if (g_cb_bound && g_cb.ledc_setup) {
        g_cb.ledc_setup((int)cc->channel, cc->gpio_num, 1000, 10);
    }
    return ledc_update_duty(cc->speed_mode, cc->channel);
}

esp_err_t ledc_set_duty(ledc_mode_t speed_mode, ledc_channel_t channel, uint32_t duty) {
    if (speed_mode >= LEDC_SPEED_MODE_MAX || channel >= LEDC_CHANNEL_MAX) return ESP_ERR_INVALID_ARG;
    g_ledc_ch_pending_duty[speed_mode][channel] = duty;
    return ESP_OK;
}

esp_err_t ledc_update_duty(ledc_mode_t speed_mode, ledc_channel_t channel) {
    if (speed_mode >= LEDC_SPEED_MODE_MAX || channel >= LEDC_CHANNEL_MAX) return ESP_ERR_INVALID_ARG;
    int tmr = g_ledc_ch_timer[speed_mode][channel];
    uint32_t max_d = g_ledc_timer_max_duty[speed_mode][tmr];
    if (max_d == 0) max_d = 1023U;
    uint32_t d = g_ledc_ch_pending_duty[speed_mode][channel];
    uint32_t scaled_10bit = (uint32_t)(((uint64_t)d * 1023ULL) / max_d);
    if (scaled_10bit > 1023U) scaled_10bit = 1023U;
    if (g_cb_bound && g_cb.ledc_set_duty) {
        g_cb.ledc_set_duty((int)channel, scaled_10bit);
    }
    return ESP_OK;
}

/* ==================== Implementasi driver/i2c_master.h (ESP-IDF v5.x) ==================== */

struct i2c_master_bus_t {
    i2c_port_num_t port;
    int sda;
    int scl;
};

struct i2c_master_dev_t {
    i2c_master_bus_handle_t bus;
    uint8_t addr_7bit;
    uint32_t speed_hz;
};

esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t *cfg, i2c_master_bus_handle_t *ret_bus) {
    if (!cfg || !ret_bus) return ESP_ERR_INVALID_ARG;
    if (!is_valid_esp32_gpio(cfg->sda_io_num) || !is_valid_esp32_gpio(cfg->scl_io_num) ||
        is_spi_flash_gpio(cfg->sda_io_num) || is_spi_flash_gpio(cfg->scl_io_num) ||
        is_input_only_gpio(cfg->sda_io_num) || is_input_only_gpio(cfg->scl_io_num)) {
        return ESP_ERR_INVALID_ARG;
    }
    struct i2c_master_bus_t *b = (struct i2c_master_bus_t *)calloc(1, sizeof(*b));
    if (!b) return ESP_ERR_NO_MEM;
    b->port = cfg->i2c_port;
    b->sda = (int)cfg->sda_io_num;
    b->scl = (int)cfg->scl_io_num;
    if (g_cb_bound && g_cb.i2c_init) {
        g_cb.i2c_init((int)b->port, b->sda, b->scl, 100000U);
    }
    *ret_bus = b;
    return ESP_OK;
}

esp_err_t i2c_del_master_bus(i2c_master_bus_handle_t bus_handle) {
    free(bus_handle);
    return ESP_OK;
}

esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t bus, const i2c_device_config_t *cfg, i2c_master_dev_handle_t *ret_dev) {
    if (!bus || !cfg || !ret_dev) return ESP_ERR_INVALID_ARG;
    struct i2c_master_dev_t *d = (struct i2c_master_dev_t *)calloc(1, sizeof(*d));
    if (!d) return ESP_ERR_NO_MEM;
    d->bus = bus;
    d->addr_7bit = (uint8_t)(cfg->device_address & 0x7F);
    d->speed_hz = cfg->scl_speed_hz;
    *ret_dev = d;
    return ESP_OK;
}

esp_err_t i2c_master_bus_rm_device(i2c_master_dev_handle_t handle) {
    free(handle);
    return ESP_OK;
}

esp_err_t i2c_master_probe(i2c_master_bus_handle_t bus, uint16_t address, int xfer_timeout_ms) {
    (void)xfer_timeout_ms;
    if (!bus || !g_cb_bound || !g_cb.i2c_transfer) return ESP_FAIL;
    int rc = g_cb.i2c_transfer((int)bus->port, (uint8_t)(address & 0x7F), NULL, 0, NULL, 0);
    return (rc == 0) ? ESP_OK : ESP_ERR_NOT_FOUND;
}

esp_err_t i2c_master_transmit(i2c_master_dev_handle_t dev, const uint8_t *tx, size_t tx_len, int timeout_ms) {
    (void)timeout_ms;
    if (!dev || !dev->bus || !g_cb_bound || !g_cb.i2c_transfer) return ESP_FAIL;
    int rc = g_cb.i2c_transfer((int)dev->bus->port, dev->addr_7bit, tx, (int)tx_len, NULL, 0);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

esp_err_t i2c_master_receive(i2c_master_dev_handle_t dev, uint8_t *rx, size_t rx_len, int timeout_ms) {
    (void)timeout_ms;
    if (!dev || !dev->bus || !g_cb_bound || !g_cb.i2c_transfer) return ESP_FAIL;
    int rc = g_cb.i2c_transfer((int)dev->bus->port, dev->addr_7bit, NULL, 0, rx, (int)rx_len);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

esp_err_t i2c_master_transmit_receive(
    i2c_master_dev_handle_t dev,
    const uint8_t *tx, size_t tx_len,
    uint8_t *rx, size_t rx_len,
    int timeout_ms
) {
    (void)timeout_ms;
    if (!dev || !dev->bus || !g_cb_bound || !g_cb.i2c_transfer) return ESP_FAIL;
    int rc = g_cb.i2c_transfer((int)dev->bus->port, dev->addr_7bit, tx, (int)tx_len, rx, (int)rx_len);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

/* ==================== Implementasi onewire_bus.h (1-Wire GPIO4) ==================== */

struct onewire_bus_t {
    int gpio_num;
};

esp_err_t onewire_new_bus_rmt(const onewire_bus_config_t *bus_config, onewire_bus_handle_t *ret_bus) {
    if (!bus_config || !ret_bus) return ESP_ERR_INVALID_ARG;
    int g = (int)bus_config->bus_gpio_num;
    if (!is_valid_esp32_gpio(g) || is_spi_flash_gpio(g) || is_input_only_gpio(g)) {
        return ESP_ERR_INVALID_ARG;
    }
    struct onewire_bus_t *b = (struct onewire_bus_t *)calloc(1, sizeof(*b));
    if (!b) return ESP_ERR_NO_MEM;
    b->gpio_num = g;
    if (g_cb_bound && g_cb.gpio_config) {
        g_cb.gpio_config(g, HAL_GPIO_INPUT, HAL_PULL_NONE);
    }
    *ret_bus = b;
    return ESP_OK;
}

esp_err_t onewire_bus_reset(onewire_bus_handle_t bus) {
    if (!bus || !g_cb_bound || !g_cb.onewire_reset) return ESP_ERR_NOT_FOUND;
    return g_cb.onewire_reset(bus->gpio_num) ? ESP_OK : ESP_ERR_NOT_FOUND;
}

esp_err_t onewire_ds18b20_read_scratchpad(onewire_bus_handle_t bus, int device_index, uint8_t scratchpad_9[9]) {
    if (!bus || !scratchpad_9 || !g_cb_bound || !g_cb.onewire_read_scratchpad) return ESP_ERR_NOT_FOUND;
    int rc = g_cb.onewire_read_scratchpad(bus->gpio_num, device_index, scratchpad_9);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

/* ==================== Implementasi driver/spi_master.h (ESP-IDF v5.x) ==================== */

typedef struct {
    bool initialized;
    int sck;
    int miso;
    int mosi;
} SimSpiBus;

struct spi_device_t {
    spi_host_device_t host;
    int cs_gpio;
    uint32_t clk_hz;
};

static SimSpiBus g_spi_buses[SPI_HOST_MAX];

esp_err_t spi_bus_initialize(spi_host_device_t host_id, const spi_bus_config_t *bus_config, spi_dma_chan_t dma_chan) {
    (void)dma_chan;
    if (host_id < SPI1_HOST || host_id >= SPI_HOST_MAX || !bus_config) return ESP_ERR_INVALID_ARG;
    int sck = bus_config->sclk_io_num;
    int mosi = bus_config->mosi_io_num;
    int miso = bus_config->miso_io_num;

    if (sck >= 0 && (!is_valid_esp32_gpio(sck) || is_spi_flash_gpio(sck) || is_input_only_gpio(sck))) {
        sim_emit_log("WROOM", "DITOLAK (SPI): SCK GPIO%d tidak valid sebagai output ESP32!", sck);
        return ESP_ERR_INVALID_ARG;
    }
    if (mosi >= 0 && (!is_valid_esp32_gpio(mosi) || is_spi_flash_gpio(mosi) || is_input_only_gpio(mosi))) {
        sim_emit_log("WROOM", "DITOLAK (SPI): MOSI GPIO%d tidak valid sebagai output ESP32!", mosi);
        return ESP_ERR_INVALID_ARG;
    }
    if (miso >= 0 && (!is_valid_esp32_gpio(miso) || is_spi_flash_gpio(miso))) {
        sim_emit_log("WROOM", "DITOLAK (SPI): MISO GPIO%d tidak valid pada ESP32!", miso);
        return ESP_ERR_INVALID_ARG;
    }

    g_spi_buses[host_id].initialized = true;
    g_spi_buses[host_id].sck = sck;
    g_spi_buses[host_id].miso = miso;
    g_spi_buses[host_id].mosi = mosi;

    if (g_cb_bound && g_cb.spi_init) {
        g_cb.spi_init((int)host_id, sck, miso, mosi, -1, 15000000U);
    }
    return ESP_OK;
}

esp_err_t spi_bus_free(spi_host_device_t host_id) {
    if (host_id < SPI1_HOST || host_id >= SPI_HOST_MAX) return ESP_ERR_INVALID_ARG;
    g_spi_buses[host_id].initialized = false;
    return ESP_OK;
}

esp_err_t spi_bus_add_device(spi_host_device_t host_id, const spi_device_interface_config_t *dev_config, spi_device_handle_t *handle) {
    if (host_id < SPI1_HOST || host_id >= SPI_HOST_MAX || !dev_config || !handle) return ESP_ERR_INVALID_ARG;
    if (!g_spi_buses[host_id].initialized) return ESP_ERR_INVALID_STATE;
    struct spi_device_t *dev = (struct spi_device_t *)calloc(1, sizeof(*dev));
    if (!dev) return ESP_ERR_NO_MEM;
    dev->host = host_id;
    dev->cs_gpio = dev_config->spics_io_num;
    dev->clk_hz = (dev_config->clock_speed_hz > 0) ? (uint32_t)dev_config->clock_speed_hz : 15000000U;
    if (g_cb_bound && g_cb.spi_init) {
        g_cb.spi_init((int)host_id, g_spi_buses[host_id].sck, g_spi_buses[host_id].miso,
                      g_spi_buses[host_id].mosi, dev->cs_gpio, dev->clk_hz);
    }
    *handle = dev;
    return ESP_OK;
}

esp_err_t spi_bus_remove_device(spi_device_handle_t handle) {
    free(handle);
    return ESP_OK;
}

esp_err_t spi_device_polling_transmit(spi_device_handle_t handle, spi_transaction_t *trans_desc) {
    if (!handle || !trans_desc) return ESP_ERR_INVALID_ARG;
    if (!g_cb_bound || !g_cb.spi_transfer) return ESP_FAIL;

    int byte_len = (int)((trans_desc->length + 7U) / 8U);
    if (byte_len <= 0) return ESP_OK;

    const uint8_t *tx = (trans_desc->flags & SPI_TRANS_USE_TXDATA)
        ? trans_desc->tx_data
        : (const uint8_t *)trans_desc->tx_buffer;
    uint8_t *rx = (trans_desc->flags & SPI_TRANS_USE_RXDATA)
        ? trans_desc->rx_data
        : (uint8_t *)trans_desc->rx_buffer;

    if (handle->cs_gpio >= 0) {
        gpio_set_level((gpio_num_t)handle->cs_gpio, 0);
    }
    int rc = g_cb.spi_transfer((int)handle->host, tx, rx, byte_len);
    if (handle->cs_gpio >= 0) {
        gpio_set_level((gpio_num_t)handle->cs_gpio, 1);
    }
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

esp_err_t spi_device_transmit(spi_device_handle_t handle, spi_transaction_t *trans_desc) {
    return spi_device_polling_transmit(handle, trans_desc);
}

/* ==================== Implementasi esp_http_client.h (ESP-IDF v5.x) ==================== */

struct esp_http_client {
    char                     path[128];
    esp_http_client_method_t method;
    const char              *post_data;
    int                      post_len;
    http_event_handle_cb     event_handler;
    void                    *user_data;
    int                      status_code;
};

esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *config) {
    if (!config) return NULL;
    struct esp_http_client *c = (struct esp_http_client *)calloc(1, sizeof(*c));
    if (!c) return NULL;
    const char *src = config->path ? config->path : (config->url ? config->url : "/");
    /* Jika berupa URL penuh http://host/api/..., ekstrak bagian path mulai '/' setelah host */
    if (strncmp(src, "http://", 7) == 0 || strncmp(src, "https://", 8) == 0) {
        const char *slash = strchr(src + 8, '/');
        src = slash ? slash : "/";
    }
    snprintf(c->path, sizeof(c->path), "%s", src);
    c->method = config->method;
    c->event_handler = config->event_handler;
    c->user_data = config->user_data;
    c->status_code = -1;
    return c;
}

esp_err_t esp_http_client_set_method(esp_http_client_handle_t client, esp_http_client_method_t method) {
    if (!client) return ESP_ERR_INVALID_ARG;
    client->method = method;
    return ESP_OK;
}

esp_err_t esp_http_client_set_header(esp_http_client_handle_t client, const char *key, const char *value) {
    (void)key; (void)value;
    return client ? ESP_OK : ESP_ERR_INVALID_ARG;
}

esp_err_t esp_http_client_set_post_field(esp_http_client_handle_t client, const char *data, int len) {
    if (!client) return ESP_ERR_INVALID_ARG;
    client->post_data = data;
    client->post_len = len;
    return ESP_OK;
}

esp_err_t esp_http_client_perform(esp_http_client_handle_t client) {
    if (!client || !g_cb_bound || !g_cb.http_post) return ESP_FAIL;
    char resp[512];
    memset(resp, 0, sizeof(resp));
    int code = g_cb.http_post(client->path, client->post_data ? client->post_data : "", resp, (int)sizeof(resp));
    client->status_code = code;
    if (code < 0) return ESP_FAIL;
    if (client->event_handler && resp[0] != '\0') {
        esp_http_client_event_t evt;
        memset(&evt, 0, sizeof(evt));
        evt.event_id = HTTP_EVENT_ON_DATA;
        evt.client = client;
        evt.data = resp;
        evt.data_len = (int)strlen(resp);
        evt.user_data = client->user_data;
        client->event_handler(&evt);
    }
    return ESP_OK;
}

int esp_http_client_get_status_code(esp_http_client_handle_t client) {
    return client ? client->status_code : -1;
}

esp_err_t esp_http_client_cleanup(esp_http_client_handle_t client) {
    free(client);
    return ESP_OK;
}

/* ==================== Antarmuka Runtime Simulator (fw_setup / fw_loop_1s) ==================== */

void fw_setup(void) {
    stop_worker_if_running();

    memset(g_gpio_out_state, 0, sizeof(g_gpio_out_state));
    memset(g_ledc_timer_max_duty, 0, sizeof(g_ledc_timer_max_duty));
    memset(g_ledc_ch_gpio, 0, sizeof(g_ledc_ch_gpio));
    memset(g_ledc_ch_timer, 0, sizeof(g_ledc_ch_timer));
    memset(g_ledc_ch_pending_duty, 0, sizeof(g_ledc_ch_pending_duty));
    memset(g_spi_buses, 0, sizeof(g_spi_buses));

    g_sim_ms = 0;
    g_wake_ms = 0;
    g_limit_ms = 999;
    g_stop_requested = false;
    g_worker_exited = false;
    g_worker_paused = false;
    g_boot_state = BOOT_SPI_OK;
    g_fault_msg[0] = '\0';

    /* 1. Cek pin EN (CHIP_PU) - Datasheet Tabel 6: V_IL_nRST <= 0,6 V menahan chip mati/reset */
    int en_ok = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(100) : 1;
    if (en_ok == 0) {
        g_boot_state = BOOT_HELD_IN_RESET;
        snprintf(g_fault_msg, sizeof(g_fault_msg), "EN_LOW_RESET");
        sim_emit_log("WROOM", "CHIP_PU (EN) ditarik LOW (<=0,6 V) - ESP32-WROOM-32 ditahan dalam keadaan RESET");
        return;
    }

    /* 2. Latch 5 Strapping Pins saat lepas reset (Datasheet Bab 2.3 & Tabel 3) */
    int s_mtdi = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(12) : 0; /* default pull-down = 0 */
    int s_g0   = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(0)  : 1; /* default pull-up   = 1 */
    int s_g2   = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(2)  : 0; /* default pull-down = 0 */
    int s_mtdo = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(15) : 1; /* default pull-up   = 1 */
    int s_g5   = (g_cb_bound && g_cb.gpio_read) ? g_cb.gpio_read(5)  : 1; /* default pull-up   = 1 */
    g_strapping_bits = (uint8_t)((s_mtdi << 4) | (s_g0 << 3) | (s_g2 << 2) | (s_mtdo << 1) | s_g5);

    if (s_mtdi == 1) {
        g_boot_state = BOOT_ERR_MTDI_1V8;
        snprintf(g_fault_msg, sizeof(g_fault_msg), "MTDI_1V8_FLASH_ERR");
        sim_emit_log("WROOM", "GAGAL BOOT (Tabel 3): MTDI (GPIO12) = HIGH saat reset -> VDD_SDIO=1,8V! Flash 3,3V gagal dibaca.");
        return;
    }
    if (s_g0 == 0) {
        g_boot_state = BOOT_DOWNLOAD_MODE;
        snprintf(g_fault_msg, sizeof(g_fault_msg), "DOWNLOAD_BOOT");
        sim_emit_log("WROOM", "Mode DOWNLOAD BOOT (GPIO0=LOW, GPIO2=%d) - menunggu flashing UART, app_main() tidak dijalankan.", s_g2);
        return;
    }
    if (s_mtdo == 1) {
        sim_emit_log("ROM", "rst:0x1 (POWERON_RESET), boot:0x13 (SPI_FAST_FLASH_BOOT) | ESP32-WROOM-32 | strapping=0x%02X",
                     g_strapping_bits);
    }

    /* 3. Jalankan app_main() pada worker thread hingga mencapai vTaskDelay() pertama */
    pthread_mutex_lock(&g_mtx);
    g_worker_paused = false;
    g_thread_alive = (pthread_create(&g_thread, NULL, app_main_worker, NULL) == 0);
    while (g_thread_alive && !g_worker_paused && !g_worker_exited) {
        pthread_cond_wait(&g_cv, &g_mtx);
    }
    pthread_mutex_unlock(&g_mtx);
}

void fw_loop_1s(void) {
    /* Cek ulang apakah EN (CHIP_PU) ditarik LOW di tengah jalan */
    if (g_cb_bound && g_cb.gpio_read && g_cb.gpio_read(100) == 0) {
        if (g_boot_state != BOOT_HELD_IN_RESET) {
            stop_worker_if_running();
            g_boot_state = BOOT_HELD_IN_RESET;
            snprintf(g_fault_msg, sizeof(g_fault_msg), "EN_LOW_RESET");
            sim_emit_log("WROOM", "CHIP_PU (EN) ditarik LOW -> chip berhenti/reset");
        }
        return;
    }

    if (!g_thread_alive || g_worker_exited || g_boot_state != BOOT_SPI_OK) {
        g_limit_ms += 1000ULL;
        g_sim_ms += 1000ULL;
        return;
    }

    pthread_mutex_lock(&g_mtx);
    g_limit_ms += 1000ULL;
    if (g_limit_ms >= g_wake_ms) {
        g_worker_paused = false;
        pthread_cond_broadcast(&g_cv);
        while (!g_worker_paused && !g_worker_exited) {
            pthread_cond_wait(&g_cv, &g_mtx);
        }
    }
    pthread_mutex_unlock(&g_mtx);
}

__attribute__((weak))
int fw_get_status_json(char *buf, int buf_len) {
    static const char *BOOT_NAMES[5] = {
        "RUNNING", "RESET_EN_LOW", "ERR_MTDI_1V8", "DOWNLOAD_BOOT", "PANIC_ABORT"
    };
    const char *st_name = (g_boot_state == BOOT_SPI_OK)
        ? (g_gpio_out_state[2] ? "IDF_HIGH" : "IDF_LOW")
        : BOOT_NAMES[g_boot_state];

    return snprintf(
        buf, (size_t)buf_len,
        "{\"mcu\":\"ESP32-WROOM-32\",\"api\":\"ESP-IDF v5.x\",\"state\":\"%s\","
        "\"sub_phase\":0,\"phase_elapsed_s\":%llu,\"cycle_elapsed_s\":%llu,"
        "\"farmer_code\":\"-\",\"sample_id\":\"-\",\"fault_reason\":\"%s\","
        "\"strapping\":\"0x%02X\",\"last_class\":-1,\"last_class_name\":\"-\","
        "\"last_source\":\"ESP-IDF\",\"last_model_ver\":\"-\","
        "\"probs\":[0,0,0],\"purge_dev_pct\":0,"
        "\"sensor\":{\"gas_valid\":false,\"temp_valid\":false,\"rh_valid\":false,\"rtc_valid\":false,"
        "\"lid_safe\":true,\"trip_safe\":true,\"t_milk\":0,\"t_plate\":0,\"t_cell\":0,"
        "\"rh_hs\":0,\"rh_cell\":0,\"rs\":[0,0,0,0]},"
        "\"actuator\":{\"plate\":0,\"cell\":0,\"pump\":0,\"v1\":0,\"v2\":0},"
        "\"ui\":{\"lcd_ok\":false,\"led_g\":%d,\"led_y\":0,\"led_r\":0,\"lcd\":[\"\",\"\",\"\",\"\"]},"
        "\"queue\":{\"pending\":0,\"cap\":0,\"pushed\":0,\"acked\":0,\"crc_err\":0}}",
        st_name,
        (unsigned long long)(g_sim_ms / 1000ULL),
        (unsigned long long)(g_sim_ms / 1000ULL),
        g_fault_msg,
        g_strapping_bits,
        (int)g_gpio_out_state[13]
    );
}
