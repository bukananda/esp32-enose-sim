/*
 * HTTPClient.h - Wrapper HTTP Client Resmi Arduino-ESP32 di atas esp_http_client.h
 */
#ifndef ESP_IDF_SIM_HTTPCLIENT_H
#define ESP_IDF_SIM_HTTPCLIENT_H

#include "Arduino.h"
#include "esp_http_client.h"
#include <string>

#ifdef __cplusplus
class HTTPClient {
public:
    bool begin(const String &url) {
        url_ = url.c_str();
        resp_.clear();
        return !url_.empty();
    }
    bool begin(const char *url) {
        url_ = url ? url : "";
        resp_.clear();
        return !url_.empty();
    }
    void setTimeout(uint16_t timeout_ms) { timeout_ms_ = timeout_ms; }
    void addHeader(const char *name, const char *value) { (void)name; (void)value; }

    int POST(const char *payload) {
        if (url_.empty()) return -1;
        resp_.clear();
        esp_http_client_config_t cfg = {};
        cfg.url = url_.c_str();
        cfg.method = HTTP_METHOD_POST;
        cfg.timeout_ms = timeout_ms_;
        cfg.event_handler = evt_cb_;
        cfg.user_data = &resp_;

        esp_http_client_handle_t cli = esp_http_client_init(&cfg);
        if (!cli) return -1;
        const char *body = payload ? payload : "";
        esp_http_client_set_method(cli, HTTP_METHOD_POST);
        esp_http_client_set_header(cli, "Content-Type", "application/json");
        esp_http_client_set_post_field(cli, body, (int)strlen(body));

        esp_err_t rc = esp_http_client_perform(cli);
        int code = (rc == ESP_OK) ? esp_http_client_get_status_code(cli) : -1;
        esp_http_client_cleanup(cli);
        return code;
    }

    int POST(const String &payload) { return POST(payload.c_str()); }

    String getString(void) const { return String(resp_); }

    void end(void) { url_.clear(); }

private:
    std::string url_;
    std::string resp_;
    int timeout_ms_ = 3000;

    static esp_err_t evt_cb_(esp_http_client_event_t *evt) {
        if (evt && evt->event_id == HTTP_EVENT_ON_DATA && evt->user_data && evt->data && evt->data_len > 0) {
            std::string *out = static_cast<std::string *>(evt->user_data);
            out->append(static_cast<const char *>(evt->data), (size_t)evt->data_len);
        }
        return ESP_OK;
    }
};
#endif /* __cplusplus */

#endif /* ESP_IDF_SIM_HTTPCLIENT_H */
