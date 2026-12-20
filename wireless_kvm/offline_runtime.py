"""Foreground, local-only inference for experimental offline suggestions."""
import hashlib
import json
import os
from pathlib import Path
import stat

from agent_kit.offline import ArgumentParser

MODEL_NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
MODEL_SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"


def command(model):
    """Validate the pinned local asset before starting the native process."""
    model = Path(model)
    try:
        info = model.lstat()
        if not stat.S_ISREG(info.st_mode) or model.is_symlink():
            raise ValueError("model_unavailable")
        with model.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        raise ValueError("model_unavailable") from None
    if digest != MODEL_SHA256:
        raise ValueError("model_hash_mismatch")
    return ["llama-server", "--model", str(model), "--alias", "pocket-offline",
            "--host", "127.0.0.1", "--port", "8089", "--offline", "--no-agent",
            "--no-ui", "--no-ui-mcp-proxy", "--log-disable", "--device", "none",
            "-ngl", "0", "--ctx-size", "1024", "--parallel", "1", "--threads", "2",
            "--threads-batch", "2", "--batch-size", "128", "--ubatch-size", "64",
            "--n-predict", "40", "--cache-ram", "0"]


_STRIPPED_ENV = frozenset({
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    "hf_token", "hf_token_path", "ld_preload", "ld_library_path",
    "hf_hub_offline", "do_not_track",
})


def environment(source):
    env = {key: value for key, value in source.items()
           if not key.upper().startswith("LLAMA_")
           and key.lower() not in _STRIPPED_ENV}
    env["HF_HUB_OFFLINE"] = "1"
    env["DO_NOT_TRACK"] = "1"
    return env


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    model = Path.home() / ".local/share/pocket-agent/offline" / MODEL_NAME
    try:
        args = command(model)
        os.execvpe(args[0], args, environment(os.environ))
    except ValueError as error:
        print(json.dumps({"ok": False, "code": str(error)}))
        return 2
    except OSError:
        print(json.dumps({"ok": False, "code": "runtime_unavailable"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
