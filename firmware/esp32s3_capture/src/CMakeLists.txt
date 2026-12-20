idf_build_get_property(wk_tailnet WK_TAILNET)
set(srcs "main.cpp" "video.cpp" "d7_trial.cpp" "netsetup.cpp")
set(requires esp_wifi esp_netif nvs_flash esp_http_server esp_https_server app_update
             esp_driver_uart esp_timer usb json esp_driver_gpio mbedtls)
if(wk_tailnet)
    list(APPEND srcs "tailnet.cpp")
    list(APPEND requires microlink lwip)
endif()
idf_component_register(SRCS ${srcs} INCLUDE_DIRS "." "../../wireless_common"
    REQUIRES ${requires})
if(wk_tailnet)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE WK_TAILNET=1)
    # lwIP includes this header from lwip_default_hooks.h: LWIP_HOOK_IP4_INPUT.
    idf_component_get_property(lwip lwip COMPONENT_LIB)
    target_compile_definitions(${lwip} PRIVATE "ESP_IDF_LWIP_HOOK_FILENAME=\"tailnet_lwip_hooks.h\"")
    target_include_directories(${lwip} PRIVATE "${CMAKE_CURRENT_LIST_DIR}/tailnet_hook")
endif()
