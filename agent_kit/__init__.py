"""LocalKVM Agent kit: tools that let AI agents drive the target PC through LocalKVM Agent.

- ``kvm_client``: small stdlib client for the token-protected REST API (``/api/agent/v1``).
- ``browser_use_tools``: optional custom tools for the browser-use library (Python >= 3.11).
- ``mcp_server``: MCP stdio entrypoint; compact OCR/approval tools by default.
- ``agentic_server``: five-tool interface with local perception and retrieval.

See AGENTS.md in the repository root.
"""

from .kvm_client import LocalKVMClient, LocalKVMError, Screenshot

__version__ = "3.0.0"

__all__ = ["LocalKVMClient", "LocalKVMError", "Screenshot", "__version__"]
