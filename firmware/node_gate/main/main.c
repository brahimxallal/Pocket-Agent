// Pocket V3 gate node: shows what the agent is doing and is the only thing that can approve a
// risky action, by a physical press. ESP32-C3 SuperMini, SH1106 128x64 OLED, one button.
#include "esp_log.h"
#include "nvs_flash.h"
#include "gate_mac.h"
#include "gate_net.h"
#include "gate_settings.h"
#include "gate_ui.h"

static const char *TAG = "gate";
static gate_settings_t s_settings;

void app_main(void) {
    esp_err_t e = nvs_flash_init();
    if (e != ESP_OK) ESP_LOGE(TAG, "settings partition unreadable (%s); reflash nvs.bin", esp_err_to_name(e));
    gate_settings_load(&s_settings);

    bool mac_ok = gate_mac_selftest();
    bool can_approve = s_settings.key_ok && mac_ok;
    if (!s_settings.key_ok) ESP_LOGW(TAG, "no approval key in flash: asks are shown but nothing can be approved");
    bool net_ready = gate_settings_net_ok(&s_settings);

    gate_ui_start(&s_settings, can_approve, net_ready);
    if (net_ready) gate_net_start(&s_settings, gate_ui_post);
    else ESP_LOGW(TAG, "staying offline: %s", gate_settings_net_problem(&s_settings));
}
