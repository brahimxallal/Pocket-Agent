// Pocket V2 capture board (ESP32-S3): HDMI dongle in, pushed JPEG stream and
// HID relay out. Settings come from flash; nothing setup-specific is compiled in.
#include "esp_log.h"
#include "nvs_flash.h"
#include "pv2_capture.h"
#include "pv2_frames.h"
#include "pv2_http.h"
#include "pv2_net.h"
#include "pv2_promicro.h"
#include "pv2_settings.h"
#include "sdkconfig.h"

static pv2_settings_t settings;

void app_main(void) {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    pv2_settings_load(&settings);
    pv2_frames_init(CONFIG_PV2_FRAME_MAX_KB * 1024, CONFIG_PV2_STREAM_CLIENTS + 1);   // + /v2/frame
    pv2_capture_start(&settings);
    pv2_promicro_start(&settings);
    if (!pv2_settings_provisioned(&settings)) {
        ESP_LOGE("pv2", "not provisioned: flash the settings partition (tools/make_settings.py); network stays off");
        return;
    }
    pv2_net_start(&settings);
    pv2_http_start(&settings);
}
