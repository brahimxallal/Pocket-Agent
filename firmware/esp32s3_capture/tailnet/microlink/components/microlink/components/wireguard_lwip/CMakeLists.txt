# Pocket endpoint: profiling is excluded, independent of the ambient environment.
# ESP32-S3 Poly1305 and ChaCha20 block functions in assembly (each checked
# against the C code before first use; see poly1305-donna-32.h, chacha20.c).
set(WG_ASM_SRCS)
if(IDF_TARGET STREQUAL "esp32s3")
    set(WG_ASM_SRCS "src/crypto/refc/poly1305_xtensa.S" "src/crypto/refc/chacha20_xtensa.S" "src/crypto/refc/x25519_mul_xtensa.S"
        "src/crypto/refc/x25519_mul_pie.S")
endif()

idf_component_register(
    SRCS
        "src/wireguard.c"
        "src/wireguardif.c"
        "src/crypto.c"
        "src/wireguard-platform-esp32.c"
        "src/crypto/refc/blake2s.c"
        "src/crypto/refc/chacha20.c"
        "src/crypto/refc/chacha20poly1305.c"
        "src/crypto/refc/poly1305-donna.c"
        ${WG_ASM_SRCS}
        "src/crypto/refc/x25519.c"
    INCLUDE_DIRS
        "src"
        "src/crypto/refc"
    REQUIRES
        lwip
        esp_timer
)

target_compile_definitions(${COMPONENT_LIB} PRIVATE
    WIREGUARD_CRYPTO_REFC=1
    LOG_LOCAL_LEVEL=0
    TSR_PERF_PROFILE=0
)

# Disable stringop-overread warning for x25519.c (false positive in GCC array bounds check)
set_source_files_properties(
    src/crypto/refc/x25519.c
    PROPERTIES COMPILE_FLAGS "-Wno-stringop-overread"
)
