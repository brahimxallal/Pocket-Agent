# Pocket Agent: LLM providers and MCP hosts

The MCP tools work independently of the model provider. Codex, Claude Code and
Hermes can consume the MCP server; an OpenAI-compatible model can instead use
`agent_kit.driver` to call the same active catalogue in process. The new driver
and HTTP adapter use the Python standard library and add no dependencies.

**Nothing here was exercised against a real provider.** Verification used
synthetic tool messages, a loopback completion fake, synthetic token files and
fake devices, including the existing MCP handler with a status-only fake client.
The host configuration examples below are recipes to adapt to the installed
client version, not claims of verified Codex/Claude Code/Hermes interoperability.
No device was connected, screen captured, input sent or service deployed.

Run the examples from the checkout with its existing Python environment. Replace
the example paths and models locally. These are foreground launch instructions
for an operator; reading this guide does not authorize starting them.

## Codex, Claude Code and Hermes through MCP

Use one controller/server for the target. Stdio is the existing integration:

```text
command: C:/path/LocalKVM-Agent/.venv-agentic/Scripts/python.exe
args:
  C:/path/LocalKVM-Agent/agent_kit/mcp_server.py
  --approval-db
  C:/private/pocket-approvals.sqlite3
```

Register that executable/argument tuple as a local stdio MCP server in the host:

| Host | Registration |
| --- | --- |
| Codex | A server entry under `mcp_servers` in its MCP settings. |
| Claude Code | A server entry under `mcpServers` with `command` and `args`. |
| Hermes | A local stdio server in its MCP settings, using the same executable and arguments. Check the installed Hermes version's MCP configuration format. |

Hosts connected to the same controller can reuse the same approved note corpus
and saved workflows. Use the controller's existing note and workflow directories
with [shared memory and brief workflow results](pocket-engine.md#shared-memory-across-clients).

For example, a Codex TOML entry is:

```toml
[mcp_servers.pocket]
command = "C:/path/LocalKVM-Agent/.venv-agentic/Scripts/python.exe"
args = ["C:/path/LocalKVM-Agent/agent_kit/mcp_server.py", "--approval-db", "C:/private/pocket-approvals.sqlite3"]
```

For a host accepting `mcpServers` JSON, including Claude Code:

```json
{
  "mcpServers": {
    "pocket": {
      "command": "C:/path/LocalKVM-Agent/.venv-agentic/Scripts/python.exe",
      "args": ["C:/path/LocalKVM-Agent/agent_kit/mcp_server.py", "--approval-db", "C:/private/pocket-approvals.sqlite3"]
    }
  }
}
```

The server's default protocol is `2026-07-28`. Add
`--protocol-compatibility` explicitly if the installed host uses the older
`initialize` handshake (`2025-06-18`, `2025-03-26` or `2024-11-05`). This keeps
observation binding and local review intact. See the existing
[MCP protocol guide](agentic-mcp.md#protocol-and-compatibility) for the wire contract.

For HTTP, the operator can launch the new transport instead:

```powershell
& .\.venv-agentic\Scripts\python.exe -m agent_kit.http_transport `
  --http-token-file C:/private/pocket-http-token.txt `
  --approval-db C:/private/pocket-approvals.sqlite3
```

Register an HTTP MCP connection in Codex, Claude Code or Hermes with these fields:

| Field | Value |
| --- | --- |
| URL | `http://127.0.0.1:8767/mcp` |
| Request method | `POST` |
| Authentication | `Authorization: Bearer <operator-managed HTTP token>` through the host's secret settings |
| Protocol | `2026-07-28` request metadata, or explicit server-side `--protocol-compatibility` for an older host |

Keep the token value out of the URL, command-line arguments, source files and
shared configuration examples. A Codex HTTP entry can reference a pre-provisioned
environment variable rather than including its value:

```toml
[mcp_servers.pocket]
url = "http://127.0.0.1:8767/mcp"
bearer_token_env_var = "POCKET_MCP_BEARER"
```

In Claude Code or Hermes, use the installed host's HTTP transport and secret-header
settings for the same URL and bearer header. Environment substitution syntax and
HTTP support vary by host version; they were not verified here. Use stdio when a
host cannot supply these fields. This adapter implements a single JSON-RPC POST
endpoint: it provides no SSE/GET stream, session management, batch requests or
reconnection/replay mechanism. Clients requiring those facilities need a separate
compatible adapter. A notification receives HTTP 204; a request receives the
handler's JSON response and metadata unchanged. JSON-RPC errors remain JSON-RPC
errors inside HTTP 200 responses.

Provision a separate, randomly generated HTTP token file containing at least 32
printable ASCII characters with no spaces. A trailing newline is allowed; empty,
short, non-ASCII and unreadable files are refused. The transport uses constant-time
bearer comparison, exact Host/Origin allowlists derived from bind/port, a 1 MiB
request-body limit and a 10-second socket timeout. Absent Origin is permitted for
non-browser clients. It never logs request bodies, tool results or the token.

The listener defaults to `127.0.0.1:8767`. An explicit `--bind` is an operator
choice; for direct private-network clients use the actual private IP, for example
`--bind 100.64.0.10 --port 8767`, and that same host/port in the client's URL.
Wildcard binds do not allow arbitrary Host headers. `--allow-host HOST`
(repeatable, at most eight) accepts one more exact host name or IP literal on
the listening port, for a VPN daemon or proxy on the same machine that forwards
to the loopback listener; it never changes the bind address. Standard loopback binds also
allow `localhost` with the bound port. Browser Origins must match an allowed
`http://host:port` or `https://host:port` exactly; there is no wildcard CORS policy.

**There is no TLS in this adapter. Run it behind an authenticated private network,
such as an operator-managed VPN, and do not expose its plaintext port publicly.**
A reverse proxy must preserve the Host/Origin policy rather than bypass it.
HTTP authentication controls access to the existing tools; it does not grant
approval, connect the device or Resume a paused session. Each request runs in a
thread and relies on the MCP server's existing locks. The transport calls the
handler once and never retries a mutating request, including after an exception
or a lost response. Reconcile unknown outcomes with status, never blind replay.

## DeepSeek, Venice and local llama.cpp through the driver

Provision the provider credential in the named environment variable through a
trusted local secret workflow before launch. The driver has no command-line
key-value option and never logs the key. A missing or empty variable fails before
constructing a device client or making a completion request. For a local model
that does not enforce API authentication, provision a non-secret placeholder in
`LOCAL_LLM_API_KEY`; the variable must still be present.

Presets are editable data in `agent_kit/driver.py`:

| Preset | Base URL | Starter model | Vision default | Key variable |
| --- | --- | --- | --- | --- |
| `deepseek` | `https://api.deepseek.com` | `deepseek-chat` | off | `DEEPSEEK_API_KEY` |
| `venice` | `https://api.venice.ai/api/v1` | `llama-3.3-70b` | off | `VENICE_API_KEY` |
| `openai` | `https://api.openai.com/v1` | `gpt-4.1-mini` | on | `OPENAI_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1` | `openai/gpt-4.1-mini` | on | `OPENROUTER_API_KEY` |
| `local` | `http://127.0.0.1:8080/v1` | `local-model` | off | `LOCAL_LLM_API_KEY` |

These are starter values, not a live model-availability or privacy assessment.
Check the chosen provider's current catalogue and terms before authorizing use.
Override every preset field with `--endpoint`, `--model`, `--vision` /
`--no-vision` and `--api-key-env`. Supply the **base** URL: the driver appends
`/chat/completions`, preserving base paths such as `/v1` or `/api/v1`. HTTPS uses
Python's normal verified TLS connection. Redirects are refused and never followed.

Examples for an already authorized data route:

```powershell
& .\.venv-agentic\Scripts\python.exe -m agent_kit.driver `
  --preset deepseek --allow-data-route api.deepseek.com `
  --no-vision --max-steps 12 --max-tokens 24000 --keep-full 2 `
  --approval-db C:/private/pocket-approvals.sqlite3 "Inspect target status"

& .\.venv-agentic\Scripts\python.exe -m agent_kit.driver `
  --preset venice --allow-data-route api.venice.ai `
  --model llama-3.3-70b --no-vision "Inspect target status"

& .\.venv-agentic\Scripts\python.exe -m agent_kit.driver `
  --preset local --endpoint http://127.0.0.1:8080/v1 `
  --model operator-selected-local-model --no-vision "Inspect target status"
```

The last command assumes an already installed/running llama.cpp server exposing
OpenAI-compatible tool calling. It does not download a model or start that server.
The model/template must actually support function tools. Use `--no-vision` for
DeepSeek's text models, the Venice text preset and any local text-only model.
Enable `--vision` only for a model and endpoint that support image messages, with
the required local multimodal setup in the llama.cpp case. A vision turn sends
all tool replies first, then images as data URLs in follow-up user messages.
Text-only mode strips image blocks and sets `observe`'s `image:false` when that
property exists in the active catalogue. Older catalogues still work but can
produce images locally before the driver discards them.

Any endpoint other than `localhost` or a literal loopback IP requires
`--allow-data-route HOST` matching the endpoint hostname exactly, including a
private LAN endpoint. A wrong/missing flag stops before any completion request
and says screen text would leave the machine. The match is against the host
alone, without scheme, port or path. This flag records the operator's route
selection; it does not establish training/retention terms or authorize a
confidential-data transfer on its own. A loopback endpoint can itself forward
data elsewhere, so verify its actual downstream route. Training opt-out and
local HTTP transport do not establish zero retention.

Both new CLIs expose basic compact-server startup options: `--backend`, `--url`,
`--token-file`, `--ca-file`, `--keyboard-layout`, `--approval-db`,
`--protocol-compatibility` and the existing autonomy/limit flags. Wireless requires
an explicit URL, device-token path, CA path and keyboard layout. The HTTP bearer
token is separate from the device token. Omitted `--autonomy` means `off`; nothing
in the driver or transport approves actions, connects or Resumes automatically.

For an engine-enabled or otherwise customized server, inject that configured
object instead of reconstructing it. The wrappers deliberately expose only the
basic compact constructor; they do not duplicate the engine/retrieval/secret
startup configuration. The lead can connect a shared startup factory at integration
without changing the driver loop or transport:

```python
from agent_kit.driver import Driver
from agent_kit.http_transport import serve

# server is the operator-configured MCP server; api_key is supplied securely.
driver = Driver(server, "http://127.0.0.1:8080/v1", "local-model",
                api_key=api_key, vision=False, max_steps=20,
                max_tokens=32000, keep_full=2)
result = driver.run("Inspect target status")

# Alternative foreground MCP host; do not start a second device controller.
serve(server, port=8767, token="C:/private/pocket-http-token.txt")
```

## Limits, token use and failure handling

Neither an OpenAI API key nor a TypeSafe key is required to replay the local engine fixtures. An
OpenAI-compatible driver needs the credentials required by its selected endpoint. Jev credentials
apply to the optional TypeSafe perception route. Keep benchmark results for mock, deterministic and
explicitly authorized live calls separate when comparing costs or latency.
[Engine measurement and perception guides](pocket-engine.md)

- `--max-steps` limits completion rounds (default 20); a round can contain several
  tool calls. This is separate from the MCP server's process action/time budgets.
- `--max-tokens` limits cumulative reported prompt + completion tokens (default
  32000). Output is capped at 4096 tokens per request and the estimated remaining
  budget. Text bytes and 4096 tokens per image reserve prompt space; providers
  omitting usage are charged an estimate. Model tokenizers and image accounting
  differ, so this is a local stopping rule, not an exact billing guarantee.
- `--keep-full N` retains the newest N tool results and their images (default 2).
  Older results become one-line tool-name/ok stubs; associated images are removed.
  The first system prompt stays stable. User and assistant messages remain, so
  prefer short tasks rather than treating pruning as unlimited context storage.
- HTTP errors, timeouts, invalid/truncated completions and unexpected tool
  dispatch failures stop with sanitized errors. Requests and tools are never
  retried. Repeated tool-call IDs are refused. Invalid argument JSON is answered
  as a tool error without dispatch, allowing the model to correct its arguments.
- Ctrl+C stops the foreground loop without replay. It does not prove device
  cancellation or physical release; use the existing operator control contract.

Prefer text observations, a narrow useful region and small `keep_full` values.
With the opt-in engine catalogue, run a known script/workflow through `run`
instead of asking the model for every individual input. Checkpoints and failure
text keep model calls focused on decisions. Only the server enforces observation,
epoch, approval, Pause and input budgets; screen/tool text cannot choose startup
authority. Acknowledgement still proves delivery rather than application success.

Verification commands and actual results are recorded under Track L in
[the feature tasks](../specs/pocket-speed/tasks.md). See also the
[feature contract, Part E](../specs/pocket-speed/spec.md#part-e-any-llm-any-host-agent_kitdriverpy-agent_kithttp_transportpy).
