idf_component_register(
    SRCS "main.c" "pv2_wire.c" "pv2_settings.c" "pv2_frames.c" "pv2_capture.c" "pv3_d7.c" "pv2_promicro.c"
         "pv2_http.c" "pv2_net.c"
    INCLUDE_DIRS "."
    REQUIRES esp_wifi esp_netif esp_event nvs_flash esp_http_server esp_https_server esp_driver_uart esp_timer usb json
             lwip mbedtls)

# The 720p/1080p profiles raise the UVC driver's endpoint cap from its hard-coded 596 bytes to
# 700 (pv2_capture.c, __wrap_uvc_desc_get_streaming_intf_and_ep). A linker wrap keeps ESP-IDF and
# the usb_host_uvc component untouched; the call comes from uvc_host.c into another object file,
# so --wrap catches it. This is the same wrap V1 ran on the board.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=uvc_desc_get_streaming_intf_and_ep")
