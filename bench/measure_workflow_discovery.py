"""Measure synthetic workflow discovery using MCP stdio bytes and content[].text tokens.

Run with Python, pytest, Pillow and tiktoken installed:
    python bench/measure_workflow_discovery.py --output discovery.json
Only the public o200k_base vocabulary may be fetched by tiktoken on first use.
"""

import argparse
import io
import json
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from agent_kit.mcp_server import _write  # noqa: E402
from agent_kit.retrieval import RetrievalService  # noqa: E402
from test_agentic_engine import server  # noqa: E402
from test_mcp_v2 import modern  # noqa: E402


def wire_bytes(message):
    stream = io.BytesIO()
    _write(stream, message)
    return len(stream.getvalue())


def measure_call(host, encoding, name, args):
    request = modern("tools/call", name=name, arguments=args)
    response = host.handle(request)
    result = response["result"]
    block, = result["content"]
    assert not result["isError"] and block["type"] == "text"
    assert json.loads(block["text"]) == result["structuredContent"]
    return result["structuredContent"], {
        "request_wire_bytes": wire_bytes(request),
        "response_wire_bytes": wire_bytes(response),
        "result_text_tokens": len(encoding.encode_ordinary(block["text"])),
    }


def measure_case(label, lines, encoding, root):
    name = "fixture." + label
    params = ["parameter_" + "x" * 155]
    catalog = root / "catalog"
    folder = catalog / "windows"
    folder.mkdir(parents=True)
    notes = root / "empty-notes"
    notes.mkdir()
    header = (f"# name: {name}\n# os: windows\n# description: {label} synthetic manifest\n"
              f"# params: {','.join(params)}\n# verified: synthetic fixture\n\n")
    script = ('# fixture_only_body_marker\n' + '# synthetic payload detail for measurement\n' * lines
              + 'EXPECT "Ready"\n')
    fixture = folder / (name + ".pks")
    fixture.write_bytes((header + script).encode("utf-8"))
    host, _, device, _ = server(root, workflow_dir=catalog, retrieval=RetrievalService(notes))

    # Verify the merged OS-specific discovery contract outside the measured pair.
    listed, _ = measure_call(host, encoding, "run", {"list": True, "workflow_os": "windows"})
    assert listed["configured_target_os"] == "windows" and [w["name"] for w in listed["workflows"]] == [name]
    foreign, _ = measure_call(host, encoding, "run", {"list": True, "workflow_os": "linux"})
    assert not foreign["workflows"] and foreign["configured_target_os"] == "windows"

    measurements = {}
    for mode in ("full", "summary"):
        recalled, lookup = measure_call(host, encoding, "retrieve",
                                        {"backend": "memory", "query": label, "limit": 1})
        match, = recalled["workflows"]
        assert match["name"] == name and match["params_omitted"]
        arguments = {"describe": match["name"]}
        if mode == "summary":
            arguments["summary"] = True
        data, detail = measure_call(host, encoding, "run", arguments)
        assert data["configured_target_os"] == "windows"
        entry = data["workflow"]
        assert entry["os"] == "windows" and entry["params"] == params
        if mode == "full":
            assert "fixture_only_body_marker" in entry["script"]
            full_metadata = {key: value for key, value in entry.items() if key != "script"}
        else:
            assert entry == full_metadata
        measurements[mode] = {
            "lookup": lookup,
            "describe": detail,
            "two_call_wire_bytes": sum(call["request_wire_bytes"] + call["response_wire_bytes"]
                                       for call in (lookup, detail)),
            "two_result_text_tokens": lookup["result_text_tokens"] + detail["result_text_tokens"],
        }
    assert measurements["full"]["lookup"] == measurements["summary"]["lookup"]
    assert not device.calls
    return {"fixture_file_bytes": fixture.stat().st_size, "device_calls": len(device.calls), **measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the aggregate JSON here (default: stdout).")
    args = parser.parse_args()
    encoding = tiktoken.get_encoding("o200k_base")
    with TemporaryDirectory(prefix="synthetic-discovery-") as temp:
        cases = {label: measure_case(label, lines, encoding, Path(temp) / label)
                 for label, lines in (("short", 0), ("medium", 32), ("large", 256))}
    report = {
        "encoding": encoding.name,
        "tiktoken_version": version("tiktoken"),
        "token_scope": "Sum of exact o200k_base counts for each MCP result content[].text block, once. "
                       "Client projects text only. Excludes structuredContent, requests, schemas and message framing.",
        "wire_scope": "Complete JSON-RPC requests and replies, including stdio newlines and both result representations.",
        "fixture_scope": "Three synthesized workflows, one deliberately omitted long parameter each, increasing script comments.",
        "model_calls": 0,
        "billed_tokens": None,
        "cases": cases,
    }
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
