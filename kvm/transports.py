"""Byte transports to the ESP32: Wi-Fi UDP (standard library) and USB serial (pyserial)."""

from __future__ import annotations

import glob
import os
import socket
import time
from typing import Dict, List, Optional, Tuple

from .usb_ids import UART_BRIDGES, classify, only

KNOWN_USB = UART_BRIDGES  # kept for callers of the old name


class TransportError(Exception):
    """The link cannot be used; the message is shown to the user."""


class UdpTransport:
    stream = False

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.sock: Optional[socket.socket] = None
        self.peer: Optional[Tuple[str, int]] = None

    def describe(self) -> str:
        return f"Wi-Fi {self.host}:{self.port}"

    def open(self) -> None:
        if not self.host or not self.port:
            raise TransportError("Enter the ESP32's IP address and UDP port.")
        try:
            infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_DGRAM)
        except socket.gaierror:
            raise TransportError(f"Cannot resolve {self.host}. Use the ESP32's IP address.") from None
        self.peer = infos[0][4][:2]
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 16)
            sock.connect(self.peer)  # only the ESP32's replies are delivered to this socket
        except OSError as exc:
            sock.close()
            raise TransportError(f"Cannot reach {self.host}:{self.port} ({exc.strerror or exc}).") from None
        self.sock = sock

    def send(self, data: bytes) -> None:
        if self.sock is None:
            raise TransportError("Link is closed.")
        try:
            self.sock.send(data)
        except OSError as exc:
            raise TransportError(f"Send failed ({exc.strerror or exc}). Check the PC's Wi-Fi.") from None

    def recv(self, timeout: float) -> Optional[bytes]:
        if self.sock is None:
            raise TransportError("Link is closed.")
        self.sock.settimeout(max(timeout, 0.0005))
        try:
            return self.sock.recv(2048)
        except socket.timeout:
            return None
        except (ConnectionResetError, ConnectionRefusedError):
            # ICMP "port unreachable": something answers at that IP, but nothing on that port.
            raise TransportError(
                f"{self.host} answered, but nothing listens on UDP port {self.port}.") from None
        except OSError as exc:
            raise TransportError(f"Receive failed ({exc.strerror or exc}).") from None

    def poll(self) -> Optional[bytes]:
        """Whatever has already arrived, without waiting."""
        if self.sock is None:
            raise TransportError("Link is closed.")
        self.sock.settimeout(0.0)
        try:
            return self.sock.recv(2048)
        except (BlockingIOError, socket.timeout):
            return None
        except (ConnectionResetError, ConnectionRefusedError):
            raise TransportError(
                f"{self.host} answered, but nothing listens on UDP port {self.port}.") from None
        except OSError as exc:
            raise TransportError(f"Receive failed ({exc.strerror or exc}).") from None

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None


class SerialTransport:
    stream = True

    def __init__(self, port: str, baud: int) -> None:
        self.port = port
        self.baud = baud
        self.ser = None

    def describe(self) -> str:
        return f"USB serial {self.port} @ {self.baud}"

    def open(self) -> None:
        if not self.port:
            raise TransportError("Choose the ESP32's COM port.")
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError:
            raise TransportError("USB serial needs pyserial. Run: py -m pip install pyserial") from None
        ser = serial.Serial()
        ser.port = self.port
        ser.baudrate = self.baud
        ser.timeout = 0.004
        ser.write_timeout = 0.5
        # Keep DTR/RTS released: on ESP32 boards they drive EN and GPIO0, and GPIO0 is the
        # firmware's kill switch. Asserting them on open would reset or stop the board.
        ser.dtr = False
        ser.rts = False
        try:
            ser.open()
        except (serial.SerialException, OSError) as exc:
            raise TransportError(f"Cannot open {self.port} ({exc}). Close other serial monitors.") from None
        self.ser = ser

    def send(self, data: bytes) -> None:
        if self.ser is None:
            raise TransportError("Link is closed.")
        try:
            self.ser.write(data)
        except Exception as exc:  # pyserial raises SerialException / SerialTimeoutException
            raise TransportError(f"Serial write failed ({exc}).") from None

    def recv(self, timeout: float) -> Optional[bytes]:
        if self.ser is None:
            raise TransportError("Link is closed.")
        deadline = time.monotonic() + max(timeout, 0.0)
        try:
            while True:
                waiting = self.ser.in_waiting
                if waiting:
                    return self.ser.read(waiting)
                chunk = self.ser.read(1)
                if chunk:
                    more = self.ser.in_waiting
                    return chunk + (self.ser.read(more) if more else b"")
                if time.monotonic() >= deadline:
                    return None
        except Exception as exc:
            raise TransportError(f"Serial port lost ({exc}). Reconnect the cable.") from None

    def poll(self) -> Optional[bytes]:
        """Whatever has already arrived, without waiting."""
        if self.ser is None:
            raise TransportError("Link is closed.")
        try:
            waiting = self.ser.in_waiting
            return self.ser.read(waiting) if waiting else None
        except Exception as exc:
            raise TransportError(f"Serial port lost ({exc}). Reconnect the cable.") from None

    def close(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            finally:
                self.ser = None


def describe_port(device: str, description: Optional[str] = None, vid: Optional[int] = None,
                  pid: Optional[int] = None) -> Dict[str, object]:
    """One port for the UI. esp32_like marks a possible link to the ESP32 (a UART bridge or
    Espressif USB); a Pro Micro or Leonardo is the target's keyboard, never this PC's link."""
    kind = classify(vid, pid)
    return {"device": device, "description": description or device, "hint": kind["label"],
            "esp32_like": kind["kind"] == "uart", "kind": kind["kind"],
            "vid": vid, "pid": pid}


def pick_link_port(ports: List[Dict[str, object]]) -> str:
    """The ESP32 link port when exactly one port looks like one, else "" (never a guess)."""
    found = only(p for p in ports if p.get("esp32_like"))
    return str(found["device"]) if found else ""


def list_serial_ports() -> Tuple[List[Dict[str, object]], bool]:
    """Serial ports on this PC and whether pyserial is installed."""
    ports: List[Dict[str, object]] = []
    try:
        from serial.tools import list_ports  # type: ignore[import-not-found]

        for item in sorted(list_ports.comports(), key=lambda p: p.device):
            ports.append(describe_port(item.device, item.description, item.vid, item.pid))
        return ports, True
    except ImportError:
        pass
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                index = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    ports.append(describe_port(str(value), name.rsplit("\\", 1)[-1]))
                    index += 1
        except OSError:
            pass
    else:
        for path in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")):
            ports.append(describe_port(path, path))
    ports.sort(key=lambda p: str(p["device"]))
    return ports, False
