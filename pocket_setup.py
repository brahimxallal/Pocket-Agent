"""One-command setup for the Pocket Agent controller (Windows, Linux, macOS).

Run it through setup.ps1 / setup.bat on Windows or setup.sh on Linux and macOS.
It finds 64-bit Python 3.14, creates or reuses .venv-agentic, installs the pinned
packages, checks the machine and runs the synthetic demo. It never flashes a
board, captures a screen, sends input or downloads a model.

"setup firmware" finds the attached boards by their USB IDs, picks the PlatformIO
environment and upload port, and prints the exact commands. It builds only with
--build and uploads only with --flash (after a question, or --yes), never a -Check
environment and never the capture firmware, whose first upload has recovery steps.

Standard library only, and kept to Python 3.8 syntax so that an older system
Python can start it and explain what is missing.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
VENV_NAME = ".venv-agentic"
REQUIRED = (3, 14)
DEV_REQUIREMENTS = "requirements-dev.txt"
PERCEPTION_REQUIREMENTS = "requirements-agentic.txt"
LOCK = "requirements-agentic-lock.txt"
# Other ONNX Runtime builds install into the same "onnxruntime" folder and break
# the pinned CPU build. OpenCV's GUI build clashes with the headless one.
CONFLICTING = ("onnxruntime-gpu", "onnxruntime-directml", "onnxruntime-openvino",
               "onnxruntime-qnn", "opencv-python", "opencv-contrib-python")
# Below this much video memory the tested Holo2-4B settings did not fit.
HOLO_MIN_VRAM_MB = 3800
DEMO_EXPECTED = {"synthetic_only": True, "clicks": 1, "image_changed": True,
                 "input_acknowledged": True, "paused_at_end": True}
FIRMWARE_BUILDS = (
    "pio run -d firmware/esp32s3_hid",
    # The documented board is the 5 V / 16 MHz Pro Micro (docs/wireless-kvm.md).
    "pio run -d firmware/promicro_hid -e promicro16   (promicro8 for a 3.3 V / 8 MHz board)",
    "pio run -d firmware/esp32s3_capture -e esp32s3_capture",
)
PROBE = ("import struct, sys, sysconfig; "
         "print(sys.version_info[0], sys.version_info[1], struct.calcsize('P') * 8, "
         "int(bool(sysconfig.get_config_var('Py_GIL_DISABLED'))), sys.executable, sep='|')")


class SetupError(Exception):
    """A step failed. The message is one plain sentence for the user."""


class Result:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class PythonInfo:
    def __init__(self, command, major, minor, bits, free_threaded, executable):
        self.command, self.major, self.minor = list(command), major, minor
        self.bits, self.free_threaded, self.executable = bits, free_threaded, executable

    @property
    def version(self):
        return "%d.%d" % (self.major, self.minor)

    def problem(self):
        """Why this interpreter can't run the project, or None if it can."""
        if (self.major, self.minor) != REQUIRED:
            return "is Python %s, not %d.%d" % ((self.version,) + REQUIRED)
        if self.bits != 64:
            return "is a %d-bit build; ONNX Runtime needs 64-bit" % self.bits
        if self.free_threaded:
            return "is the free-threaded build (3.14t); the pinned packages need the standard build"
        return None


class GpuInfo:
    def __init__(self, vendor, name="", vram_mb=None, driver=""):
        self.vendor, self.name, self.vram_mb, self.driver = vendor, name, vram_mb, driver


def run(command, capture=True, timeout=None, env=None, cwd=None):
    """subprocess.run that never raises for a missing program or a timeout."""
    try:
        done = subprocess.run(command, capture_output=capture, text=True, timeout=timeout,
                              env=env, cwd=cwd, encoding="utf-8" if capture else None,
                              errors="replace" if capture else None)
        return Result(done.returncode, done.stdout or "", done.stderr or "")
    except FileNotFoundError:
        return Result(127, "", "not found")
    except subprocess.TimeoutExpired:
        return Result(124, "", "timed out")
    except OSError as error:
        return Result(126, "", str(error))


def detect_system(environ=None, sys_platform=None):
    environ = os.environ if environ is None else environ
    sys_platform = sys.platform if sys_platform is None else sys_platform
    if "com.termux" in Path(environ.get("PREFIX", "")).parts:  # as wireless_kvm/preflight.py
        return "termux"
    if sys_platform.startswith("win"):
        return "windows"
    if sys_platform == "darwin":
        return "macos"
    return "linux"


def python_candidates(system, which=shutil.which, run_command=run):
    """Commands that may start Python 3.14, best first."""
    if system == "windows":
        candidates = [["py", "-3.14"], ["python3.14"], ["python"], ["python3"]]
    else:
        candidates = [["python3.14"], ["python3"], ["python"]]
        if which("uv"):
            found = run_command(["uv", "python", "find", "3.14"], timeout=30)
            path = found.stdout.strip().splitlines()[-1] if found.stdout.strip() else ""
            if found.returncode == 0 and path:
                candidates.insert(1, [path])
    if system == "windows":
        candidates += [c for c in installed_python_paths(system) if Path(c[0]).exists()]
    if sys.executable:
        candidates.append([sys.executable])  # the Python running setup may be 3.14 itself
    return candidates


def probe_python(command, run_command=run):
    result = run_command(list(command) + ["-c", PROBE], timeout=30)
    if result.returncode != 0:
        return None
    try:
        major, minor, bits, free, executable = result.stdout.strip().splitlines()[-1].split("|", 4)
        return PythonInfo(command, int(major), int(minor), int(bits), free == "1", executable)
    except (IndexError, ValueError):
        return None


def python_install_hint(system):
    if system == "windows":
        return ("Install it with 'winget install -e --id Python.Python.3.14' "
                "(or from python.org, 64-bit), then run setup again.")
    if system == "macos":
        return ("Install it with 'brew install python@3.14' or 'uv python install 3.14' "
                "(or from python.org), then run setup again.")
    return ("Install it with 'uv python install 3.14' (see docs.astral.sh/uv) "
            "or your distribution's python3.14 package, then run setup again.")


def python_install_command(system, which=shutil.which):
    """The command that installs Python 3.14 on this machine, or None to leave it to the user."""
    if system == "windows" and which("winget"):
        return ["winget", "install", "-e", "--id", "Python.Python.3.14"]
    if system == "macos" and which("brew"):
        return ["brew", "install", "python@3.14"]
    if system in ("macos", "linux") and which("uv"):
        return ["uv", "python", "install", "3.14"]
    return None


def installed_python_paths(system, environ=None):
    """Where a fresh per-user install lands before a new terminal puts it on PATH."""
    environ = os.environ if environ is None else environ
    if system != "windows" or not environ.get("LOCALAPPDATA"):
        return []
    base = Path(environ["LOCALAPPDATA"]) / "Programs" / "Python"
    return [[str(base / "Python314" / "python.exe")], [str(base / "Launcher" / "py.exe"), "-3.14"]]


def find_python(system, explicit=None, which=shutil.which, run_command=run):
    if explicit:
        info = probe_python([explicit], run_command)
        if info is None:
            raise SetupError("The Python you passed with --python (%s) did not start." % explicit)
        problem = info.problem()
        if problem:
            raise SetupError("The Python you passed with --python %s. %s"
                             % (problem, python_install_hint(system)))
        return info
    rejected = []
    for command in python_candidates(system, which, run_command):
        info = probe_python(command, run_command)
        if info is None:
            continue
        problem = info.problem()
        if problem is None:
            return info
        rejected.append("%s %s" % (" ".join(command), problem))
    found = (" Found: " + "; ".join(rejected) + ".") if rejected else ""
    raise SetupError("64-bit Python 3.14 was not found." + found + " " + python_install_hint(system))


def venv_python(root, system):
    venv = Path(root) / VENV_NAME
    if system == "windows":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def venv_state(root, system, run_command=run):
    """'create' when there is no venv, 'reuse' when it is usable. Raises otherwise."""
    venv = Path(root) / VENV_NAME
    if not venv.exists():
        return "create"
    python = venv_python(root, system)
    info = probe_python([str(python)], run_command) if python.exists() else None
    if info is None:
        raise SetupError("%s exists but its Python doesn't start. Delete the %s folder and run "
                         "setup again." % (VENV_NAME, VENV_NAME))
    problem = info.problem()
    if problem:
        raise SetupError("%s %s. Delete the %s folder and run setup again."
                         % (VENV_NAME, problem, VENV_NAME))
    return "reuse"


def install_command(python, perception=True, serial=False):
    command = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
               "-r", DEV_REQUIREMENTS]
    if perception:
        command += ["-r", PERCEPTION_REQUIREMENTS]
    command += ["-c", LOCK]
    if serial:
        command.append("pyserial")
    return command


def conflicting_packages(python, run_command=run):
    code = ("import importlib.metadata as m, json\n"
            "found = []\n"
            "for name in %r:\n"
            "    try:\n"
            "        m.version(name)\n"
            "        found.append(name)\n"
            "    except m.PackageNotFoundError:\n"
            "        pass\n"
            "print(json.dumps(found))" % (CONFLICTING,))
    result = run_command([str(python), "-c", code], timeout=60)
    if result.returncode != 0:
        return []
    try:
        return list(json.loads(result.stdout.strip().splitlines()[-1]))
    except (IndexError, ValueError):
        return []


def detect_gpu(system, machine=None, which=shutil.which, run_command=run):
    machine = (machine or platform.machine()).lower()
    smi = which("nvidia-smi")
    if smi is None and system == "windows":
        default = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        candidate = default / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
        smi = str(candidate) if candidate.exists() else None
    if smi:
        result = run_command([smi, "--query-gpu=name,memory.total,driver_version",
                              "--format=csv,noheader,nounits"], timeout=20)
        line = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
        parts = [part.strip() for part in line.split(",")]
        if result.returncode == 0 and len(parts) >= 3:
            try:
                vram = int(float(parts[1]))
            except ValueError:
                vram = None
            return GpuInfo("nvidia", parts[0], vram, parts[2])
    if system == "macos" and machine in ("arm64", "aarch64"):
        return GpuInfo("apple", "Apple Silicon")
    return GpuInfo("none")


def gpu_report(gpu):
    """What the GPU means for this project. OCR is CPU-only by design."""
    lines = []
    if gpu.vendor == "nvidia":
        size = " (%d MB)" % gpu.vram_mb if gpu.vram_mb else ""
        lines.append("GPU: %s%s, driver %s." % (gpu.name, size, gpu.driver))
    elif gpu.vendor == "apple":
        lines.append("GPU: Apple Silicon.")
    else:
        lines.append("GPU: no NVIDIA GPU found.")
    lines.append("OCR runs on the CPU on every machine: agent_kit/perception.py turns ONNX "
                 "Runtime's GPU providers off, so setup installs the pinned CPU build only.")
    if gpu.vendor == "nvidia" and gpu.vram_mb and gpu.vram_mb >= HOLO_MIN_VRAM_MB:
        lines.append("Your GPU can run the optional local grounding model: Holo2-4B in a llama.cpp "
                     "CUDA build, with the tested settings in docs/agentic-mcp.md.")
    elif gpu.vendor == "nvidia":
        lines.append("For optional grounding on this GPU, use the smaller Qwen3-VL-2B "
                     "(docs/agentic-mcp.md); Holo2-4B needs about 4 GB.")
    elif gpu.vendor == "apple":
        lines.append("Optional grounding through a llama.cpp Metal build is possible but "
                     "untested in this repo.")
    else:
        lines.append("Leave the optional grounding model off; on a CPU it is likely to "
                     "run past the 20-second grounding limit. OCR works without it.")
    lines.append("Setup never downloads models; starting a model server stays your choice.")
    return lines


def ocr_threads_status(environ=None):
    """Mirror agent_kit/textreader.py: unset, or one digit 1..8."""
    environ = os.environ if environ is None else environ
    value = environ.get("POCKET_OCR_THREADS")
    if value is None:
        return "OCR threads: ONNX Runtime default (POCKET_OCR_THREADS unset), the fastest measured."
    if value not in tuple(str(n) for n in range(1, 9)):
        raise SetupError("POCKET_OCR_THREADS is set to %r; OCR will refuse to start. Unset it "
                         "(fastest in the measurements) or set a digit 1 to 8." % value)
    return ("OCR threads: POCKET_OCR_THREADS=%s. The measured default was faster; unset it "
            "unless you measured otherwise." % value)


def check_demo(stdout):
    try:
        report = json.loads(stdout)
    except ValueError:
        raise SetupError("The demo did not print its report; run it by hand to see the error: "
                         "python -B examples/fake_agent_demo.py") from None
    wrong = sorted(key for key, value in DEMO_EXPECTED.items() if report.get(key) != value)
    if wrong:
        raise SetupError("The demo ran but did not end as expected (%s)." % ", ".join(wrong))
    return report


def check_preflight(stdout):
    try:
        report = json.loads(stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise SetupError("The OCR check did not print its report; run "
                         "'python -B -m wireless_kvm.preflight --ocr' to see why.") from None
    missing = sorted(name for name, item in report.get("imports", {}).items() if not item.get("ok"))
    if missing:
        raise SetupError("These perception imports failed: %s. Run setup again; if it repeats, "
                         "delete %s and retry." % (", ".join(missing), VENV_NAME))
    ocr = report.get("ocr", {})
    if not ocr.get("lines"):
        raise SetupError("OCR loaded but read no text from the test image (%s)."
                         % ocr.get("error", "no lines"))
    return report


def find_platformio(system, which=shutil.which, home=None):
    for name in ("pio", "platformio"):
        found = which(name)
        if found:
            return found
    home = Path.home() if home is None else Path(home)
    folder = "Scripts" if system == "windows" else "bin"
    candidate = home / ".platformio" / "penv" / folder / ("pio.exe" if system == "windows" else "pio")
    return str(candidate) if candidate.exists() else None


# Firmware boards: folder, default environment, and whether this helper may upload it.
BOARDS = {
    "esp32s3_hid": ("firmware/esp32s3_hid", "esp32-s3-devkitc-1-n16r8", True,
                    "ESP32-S3 USB keyboard and mouse (wired build)"),
    "promicro": ("firmware/promicro_hid", None, True,
                 "Pro Micro USB keyboard and mouse (wireless build)"),
    "esp32s3_capture": ("firmware/esp32s3_capture", "esp32s3_capture", False,
                        "ESP32-S3 HDMI capture bridge (wireless build)"),
}
CAPTURE_FLASH_NOTE = ("The capture bridge's first upload needs provisioning and the recovery "
                      "steps in docs/wireless-kvm.md (identify the board, keep a known-good "
                      "image); this helper builds it but never uploads it.")


def firmware_envs(root, board):
    """The [env:...] names in a board's platformio.ini, in file order."""
    ini = Path(root) / BOARDS[board][0] / "platformio.ini"
    try:
        text = ini.read_text(encoding="utf-8")
    except OSError:
        return []
    names = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[env:") and line.endswith("]"):
            names.append(line[5:-1].strip())
    return names


def is_check_env(env):
    return "check" in env.lower()


def list_ports(pio, run_command=run):
    """Serial ports as PlatformIO reports them: [{"port", "description", "vid", "pid", "kind", "label"}].

    'pio device list' only reads the operating system's port list; it opens no port."""
    from kvm import usb_ids  # standard library only; imported here so setup starts on old Pythons

    result = run_command([pio, "device", "list", "--serial", "--json-output"], timeout=60)
    if result.returncode != 0:
        raise SetupError("PlatformIO could not list the serial ports: %s." % _last_line(result.stderr))
    try:
        raw = json.loads(result.stdout or "[]")
    except ValueError:
        raise SetupError("PlatformIO's port list was not JSON; run 'pio device list' to see it.") from None
    ports = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not item.get("port"):
            continue
        vid, pid = usb_ids.parse_hwid(str(item.get("hwid", "")))
        kind = usb_ids.classify(vid, pid)
        ports.append({"port": str(item["port"]), "description": str(item.get("description") or ""),
                      "vid": vid, "pid": pid, "kind": kind["kind"], "label": kind["label"]})
    return ports


def plan_board(board, ports, envs, env=None, port=None):
    """Pick the environment and upload port for one board. Returns a dict; "problem" says what
    is still needed, and the board is never flashed while there is one."""
    from kvm import usb_ids

    folder, default_env, can_flash, title = BOARDS[board]
    plan = {"board": board, "title": title, "folder": folder, "env": None, "port": port,
            "problem": "", "found": [], "can_flash": can_flash}
    if board == "promicro":
        found = [p for p in ports if p["kind"] in usb_ids.PRO_MICRO_KINDS]
    else:
        found = [p for p in ports if p["kind"] == "uart"]
    plan["found"] = found
    if port is None:
        single = usb_ids.only(found)
        plan["port"] = single["port"] if single else None
    chosen = next((p for p in found if p["port"] == plan["port"]), None)

    if env is not None:
        if env not in envs:
            plan["problem"] = "%s has no environment %r (it has: %s)." % (folder, env, ", ".join(envs))
            return plan
        plan["env"] = env
    elif board == "promicro":
        kind = chosen["kind"] if chosen else None
        plan["env"] = usb_ids.PRO_MICRO_ENVS.get(kind)
    else:
        plan["env"] = default_env

    if board == "promicro" and chosen and plan["env"]:
        detected = usb_ids.PRO_MICRO_ENVS.get(chosen["kind"])
        wanted = "promicro16" if plan["env"].startswith("promicro16") else "promicro8"
        if detected and detected != wanted:
            plan["problem"] = ("%s reports itself as a %s, but %s is for the other clock; flashing it "
                               "would stop the board's USB." % (chosen["port"], chosen["label"], plan["env"]))
            return plan
    if plan["env"] is None:
        if chosen:
            plan["problem"] = ("%s (%s) doesn't say whether it runs at 8 or 16 MHz. Check the board "
                               "(5 V boards are 16 MHz) and pass --env promicro16 or --env promicro8."
                               % (chosen["port"], chosen["label"]))
        else:
            plan["problem"] = "Connect the Pro Micro to this PC, or pass --env promicro16 or --env promicro8."
    if plan["port"] is None and not plan["problem"]:
        if found:
            plan["problem"] = ("Several ports fit: %s. Pass --port with the right one."
                               % ", ".join(p["port"] for p in found))
        else:
            plan["problem"] = "No board found; plug it into this PC (or pass --port)."
    return plan


def board_commands(plan, pio="pio"):
    """(build command, upload command or None) for a plan, as argument lists."""
    if not plan["env"]:
        return None, None
    build = [pio, "run", "-d", plan["folder"], "-e", plan["env"]]
    if not plan["can_flash"] or is_check_env(plan["env"]) or not plan["port"]:
        return build, None
    return build, build + ["-t", "upload", "--upload-port", plan["port"]]


def parse_firmware_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="setup firmware",
        description="Find the attached boards, pick the PlatformIO environment and port, and show "
                    "the commands. Builds only with --build; uploads only with --flash.")
    parser.add_argument("--board", choices=sorted(BOARDS),
                        help="The board to build or flash. Without it, every board is planned.")
    parser.add_argument("--env", help="PlatformIO environment, for example promicro16.")
    parser.add_argument("--port", help="Upload port, when more than one board fits.")
    parser.add_argument("--build", action="store_true", help="Build the firmware (no upload).")
    parser.add_argument("--flash", action="store_true",
                        help="Build and upload to the board. Asks first unless --yes.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Only show the plan and commands (the default).")
    parser.add_argument("--yes", "-y", action="store_true", help="Upload without asking.")
    return parser.parse_args(argv)


def firmware_main(argv=None, root=ROOT, system=None, run_command=run, which=shutil.which,
                  out=print, ask=input, interactive=None, environ=None, machine=None):
    args = parse_firmware_args(argv)
    environ = dict(os.environ if environ is None else environ)
    system = system or detect_system(environ)
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if args.dry_run and (args.build or args.flash):
        raise SetupError("--dry-run only shows the plan; leave it out to --build or --flash.")
    if (args.build or args.flash or args.env or args.port) and not args.board:
        raise SetupError("Name the board with --board (%s)." % ", ".join(sorted(BOARDS)))
    pio = find_platformio(system, which)
    if pio is None:
        raise SetupError("PlatformIO was not found. Install the PlatformIO IDE extension for VS "
                         "Code or PlatformIO Core (docs.platformio.org), then run this again.")
    ports = list_ports(pio, run_command)
    out("== Serial ports")
    if not ports:
        out("   none")
    for item in ports:
        ids = ("%04X:%04X" % (item["vid"], item["pid"])) if item["vid"] is not None else "no USB IDs"
        out("   %s  %s  [%s]%s" % (item["port"], item["description"], ids,
                                   ("  " + item["label"]) if item["label"] else ""))

    boards = [args.board] if args.board else ["esp32s3_hid", "promicro", "esp32s3_capture"]
    plans = []
    for board in boards:
        plan = plan_board(board, ports, firmware_envs(root, board), args.env, args.port)
        plans.append(plan)
        build, upload = board_commands(plan, pio)
        out("== %s (%s)" % (plan["title"], plan["folder"]))
        out("   environment: %s" % (plan["env"] or "not chosen"))
        if plan["can_flash"]:
            out("   upload port: %s" % (plan["port"] or "not chosen"))
        if plan["problem"]:
            out("   needs: " + plan["problem"])
        if build:
            out("   build:  " + " ".join(build))
        if upload and not plan["problem"]:
            out("   upload: " + " ".join(upload))
        if not plan["can_flash"]:
            out("   " + CAPTURE_FLASH_NOTE)
    if " " in str(root) and any(p["board"] == "esp32s3_capture" for p in plans):
        out("   Note: this folder's path has a space; the ESP-IDF build needs a path without one.")

    if not (args.build or args.flash):
        out("")
        out("Nothing was built or uploaded. Add --board NAME --build to build, or --flash to upload.")
        return 0
    plan = plans[0]
    build, upload = board_commands(plan, pio)
    if build is None:
        raise SetupError(plan["problem"] or "No environment was chosen.")
    if is_check_env(plan["env"]) and args.flash:
        raise SetupError("%s is a check build with invalid credentials; it must never be flashed."
                         % plan["env"])
    if args.flash:
        if not plan["can_flash"]:
            raise SetupError(CAPTURE_FLASH_NOTE)
        if plan["problem"] or upload is None:
            raise SetupError(plan["problem"] or "No upload port was chosen.")
        if not args.yes:
            if not interactive:
                raise SetupError("uploading needs your OK and this terminal can't ask; run it "
                                 "again with --yes.")
            answer = ask("Upload %s to %s on %s? [y/N] " % (plan["env"], plan["title"],
                                                            plan["port"])).strip().lower()
            if answer not in ("y", "yes"):
                raise SetupError("Stopped before uploading, as you asked; nothing was changed.")
    command = upload if args.flash else build
    out("== Running: " + " ".join(command))
    env = dict(environ)
    env.setdefault("PLATFORMIO_SETTING_ENABLE_TELEMETRY", "no")
    env["PYTHONUTF8"] = "1"
    result = run_command(command, capture=False, timeout=3600, env=env, cwd=str(root))
    if result.returncode != 0:
        raise SetupError("PlatformIO stopped with an error (its message is above).")
    out("Uploaded." if args.flash else "Built; nothing was uploaded.")
    return 0


def next_steps(system, perception, python):
    py = str(python)
    lines = ["Next steps:"]
    if system == "windows":
        lines.append("  Start the desktop console: .\\%s\\Scripts\\pythonw.exe .\\LocalKVM.pyw"
                     % VENV_NAME)
    else:
        lines.append("  Start the controller: %s -m kvm" % py)
    lines.append("  MCP server options: %s -m agent_kit.mcp_server --help" % py)
    lines.append("  Typing speed (wireless build): add --profile robotic, normal (default) or human "
                 "to the MCP server's --backend wireless --engine options.")
    if perception:
        lines.append("  Full offline tests: %s -B -m pytest -q -p no:cacheprovider tests bench" % py)
    lines.append("  Firmware: '%s -B pocket_setup.py firmware' finds the attached boards and shows "
                 "the exact commands for them; it writes to a board only with --flash. By hand:" % py)
    lines.extend("    " + command for command in FIRMWARE_BUILDS)
    lines.append("  Android phone controller: see docs/phone-controller.md "
                 "(sh wireless_kvm/termux/install.sh in Termux).")
    return lines


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="setup", description="Set up Pocket Agent's controller and check that it works.")
    parser.add_argument("--yes", "-y", action="store_true", help="Install without asking.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Check the machine and show what would run, without changing anything.")
    parser.add_argument("--no-perception", action="store_true",
                        help="Skip the local OCR packages (about 100 MB). The demo still runs.")
    parser.add_argument("--serial", action="store_true",
                        help="Also install pyserial, for the wired build's USB serial link.")
    parser.add_argument("--python", metavar="PATH", help="Use this Python 3.14 interpreter.")
    return parser.parse_args(argv)


class Setup:
    """The steps in order. Every external effect goes through injectable callables."""

    def __init__(self, args, root=ROOT, system=None, environ=None, run_command=run,
                 which=shutil.which, out=print, ask=input, interactive=None, machine=None):
        self.args, self.root = args, Path(root)
        self.environ = dict(os.environ if environ is None else environ)
        self.system = system or detect_system(self.environ)
        self.run, self.which, self.out, self.ask = run_command, which, out, ask
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self.machine = machine

    def say(self, text):
        self.out(text)

    def step(self, text):
        self.out("== " + text)

    def child_env(self):
        env = dict(self.environ)
        env["PYTHONUTF8"] = "1"
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        return env

    def confirm(self, question):
        if self.args.yes or self.args.dry_run:
            return True
        if not self.interactive:
            raise SetupError("installing needs your OK and this terminal can't ask; run it again with --yes.")
        answer = self.ask(question + " [Y/n] ").strip().lower()
        return answer in ("", "y", "yes")

    def execute(self, description, command, capture=True, timeout=None):
        if self.args.dry_run:
            self.say("   would run: " + " ".join(str(part) for part in command))
            return Result(0, "", "")
        return self.run(command, capture=capture, timeout=timeout, env=self.child_env(),
                        cwd=str(self.root))

    def install_python(self, missing):
        """Offer to install Python 3.14 when none was found, then look again."""
        command = python_install_command(self.system, self.which)
        if self.args.python or command is None:
            raise missing
        self.say("   64-bit Python 3.14 was not found. It can be installed with: " + " ".join(command))
        if self.args.dry_run:
            raise SetupError("dry run stopped at Python: install Python 3.14 first (the command "
                             "is above) to check the remaining steps.")
        if not self.confirm("Install Python 3.14 now?"):
            raise missing
        result = self.run(command, capture=False, timeout=1800, env=self.child_env(),
                          cwd=str(self.root))
        if result.returncode != 0:
            raise SetupError("installing Python 3.14 with %s failed (its message is above). %s"
                             % (command[0], python_install_hint(self.system)))
        for extra in installed_python_paths(self.system, self.environ):
            if Path(extra[0]).exists():
                info = probe_python(extra, self.run)
                if info is not None and info.problem() is None:
                    return info
        try:
            return find_python(self.system, None, self.which, self.run)
        except SetupError:
            raise SetupError("Python 3.14 was installed. Open a new terminal so it is on PATH, "
                             "then run setup again.")

    def main(self):
        if self.system == "termux":
            raise SetupError("On Android, use the Termux installer instead: "
                             "sh wireless_kvm/termux/install.sh (see docs/phone-controller.md).")
        perception = not self.args.no_perception

        self.step("Python")
        try:
            info = find_python(self.system, self.args.python, self.which, self.run)
        except SetupError as missing:
            info = self.install_python(missing)
        started = " ".join(info.command)
        self.say("   " + info.executable + ("" if started == info.executable else " (%s)" % started))

        self.step("Environment " + VENV_NAME)
        state = venv_state(self.root, self.system, self.run)
        python = venv_python(self.root, self.system)
        self.say("   " + ("reusing the existing one" if state == "reuse" else "will create it"))

        self.step("This machine")
        gpu = detect_gpu(self.system, self.machine, self.which, self.run)
        for line in gpu_report(gpu):
            self.say("   " + line)
        self.say("   CPU threads available: %s." % (os.cpu_count() or "unknown"))
        self.say("   " + ocr_threads_status(self.environ))
        self.say("   OCR detector size stays at 1920 px (fixed in agent_kit/textreader.py; "
                 "smaller sizes read worse in the measurements).")
        if self.system == "windows" and " " in str(self.root):
            self.say("   Note: this folder's path has a space. The ESP-IDF firmware build needs a "
                     "path without spaces; move the checkout or set PLATFORMIO_CORE_DIR.")

        what = "the pinned test tools" + (" and local OCR packages" if perception else "")
        if not self.confirm("Set up %s with %s?" % (VENV_NAME, what)):
            raise SetupError("Stopped before installing, as you asked; nothing was changed.")

        if state == "create":
            self.step("Creating " + VENV_NAME)
            result = self.execute("venv", info.command + ["-m", "venv", str(self.root / VENV_NAME)],
                                  timeout=300)
            if result.returncode != 0:
                hint = (" On Debian or Ubuntu, install the python3.14-venv package first."
                        if self.system == "linux" else "")
                raise SetupError("Creating %s failed: %s.%s"
                                 % (VENV_NAME, _last_line(result.stderr), hint))

        self.step("Installing packages (pinned by %s)" % LOCK)
        pip_ok = self.execute("pip check", [str(python), "-m", "pip", "--version"], timeout=60)
        if pip_ok.returncode != 0:
            self.execute("ensurepip", [str(python), "-m", "ensurepip", "--upgrade"], timeout=300)
        if not self.args.dry_run:
            self.say("   Downloading on the first run can take a few minutes.")
        result = self.execute("install", install_command(python, perception, self.args.serial),
                              capture=False, timeout=3600)
        if result.returncode != 0:
            raise SetupError("Installing the Python packages failed (pip's message is above). "
                             "Check the internet connection and run setup again.")
        if not self.args.dry_run:
            clash = conflicting_packages(python, self.run)
            if clash:
                raise SetupError("%s also has %s, which breaks the pinned packages. Run '%s -m pip "
                                 "uninstall -y %s onnxruntime opencv-python-headless' and then "
                                 "setup again." % (VENV_NAME, ", ".join(clash), python,
                                                   " ".join(clash)))

        self.step("Self-check: synthetic demo (no hardware)")
        result = self.execute("demo", [str(python), "-B", "examples/fake_agent_demo.py"],
                              timeout=300)
        if not self.args.dry_run:
            if result.returncode != 0:
                raise SetupError("The synthetic demo failed: %s." % _last_line(result.stderr))
            check_demo(result.stdout)
            self.say("   passed: one acknowledged click, changed image, paused at the end")

        if perception:
            self.step("Self-check: local OCR on a generated image")
            result = self.execute("preflight", [str(python), "-B", "-m", "wireless_kvm.preflight",
                                                "--ocr"], timeout=600)
            if not self.args.dry_run:
                report = check_preflight(result.stdout)
                ocr = report["ocr"]
                warm = statistics.median(ocr.get("warm_roi_ms") or [0])
                self.say("   passed: read %d lines; first read %.0f ms (model load included), "
                         "then about %.0f ms" % (ocr["lines"], ocr.get("first_ms", 0), warm))
                self.say("   ONNX Runtime providers: " +
                         ", ".join(report.get("onnxruntime_providers") or ["none reported"]))

        self.step("Firmware tools")
        pio = find_platformio(self.system, self.which)
        if pio:
            self.say("   PlatformIO found: " + pio)
        else:
            self.say("   PlatformIO not found. You only need it to build firmware: install the "
                     "PlatformIO IDE extension for VS Code or PlatformIO Core (docs.platformio.org).")

        self.say("")
        self.say("Dry run finished; nothing was changed." if self.args.dry_run
                 else "Setup finished. Run it again any time; it only fixes what is missing.")
        for line in next_steps(self.system, perception, python):
            self.say(line)
        return 0


def _last_line(text):
    lines = [line.strip() for line in (text or "").strip().splitlines() if line.strip()]
    return lines[-1] if lines else "no error message"


def main(argv=None, **injected):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["firmware"]:
        try:
            return firmware_main(argv[1:], **injected)
        except SetupError as error:
            (injected.get("out") or print)("Firmware stopped: %s" % error)
            return 1
        except KeyboardInterrupt:
            (injected.get("out") or print)("Firmware stopped: interrupted.")
            return 130
    args = parse_args(argv)
    try:
        return Setup(args, **injected).main()
    except SetupError as error:
        (injected.get("out") or print)("Setup stopped: %s" % error)
        return 1
    except KeyboardInterrupt:
        (injected.get("out") or print)("Setup stopped: interrupted. Run it again to continue.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
