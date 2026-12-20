"""Structural invariants of the optional tailnet firmware profile (no build, no network)."""
from configparser import ConfigParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware/esp32s3_capture"


def _environments() -> dict[str, dict[str, str]]:
    parser = ConfigParser(interpolation=None)
    parser.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    raw = {name[4:]: dict(parser[name]) for name in parser.sections() if name.startswith("env:")}

    def resolve(name: str) -> dict[str, str]:
        options = dict(raw[name])
        parent = options.pop("extends", None)
        merged = resolve(parent[4:]) if parent else {}
        for key, value in options.items():
            merged[key] = re.sub(
                r"\$\{env:([^.}]+)\.([^}]+)\}", lambda m: resolve(m.group(1)).get(m.group(2), ""), value)
        return merged

    return {name: resolve(name) for name in raw}


def test_only_tailnet_environments_link_microlink() -> None:
    environments = _environments()
    assert {"esp32s3_capture", "esp32s3_capture_check"} <= environments.keys()
    for name, options in environments.items():
        enabled = "-DWK_TAILNET=1" in options.get("board_build.cmake_extra_args", "")
        wraps = "--wrap=ml_policy" in options.get("build_flags", "")
        assert enabled == name.startswith("esp32s3_capture_tailnet"), name
        assert wraps == enabled, name  # policy wrappers exist only beside MicroLink
    assert "-DWK_BUILD_CHECK" in environments["esp32s3_capture_tailnet_check"]["build_flags"]
    assert "-DWK_BUILD_CHECK" not in environments["esp32s3_capture_tailnet"]["build_flags"]
    d7_flags = set(environments["esp32s3_capture_d7_fast"]["build_flags"].split())
    for name in ("esp32s3_capture_tailnet_hd", "esp32s3_capture_tailnet_hd_check"):
        flags = set(environments[name]["build_flags"].split())
        assert d7_flags | {"-DWK_D7_PACKET_TRACE=0"} <= flags
        assert ("-DWK_BUILD_CHECK" in flags) == name.endswith("_check")


def test_microlink_components_join_only_under_the_tailnet_switch() -> None:
    text = (FIRMWARE / "CMakeLists.txt").read_text(encoding="utf-8")
    block = re.search(r"if\(WK_TAILNET\)(.*?)endif\(\)", text, re.S)
    assert block is not None
    outside = text.replace(block.group(0), "")
    assert "tailnet/microlink" in block.group(1) and "tailnet/microlink" not in outside
    assert "sdkconfig.tailnet.defaults" not in outside


def _handler_bodies(source: str) -> dict[str, str]:
    bodies = {}
    for match in re.finditer(r"static esp_err_t (\w+)\(httpd_req_t \*req\) \{", source):
        depth, index = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(source[index], 0)
            index += 1
        bodies[match.group(1)] = source[match.end():index]
    return bodies


def test_every_https_route_passes_tailnet_admission() -> None:
    source = (FIRMWARE / "src/main.cpp").read_text(encoding="utf-8")
    routes = re.findall(r'\{"(/[\w-]+)",HTTP_(?:GET|POST),(\w+)\}', source)
    bodies = _handler_bodies(source)
    assert len(routes) >= 9
    for path, handler in routes:
        first = re.search(r"\b(authenticate|tailnet_maintenance_allowed)\(", bodies[handler])
        assert first is not None, path
        if path in ("/ota", "/d7-mode", "/d7-trace"):
            assert first.group(1) == "tailnet_maintenance_allowed", path  # local-only before bearer
        else:
            assert first.group(1) == "authenticate", path
    # authenticate() itself performs the tailnet admission before any bearer comparison.
    auth = re.search(r"static bool authenticate\(.*?\n\}", source, re.S).group(0)
    assert auth.index("tailnet_admit(") < auth.index("Authorization")
