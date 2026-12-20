"""One-command setup decisions, with every program call faked.

Nothing here creates a venv, runs pip, probes a GPU or starts the demo.
"""

import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pocket_setup as ps  # noqa: E402

GOOD = "3|14|64|0|/opt/py314/bin/python3.14"
DEMO_OK = json.dumps(ps.DEMO_EXPECTED)
PREFLIGHT_OK = json.dumps({"imports": {"onnxruntime": {"ok": True}, "rapidocr": {"ok": True}},
                           "onnxruntime_providers": ["CPUExecutionProvider"],
                           "ocr": {"lines": 6, "first_ms": 900.0, "warm_roi_ms": [40, 50, 45]}})


class FakeRunner:
    """Answers by the first matching rule; records every command."""

    def __init__(self, rules):
        self.rules, self.calls = rules, []

    def __call__(self, command, capture=True, timeout=None, env=None, cwd=None):
        command = [str(part) for part in command]
        self.calls.append(command)
        for match, result in self.rules:
            if match(command):
                return result(command) if callable(result) else result
        return ps.Result(127, "", "not found")


def probing(first):
    return lambda command: command[:len(first)] == first and command[-2] == "-c" and "sysconfig" in command[-1]


def args(*argv):
    return ps.parse_args(list(argv))


def no_tools(name):
    return None


# Python discovery ---------------------------------------------------------

@pytest.mark.parametrize("prefix,platform_name,expected", [
    ("/data/data/com.termux/files/usr", "linux", "termux"),
    ("", "win32", "windows"),
    ("", "darwin", "macos"),
    ("", "linux", "linux"),
    ("/fake/com.termuxish/usr", "linux", "linux"),
])
def test_detect_system(prefix, platform_name, expected):
    assert ps.detect_system({"PREFIX": prefix}, platform_name) == expected


def test_windows_prefers_the_py_launcher():
    runner = FakeRunner([(probing(["py", "-3.14"]), ps.Result(0, "3|14|64|0|C:\\Py314\\python.exe"))])
    info = ps.find_python("windows", which=no_tools, run_command=runner)
    assert info.command == ["py", "-3.14"] and info.problem() is None
    assert runner.calls[0][:2] == ["py", "-3.14"]


def test_uv_managed_python_is_tried_on_posix():
    runner = FakeRunner([
        (lambda c: c[:2] == ["uv", "python"], ps.Result(0, "/home/u/.uv/python3.14\n")),
        (probing(["/home/u/.uv/python3.14"]), ps.Result(0, GOOD)),
    ])
    info = ps.find_python("linux", which=lambda name: "/usr/bin/uv" if name == "uv" else None,
                          run_command=runner)
    assert info.command == ["/home/u/.uv/python3.14"]


@pytest.mark.parametrize("probe,reason", [
    ("3|13|64|0|/usr/bin/python3", "not 3.14"),
    ("3|14|32|0|C:\\Py32\\python.exe", "32-bit"),
    ("3|14|64|1|/usr/bin/python3.14t", "free-threaded"),
])
def test_unusable_pythons_are_explained(probe, reason):
    runner = FakeRunner([(probing(["python3"]), ps.Result(0, probe))])
    with pytest.raises(ps.SetupError) as error:
        ps.find_python("windows", which=no_tools, run_command=runner)
    message = str(error.value)
    assert reason in message and "winget install -e --id Python.Python.3.14" in message


def test_no_python_at_all_gives_the_install_hint_for_each_system():
    for system, hint in (("windows", "winget"), ("macos", "brew install python@3.14"),
                         ("linux", "uv python install 3.14")):
        with pytest.raises(ps.SetupError, match="64-bit Python 3.14 was not found") as error:
            ps.find_python(system, which=no_tools, run_command=FakeRunner([]))
        assert hint in str(error.value)


def test_explicit_python_must_still_be_314():
    runner = FakeRunner([(probing(["/x/python"]), ps.Result(0, "3|12|64|0|/x/python"))])
    with pytest.raises(ps.SetupError, match="--python"):
        ps.find_python("linux", explicit="/x/python", run_command=runner)
    with pytest.raises(ps.SetupError, match="did not start"):
        ps.find_python("linux", explicit="/missing", run_command=FakeRunner([]))


# Environment and packages ------------------------------------------------

def make_venv(root, system="linux"):
    python = ps.venv_python(root, system)
    python.parent.mkdir(parents=True)
    python.write_text("")
    return python


def test_venv_create_reuse_and_refusals(tmp_path):
    assert ps.venv_state(tmp_path, "linux", FakeRunner([])) == "create"
    python = make_venv(tmp_path)
    good = FakeRunner([(probing([str(python)]), ps.Result(0, GOOD))])
    assert ps.venv_state(tmp_path, "linux", good) == "reuse"
    old = FakeRunner([(probing([str(python)]), ps.Result(0, "3|13|64|0|x"))])
    with pytest.raises(ps.SetupError, match="Delete the .venv-agentic folder"):
        ps.venv_state(tmp_path, "linux", old)
    with pytest.raises(ps.SetupError, match="doesn't start"):
        ps.venv_state(tmp_path, "linux", FakeRunner([]))


def test_windows_venv_layout(tmp_path):
    assert ps.venv_python(tmp_path, "windows") == tmp_path / ".venv-agentic" / "Scripts" / "python.exe"


def test_install_command_follows_the_readme():
    full = ps.install_command("py", perception=True)
    assert full[full.index("-c") + 1] == "requirements-agentic-lock.txt"
    assert ["-r", "requirements-dev.txt"] == full[full.index("-r"):full.index("-r") + 2]
    assert "requirements-agentic.txt" in full and "pyserial" not in full
    lean = ps.install_command("py", perception=False, serial=True)
    assert "requirements-agentic.txt" not in lean and lean[-1] == "pyserial"


def test_requirement_files_named_by_setup_exist():
    for name in (ps.DEV_REQUIREMENTS, ps.PERCEPTION_REQUIREMENTS, ps.LOCK):
        assert (ROOT / name).is_file()


def test_conflicting_onnxruntime_builds_are_reported():
    runner = FakeRunner([(lambda c: c[1] == "-c", ps.Result(0, '["onnxruntime-gpu"]\n'))])
    assert ps.conflicting_packages("py", runner) == ["onnxruntime-gpu"]
    assert ps.conflicting_packages("py", FakeRunner([])) == []


# GPU and performance ------------------------------------------------------

def smi(output, code=0):
    return FakeRunner([(lambda c: c[0].endswith("nvidia-smi"), ps.Result(code, output))])


def test_nvidia_gpu_is_parsed():
    gpu = ps.detect_gpu("linux", "x86_64", lambda name: "/usr/bin/nvidia-smi",
                        smi("NVIDIA GeForce GTX 1650, 4096, 571.96\n"))
    assert (gpu.vendor, gpu.name, gpu.vram_mb, gpu.driver) == ("nvidia", "NVIDIA GeForce GTX 1650",
                                                               4096, "571.96")


@pytest.mark.parametrize("system,machine,runner,vendor", [
    ("linux", "x86_64", smi("", 9), "none"),
    ("linux", "x86_64", smi("garbage"), "none"),
    ("macos", "arm64", FakeRunner([]), "apple"),
    ("macos", "x86_64", FakeRunner([]), "none"),
])
def test_gpu_fallbacks(system, machine, runner, vendor):
    which = (lambda name: "/usr/bin/nvidia-smi") if system == "linux" else no_tools
    assert ps.detect_gpu(system, machine, which, runner).vendor == vendor


@pytest.mark.parametrize("gpu,expect", [
    (ps.GpuInfo("nvidia", "RTX", 8192, "1"), "Holo2-4B in a llama.cpp CUDA build"),
    (ps.GpuInfo("nvidia", "MX", 2048, "1"), "Qwen3-VL-2B"),
    (ps.GpuInfo("apple", "Apple Silicon"), "untested"),
    (ps.GpuInfo("none"), "Leave the optional grounding model off"),
])
def test_gpu_report_is_honest_about_cpu_ocr(gpu, expect):
    text = " ".join(ps.gpu_report(gpu))
    assert expect in text
    assert "OCR runs on the CPU" in text and "never downloads models" in text


def test_cpu_ocr_claim_matches_the_perception_code():
    source = (ROOT / "agent_kit" / "perception.py").read_text(encoding="utf-8")
    for provider in ("use_cuda", "use_dml"):
        assert '"EngineConfig.onnxruntime.%s": False' % provider in source
    lock = (ROOT / ps.LOCK).read_text(encoding="utf-8").split()
    assert any(line.startswith("onnxruntime==") for line in lock)
    assert not any(line.startswith("onnxruntime-") for line in lock)


@pytest.mark.parametrize("value", ["0", "9", "10", " 2", "two", ""])
def test_invalid_ocr_threads_stop_setup(value):
    with pytest.raises(ps.SetupError, match="POCKET_OCR_THREADS"):
        ps.ocr_threads_status({"POCKET_OCR_THREADS": value})


def test_ocr_threads_default_and_valid_value():
    assert "unset" in ps.ocr_threads_status({})
    assert "POCKET_OCR_THREADS=4" in ps.ocr_threads_status({"POCKET_OCR_THREADS": "4"})


# Self-checks --------------------------------------------------------------

def test_demo_report_is_checked():
    assert ps.check_demo(DEMO_OK)["clicks"] == 1
    with pytest.raises(ps.SetupError, match="paused_at_end"):
        ps.check_demo(json.dumps(dict(ps.DEMO_EXPECTED, paused_at_end=False)))
    with pytest.raises(ps.SetupError, match="did not print"):
        ps.check_demo("Traceback ...")


def test_preflight_report_is_checked():
    assert ps.check_preflight("banner\n" + PREFLIGHT_OK)["ocr"]["lines"] == 6
    broken = json.loads(PREFLIGHT_OK)
    broken["imports"]["rapidocr"]["ok"] = False
    with pytest.raises(ps.SetupError, match="rapidocr"):
        ps.check_preflight(json.dumps(broken))
    blank = dict(json.loads(PREFLIGHT_OK), ocr={"lines": 0, "error": "PerceptionError"})
    with pytest.raises(ps.SetupError, match="PerceptionError"):
        ps.check_preflight(json.dumps(blank))


def test_platformio_lookup(tmp_path):
    assert ps.find_platformio("linux", lambda name: "/bin/pio" if name == "pio" else None) == "/bin/pio"
    assert ps.find_platformio("linux", no_tools, home=tmp_path) is None
    pio = tmp_path / ".platformio" / "penv" / "Scripts" / "pio.exe"
    pio.parent.mkdir(parents=True)
    pio.write_text("")
    assert ps.find_platformio("windows", no_tools, home=tmp_path) == str(pio)


def test_pro_micro_build_matches_the_documented_board():
    ini = (ROOT / "firmware" / "promicro_hid" / "platformio.ini").read_text(encoding="utf-8")
    assert "[env:promicro16]" in ini and "sparkfun_promicro16" in ini
    assert any("-e promicro16" in line for line in ps.FIRMWARE_BUILDS)


def test_next_steps_print_build_commands_but_never_flash():
    text = "\n".join(ps.next_steps("windows", True, "py"))
    assert "LocalKVM.pyw" in text and "pio run -d firmware/esp32s3_hid" in text
    assert "upload" not in text and "-t upload" not in text


# Whole run ----------------------------------------------------------------

def full_runner(tmp_path, demo=DEMO_OK, clash="[]", pip_code=0):
    python = str(ps.venv_python(tmp_path, "linux"))

    def make_venv_now(command):
        make_venv(tmp_path)
        return ps.Result(0)

    return FakeRunner([
        (probing(["python3.14"]), ps.Result(0, GOOD)),
        (probing([python]), ps.Result(0, GOOD)),
        (lambda c: c[1:3] == ["-m", "venv"], make_venv_now),
        (lambda c: c[:4] == [python, "-m", "pip", "--version"], ps.Result(0, "pip 26")),
        (lambda c: c[:4] == [python, "-m", "pip", "install"], ps.Result(pip_code)),
        (lambda c: c[0] == python and c[1] == "-c", ps.Result(0, clash)),
        (lambda c: c[-1] == "examples/fake_agent_demo.py", ps.Result(0, demo)),
        (lambda c: c[-2:] == ["wireless_kvm.preflight", "--ocr"], ps.Result(0, PREFLIGHT_OK)),
    ])


def setup(tmp_path, runner, *argv, interactive=True, answer="y", environ=None):
    lines = []
    code = ps.main(list(argv), root=tmp_path, system="linux", environ=environ or {},
                   run_command=runner, which=no_tools, out=lines.append,
                   ask=lambda prompt: answer, interactive=interactive, machine="x86_64")
    return code, "\n".join(lines)


def test_full_run_installs_checks_and_prints_next_steps(tmp_path):
    runner = full_runner(tmp_path)
    code, text = setup(tmp_path, runner, "--yes")
    assert code == 0, text
    kinds = [c[1:3] for c in runner.calls]
    assert ["-m", "venv"] in kinds
    install = [c for c in runner.calls if c[2:4] == ["pip", "install"]][0]
    assert "requirements-agentic.txt" in install
    assert "passed: one acknowledged click" in text and "read 6 lines" in text
    assert "Setup finished" in text and "pio run -d firmware/promicro_hid -e promicro16" in text


def test_rerun_reuses_the_venv(tmp_path):
    make_venv(tmp_path)
    runner = full_runner(tmp_path)
    code, text = setup(tmp_path, runner, "--yes")
    assert code == 0 and "reusing the existing one" in text
    assert not any(c[1:3] == ["-m", "venv"] for c in runner.calls)


def test_dry_run_changes_nothing(tmp_path):
    runner = full_runner(tmp_path)
    code, text = setup(tmp_path, runner, "--dry-run", interactive=False)
    assert code == 0, text
    assert all(c[-2] == "-c" and "sysconfig" in c[-1] for c in runner.calls)
    assert not (tmp_path / ".venv-agentic").exists()
    assert "would run:" in text and "Dry run finished" in text


def test_no_perception_skips_ocr_packages_and_check(tmp_path):
    runner = full_runner(tmp_path)
    code, _ = setup(tmp_path, runner, "--yes", "--no-perception")
    assert code == 0
    assert not any("requirements-agentic.txt" in c for c in runner.calls)
    assert not any("wireless_kvm.preflight" in c for c in runner.calls)


def test_non_interactive_without_yes_asks_for_yes(tmp_path):
    code, text = setup(tmp_path, full_runner(tmp_path), interactive=False)
    assert code == 1 and "run it again with --yes" in text


def test_answering_no_changes_nothing(tmp_path):
    runner = full_runner(tmp_path)
    code, text = setup(tmp_path, runner, answer="n")
    assert code == 1 and "nothing was changed" in text
    assert not (tmp_path / ".venv-agentic").exists()


@pytest.mark.parametrize("runner_options,message", [
    ({"pip_code": 1}, "Installing the Python packages failed"),
    ({"clash": '["onnxruntime-gpu"]'}, "pip uninstall -y onnxruntime-gpu"),
    ({"demo": "{}"}, "did not end as expected"),
])
def test_each_failure_is_one_sentence_and_non_zero(tmp_path, runner_options, message):
    code, text = setup(tmp_path, full_runner(tmp_path, **runner_options), "--yes")
    assert code == 1
    stopped = [line for line in text.splitlines() if line.startswith("Setup stopped:")]
    assert len(stopped) == 1 and message in stopped[0]


def test_termux_points_to_its_own_installer(tmp_path):
    lines = []
    code = ps.main(["--yes"], root=tmp_path, environ={"PREFIX": "/data/data/com.termux/files/usr"},
                   run_command=FakeRunner([]), out=lines.append)
    assert code == 1 and "wireless_kvm/termux/install.sh" in lines[0]


def test_wrappers_start_the_module():
    for name in ("setup.ps1", "setup.sh", "setup.bat"):
        text = (ROOT / name).read_text(encoding="ascii")
        assert ("pocket_setup.py" in text) or ("setup.ps1" in text and name == "setup.bat")
    assert b"\r\n" not in (ROOT / "setup.sh").read_bytes()
    assert "-ExecutionPolicy Bypass" in (ROOT / "setup.bat").read_text(encoding="ascii")


@pytest.mark.skipif(os.name != "posix", reason="POSIX shell wrapper")
def test_shell_wrapper_help_runs():
    import subprocess

    done = subprocess.run(["sh", str(ROOT / "setup.sh"), "--help"], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0 and "--dry-run" in done.stdout


# Installing a missing Python ----------------------------------------------

def test_python_install_command_per_system():
    def has(*tools):
        return lambda name: "/bin/" + name if name in tools else None

    assert ps.python_install_command("windows", has("winget"))[:4] == ["winget", "install", "-e", "--id"]
    assert ps.python_install_command("macos", has("brew", "uv"))[0] == "brew"
    assert ps.python_install_command("linux", has("uv")) == ["uv", "python", "install", "3.14"]
    assert ps.python_install_command("linux", no_tools) is None


def _missing_python_setup(tmp_path, *argv, answer="y", install_code=0):
    installed = {"done": False}
    python = str(ps.venv_python(tmp_path, "linux"))

    def install(command):
        installed["done"] = True
        return ps.Result(install_code)

    def probe(command):
        return ps.Result(0, GOOD) if installed["done"] else ps.Result(127, "", "missing")

    runner = FakeRunner([
        (lambda c: c[:3] == ["uv", "python", "install"], install),
        (lambda c: c[:3] == ["uv", "python", "find"], ps.Result(1)),
        (probing(["python3.14"]), probe),
    ] + full_runner(tmp_path).rules[1:])
    lines = []
    code = ps.main(list(argv), root=tmp_path, system="linux", environ={}, run_command=runner,
                   which=lambda name: "/bin/uv" if name == "uv" else None, out=lines.append,
                   ask=lambda prompt: answer, interactive=True, machine="x86_64")
    return code, "\n".join(lines), runner, python


def test_missing_python_is_installed_after_a_yes(tmp_path):
    code, text, runner, _ = _missing_python_setup(tmp_path, "--yes")
    assert code == 0, text
    assert ["uv", "python", "install", "3.14"] in runner.calls
    assert "Setup finished" in text


def test_missing_python_answer_no_installs_nothing(tmp_path):
    code, text, runner, _ = _missing_python_setup(tmp_path, answer="n")
    assert code == 1 and "uv python install 3.14" in text
    assert ["uv", "python", "install", "3.14"] not in runner.calls


def test_missing_python_dry_run_only_names_the_command(tmp_path):
    code, text, runner, _ = _missing_python_setup(tmp_path, "--dry-run")
    assert code == 1 and "dry run stopped at Python" in text
    assert ["uv", "python", "install", "3.14"] not in runner.calls


# Firmware helper: boards by USB ID, environment and port, never a surprise upload ----------

PIO = "/bin/pio"


def pio_ports(*entries):
    """A 'pio device list --serial --json-output' answer: (port, vid, pid) or (port, None, None)."""
    items = []
    for name, vid, pid in entries:
        hwid = "USB VID:PID=%04X:%04X SER=1" % (vid, pid) if vid is not None else "PNP0501"
        items.append({"port": name, "description": "port " + name, "hwid": hwid})
    return json.dumps(items)


def firmware(*argv, ports="[]", build_code=0, answer="n", interactive=True):
    runner = FakeRunner([
        (lambda c: c[1:3] == ["device", "list"], ps.Result(0, ports)),
        (lambda c: c[1:2] == ["run"], ps.Result(build_code)),
    ])
    lines = []
    code = ps.main(["firmware"] + list(argv), root=ROOT, system="linux", environ={},
                   run_command=runner, which=lambda name: PIO if name == "pio" else None,
                   out=lines.append, ask=lambda prompt: answer, interactive=interactive)
    runs = [c for c in runner.calls if c[1:2] == ["run"]]
    return code, "\n".join(lines), runs


def test_firmware_envs_are_read_from_platformio_ini():
    assert ps.firmware_envs(ROOT, "promicro")[:2] == ["promicro8", "promicro16"]
    assert ps.firmware_envs(ROOT, "esp32s3_hid") == ["esp32-s3-devkitc-1-n16r8"]
    assert "esp32s3_capture_check" in ps.firmware_envs(ROOT, "esp32s3_capture")


def test_firmware_plan_by_default_runs_only_the_port_list():
    ports = pio_ports(("COM5", 0x10C4, 0xEA60), ("COM9", 0x1B4F, 0x9206), ("COM1", None, None))
    code, text, runs = firmware(ports=ports)
    assert code == 0 and runs == []
    assert "pio run -d firmware/promicro_hid -e promicro16 -t upload --upload-port COM9" in text
    assert "pio run -d firmware/esp32s3_hid -e esp32-s3-devkitc-1-n16r8 -t upload --upload-port COM5" in text
    assert "Nothing was built or uploaded" in text
    # The capture bridge gets a build command and never an upload command.
    assert "pio run -d firmware/esp32s3_capture -e esp32s3_capture" in text
    assert "esp32s3_capture -t upload" not in text and "recovery" in text


@pytest.mark.parametrize("pid,env", [(0x9204, "promicro8"), (0x9203, "promicro8"),
                                     (0x9206, "promicro16"), (0x9205, "promicro16")])
def test_pro_micro_clock_comes_from_its_usb_id(pid, env):
    plan = ps.plan_board("promicro", [{"port": "COM9", "description": "", "vid": 0x1B4F, "pid": pid,
                                       "kind": "promicro16" if pid >= 0x9205 else "promicro8",
                                       "label": ""}],
                         ps.firmware_envs(ROOT, "promicro"))
    assert plan["env"] == env and plan["port"] == "COM9" and not plan["problem"]


def test_a_clone_with_leonardo_ids_needs_the_clock_named():
    ports = pio_ports(("COM9", 0x2341, 0x8036))
    code, text, runs = firmware("--board", "promicro", "--flash", "--yes", ports=ports)
    assert code == 1 and runs == []
    assert "--env promicro16 or --env promicro8" in text
    code, text, runs = firmware("--board", "promicro", "--env", "promicro16", "--flash", "--yes", ports=ports)
    assert code == 0, text
    assert runs == [[PIO, "run", "-d", "firmware/promicro_hid", "-e", "promicro16", "-t", "upload",
                     "--upload-port", "COM9"]]


def test_the_wrong_clock_for_a_known_board_is_refused():
    code, text, runs = firmware("--board", "promicro", "--env", "promicro8", "--flash", "--yes",
                                ports=pio_ports(("COM9", 0x1B4F, 0x9206)))
    assert code == 1 and runs == [] and "other clock" in text


def test_several_boards_are_never_guessed_between():
    ports = pio_ports(("COM5", 0x10C4, 0xEA60), ("COM6", 0x1A86, 0x7523))
    code, text, runs = firmware("--board", "esp32s3_hid", "--flash", "--yes", ports=ports)
    assert code == 1 and runs == [] and "Several ports fit: COM5, COM6" in text
    code, text, runs = firmware("--board", "esp32s3_hid", "--port", "COM6", "--flash", "--yes", ports=ports)
    assert code == 0 and runs[0][-1] == "COM6"


def test_flash_asks_first_and_no_means_nothing_runs():
    ports = pio_ports(("COM9", 0x1B4F, 0x9206))
    code, text, runs = firmware("--board", "promicro", "--flash", ports=ports, answer="n")
    assert code == 1 and runs == [] and "Stopped before uploading" in text
    code, text, runs = firmware("--board", "promicro", "--flash", ports=ports, interactive=False)
    assert code == 1 and runs == [] and "--yes" in text
    code, text, runs = firmware("--board", "promicro", "--flash", ports=ports, answer="y")
    assert code == 0 and runs[0][-4:] == ["-t", "upload", "--upload-port", "COM9"]


def test_check_environments_and_the_capture_bridge_are_never_flashed():
    ports = pio_ports(("COM5", 0x303A, 0x1001))
    for env in ("esp32s3_capture_check", "esp32s3_capture", None):
        argv = ["--board", "esp32s3_capture", "--flash", "--yes"] + (["--env", env] if env else [])
        code, text, runs = firmware(*argv, ports=ports)
        assert code == 1 and runs == [], text
    # Building a check environment is fine: it is how compile errors are found.
    code, text, runs = firmware("--board", "esp32s3_capture", "--env", "esp32s3_capture_check", "--build",
                                ports=ports)
    assert code == 0 and runs == [[PIO, "run", "-d", "firmware/esp32s3_capture", "-e",
                                   "esp32s3_capture_check"]]
    assert ps.is_check_env("esp32s3_capture_tailnet_hd_check") and not ps.is_check_env("promicro16")


def test_build_never_uploads_and_needs_a_board():
    code, text, runs = firmware("--build")
    assert code == 1 and runs == [] and "--board" in text
    code, text, runs = firmware("--board", "esp32s3_hid", "--build")
    assert code == 0 and runs == [[PIO, "run", "-d", "firmware/esp32s3_hid", "-e", "esp32-s3-devkitc-1-n16r8"]]
    assert "nothing was uploaded" in text
    code, text, runs = firmware("--board", "esp32s3_hid", "--build", "--dry-run")
    assert code == 1 and runs == []


def test_unknown_env_and_missing_platformio():
    code, text, runs = firmware("--board", "promicro", "--env", "promicro32", "--build")
    assert code == 1 and runs == [] and "has no environment 'promicro32'" in text
    lines = []
    code = ps.main(["firmware"], root=ROOT, system="linux", environ={}, run_command=FakeRunner([]),
                   which=no_tools, out=lines.append)
    assert code == 1 and "PlatformIO was not found" in lines[-1]
