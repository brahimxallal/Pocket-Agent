"""browser-use agent that operates the remote PC through the LocalKVM Agent console page.

CONFIDENTIALITY WARNING
    The agent's LLM receives screenshots of the console page - that is, pictures of the REMOTE
    PC's screen - and the text it types there. With a cloud LLM (Anthropic, OpenAI, ...) that data is
    sent to that provider and handled under its retention terms. Run this only with the operator's
    explicit authorisation for that provider and that PC. The script refuses to start unless
    LOCALKVM_ALLOW_CLOUD_LLM=1 is set. browser-use telemetry and cloud sync are switched off here.

Needs Python >= 3.11, ``pip install browser-use``, LocalKVM Agent running (LocalKVM.bat) and the
provider's API key in the environment (ANTHROPIC_API_KEY or OPENAI_API_KEY).

Environment:
    LOCALKVM_ALLOW_CLOUD_LLM=1   the operator authorised sending the remote screen to the LLM provider
    LOCALKVM_LLM                 anthropic (default) or openai
    LOCALKVM_LLM_MODEL           model id (default for anthropic: claude-opus-5-5; required for openai)
    LOCALKVM_AGENT_URL           LocalKVM Agent address (default http://127.0.0.1:8766)

    set LOCALKVM_ALLOW_CLOUD_LLM=1
    py -3.11 examples\\browser_use_console.py "Open Notepad on the remote PC and type hello"
"""

import asyncio
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Keep browser-use's anonymous telemetry and cloud sync off (set before browser_use is imported).
from agent_kit.browser_use_tools import enforce_privacy_controls  # noqa: E402

enforce_privacy_controls()

from agent_kit.browser_use_tools import (  # noqa: E402
    CONSOLE_URL,
    SYSTEM_HINT,
    build_tools,
    recommended_browser_args,
)

DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"


def require_authorisation() -> None:
    """Stop unless the operator explicitly allowed sending the remote screen to a cloud LLM."""
    if os.environ.get("LOCALKVM_ALLOW_CLOUD_LLM") != "1":
        raise SystemExit(
            "Refusing to start: the LLM provider would receive pictures of the remote PC's screen.\n"
            "If the operator authorised this provider for this PC, set LOCALKVM_ALLOW_CLOUD_LLM=1."
        )


def make_llm() -> Any:
    """The chat model, chosen with LOCALKVM_LLM / LOCALKVM_LLM_MODEL."""
    provider = os.environ.get("LOCALKVM_LLM", "anthropic").strip().lower()
    model = os.environ.get("LOCALKVM_LLM_MODEL", "").strip()
    if provider == "anthropic":
        enforce_privacy_controls()
        from browser_use import ChatAnthropic

        return ChatAnthropic(model=model or DEFAULT_ANTHROPIC_MODEL)
    if provider == "openai":
        enforce_privacy_controls()
        from browser_use import ChatOpenAI

        if not model:
            raise SystemExit("Set LOCALKVM_LLM_MODEL to the OpenAI model id to use.")
        return ChatOpenAI(model=model)
    raise SystemExit("LOCALKVM_LLM must be 'anthropic' or 'openai', got {!r}".format(provider))


async def run(task: str, max_steps: int = 40) -> None:
    enforce_privacy_controls()
    from browser_use import Agent, BrowserProfile, BrowserSession

    session = BrowserSession(browser_profile=BrowserProfile(args=recommended_browser_args(), headless=False))
    agent = Agent(
        task=(
            "Open {url} - the LocalKVM Agent console, which shows a live picture of a REMOTE PC. "
            "Then, on that remote PC: {task}"
        ).format(url=CONSOLE_URL, task=task),
        llm=make_llm(),
        tools=build_tools(),
        browser_session=session,
        extend_system_message=SYSTEM_HINT,
    )
    await agent.run(max_steps=max_steps)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    require_authorisation()
    asyncio.run(run(" ".join(sys.argv[1:])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
