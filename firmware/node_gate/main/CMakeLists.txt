idf_component_register(
    SRCS "main.c" "gate_settings.c" "sh1106.c" "gfx.c" "font5x7.c" "gate_button.c" "gate_mac.c"
         "gate_proto.c" "gate_net.c" "gate_ui.c"
    INCLUDE_DIRS "."
    REQUIRES esp_wifi esp_netif esp_event nvs_flash esp_driver_i2c esp_driver_gpio esp_timer json mbedtls
             esp_websocket_client)
