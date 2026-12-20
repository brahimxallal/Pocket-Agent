"""LocalKVM Agent: serves the viewer UI, the agent console and the agent API, and drives the ESP32
HID link.

A separate copy of LocalKVM made for AI agents (own port, name, browser profile and shortcut), so
it never interferes with the original LocalKVM.

Standard library only (pyserial is optional, for the USB serial transport).
"""

__version__ = "2.0.3"
APP_NAME = "LocalKVM-Agent"
DISPLAY_NAME = "LocalKVM Agent"
DEFAULT_PORT = 8766
