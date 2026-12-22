# The capture path stays C: Espressif's usb_host_uvc driver (C only), the D7 RAM hook and the
# zero-copy frame slots. The Rust application calls it through pocket_capture.h.
idf_component_register(
    SRCS "pv2_capture.c" "pv3_d7.c" "pv2_frames.c" "pv2_profile.c"
    INCLUDE_DIRS "."
    REQUIRES usb usb_host_uvc esp_timer mbedtls heap)

# The 720p/1080p profiles raise the UVC driver's endpoint cap from its hard-coded 596 bytes to
# 700 (pv2_capture.c, __wrap_uvc_desc_get_streaming_intf_and_ep). A linker wrap keeps ESP-IDF and
# usb_host_uvc untouched. esp-idf-sys hands this flag on to the final link done by cargo.
target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=uvc_desc_get_streaming_intf_and_ep")
