cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# Optional Tailscale endpoint (envs esp32s3_capture_tailnet*, specs/pocket-tailnet).
# Only -DWK_TAILNET=1 adds the GPL-3.0-only MicroLink components and their
# SDK defaults; every other image is configured exactly as before.
if(WK_TAILNET)
    # No LCD is used. Avoid the Windows GCC ICE in esp_lcd_panel_rgb.c
    # (espressif/esp-idf#12180) without modifying the pinned SDK/toolchain.
    list(APPEND EXCLUDE_COMPONENTS esp_lcd)
    list(APPEND EXTRA_COMPONENT_DIRS
        "${CMAKE_CURRENT_LIST_DIR}/tailnet/microlink/components/microlink"
        "${CMAKE_CURRENT_LIST_DIR}/tailnet/microlink/components/microlink/components/wireguard_lwip")
    set(SDKCONFIG_DEFAULTS "${CMAKE_CURRENT_LIST_DIR}/sdkconfig.defaults;${CMAKE_CURRENT_LIST_DIR}/sdkconfig.tailnet.defaults")
    idf_build_set_property(WK_TAILNET 1) # visible to src/CMakeLists.txt in early expansion
endif()
project(wireless_kvm)
