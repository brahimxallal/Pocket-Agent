"""Check the local setup or explicitly run the optional OpenAI MCP tunnel."""
import argparse
import getpass
import hashlib
import os
from pathlib import Path
import re
import subprocess
import warnings

from .diagnose import inspect_status
from .kvm_client import LocalKVMClient, LocalKVMError


ROOT = Path(__file__).resolve().parent.parent
BINARY_SHA256 = "7e93a39a567c87154a0aef2091b81100d78f9093c4603412cc2b55bed3dfe5ea"
SYSTEM_ENV = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "TEMP", "TMP",
              "USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH",
              "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Read-only local check (the default)")
    mode.add_argument("--run", action="store_true", help="Connect to OpenAI using a private tunnel")
    parser.add_argument("--tunnel-id", help="Tunnel ID; prompted locally if omitted with --run")
    parser.add_argument("--protocol-compatibility", action="store_true",
                        help="Explicitly allow older MCP initialize handshakes on the compact server")
    args = parser.parse_args(argv)
    if args.tunnel_id is not None and not args.run:
        parser.error("--tunnel-id requires --run")
    python = ROOT / ".venv-agentic/Scripts/python.exe"
    entrypoint = ROOT / "agent_kit/mcp_server.py"
    if not python.is_file() or not entrypoint.is_file():
        print("Compact MCP runtime is missing; prepare .venv-agentic and verify agent_kit/mcp_server.py first.")
        return 2
    mcp_command = [str(python.absolute()), str(entrypoint.absolute())]
    if args.protocol_compatibility:
        mcp_command.append("--protocol-compatibility")
    binary = ROOT / ".tools/openai-tunnel/v0.0.19/tunnel-client.exe"
    try:
        with binary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != BINARY_SHA256:
            print("Tunnel executable verification failed; reinstall the pinned official release.")
            return 2
        report = inspect_status(LocalKVMClient(base_url="http://127.0.0.1:8766",
                                              token_file=str(ROOT / "agent-token"), timeout=3))
    except (OSError, LocalKVMError, ValueError):
        print("Cannot verify the local setup; check the tunnel installation and LocalKVM service.")
        return 2
    if report.get("ready") is not True:
        print("LocalKVM is not ready. Resolve readiness checks or resume explicitly, then check again.")
        failed = [name for name, ok in report.get("checks", {}).items() if not ok]
        if failed:
            print("Failed checks: " + ", ".join(failed))
        return 1
    print("Pinned tunnel executable verified; LocalKVM is ready.")
    if not args.run:
        print("Local check only: remote account connection has not been verified.")
        return 0

    try:
        tunnel_id = args.tunnel_id if args.tunnel_id is not None else input("Tunnel ID: ").strip()
        if re.fullmatch(r"tunnel_[A-Za-z0-9_-]{1,128}", tunnel_id) is None:
            print("Invalid tunnel ID; copy the tunnel_ identifier from Platform settings.")
            return 2
        print("This connects MCP to OpenAI. Requested screenshots and tool results reach OpenAI, "
              "even with training disabled. Keep unrelated content off the target screen.")
        api_key = os.environ.get("CONTROL_PLANE_API_KEY", "").strip()
        if not api_key:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                api_key = getpass.getpass("Runtime API key (hidden; not saved): ").strip()
        if not api_key:
            print("A runtime key is required; no connection started.")
            return 2
    except (EOFError, getpass.GetPassWarning):
        print("Secure local input is unavailable. Run this launcher in an interactive terminal.")
        return 2
    except KeyboardInterrupt:
        return 130

    # Do not inherit unrelated providers' keys, proxy/tunnel configuration, or Python hooks.
    child_env = {name: value for name, value in os.environ.items() if name.upper() in SYSTEM_ENV}
    child_env.update(CONTROL_PLANE_API_KEY=api_key, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    del api_key
    runtime_dir = ROOT / ".remote-mcp"
    try:
        runtime_dir.mkdir(exist_ok=True)
        command = [str(binary), "run",
                   "--control-plane.base-url=https://api.openai.com",
                   "--control-plane.api-key=env:CONTROL_PLANE_API_KEY",
                   "--control-plane.tunnel-id=" + tunnel_id,
                   "--mcp.command", subprocess.list2cmdline(mcp_command),
                   "--mcp.stdio-send-initialized-notification=" + str(args.protocol_compatibility).lower(),
                   "--mcp.stdio-failure-policy=exit",
                   "--health.listen-addr=127.0.0.1:0",
                   "--health.url-file=" + str(runtime_dir / "health-url"),
                   "--allow-remote-ui=false", "--open-web-ui=false",
                   "--log.http-raw-unsafe=false", "--log.level=info",
                   "--tracing.enabled=false", "--harpoon.capture-payloads=false",
                   "--cloudflared.managed=false"]
        print("Starting tunnel; verify active polling and a remote status call before using it. "
              "Press Ctrl+C to stop.")
        return subprocess.run(command, cwd=ROOT, env=child_env, shell=False).returncode
    except OSError:
        print("Cannot start the tunnel. Check the local installation and runtime directory.")
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        child_env.clear()


if __name__ == "__main__":
    raise SystemExit(main())
