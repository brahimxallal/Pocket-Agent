/**
 * Build-time guard for the two macros that decide what this firmware is.
 *
 * The board manifest defines ARDUINO_USB_MODE=1 and ARDUINO_USB_CDC_ON_BOOT=1, and platformio.ini
 * overrides both to 0 through build_flags. Which definition wins depends on the order of the
 * compiler flags, so the override is verified here instead of being trusted: if either macro is
 * not 0 the build fails, rather than producing a binary that enumerates as the wrong USB device
 * or that has no UART command channel. This file contains no code and adds nothing to the binary.
 */
#include <Arduino.h>

#if !defined(ARDUINO_USB_MODE) || (ARDUINO_USB_MODE != 0)
#error "ARDUINO_USB_MODE must be 0 (native USB in TinyUSB device mode): see platformio.ini"
#endif

#if !defined(ARDUINO_USB_CDC_ON_BOOT) || (ARDUINO_USB_CDC_ON_BOOT != 0)
#error "ARDUINO_USB_CDC_ON_BOOT must be 0 (Serial is UART0, the controller link): see platformio.ini"
#endif
