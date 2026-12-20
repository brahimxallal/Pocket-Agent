"""browser-use, tools-only variant: the agent acts on the remote PC ONLY through the kvm_* tools.

The console page is still opened, but only as the agent's eyes (the live picture with percent
rulers). Every click, key and text goes through the LocalKVM Agent API, so each action is
acknowledged by the ESP32. This also shows how to add the kvm_* tools to a ``Tools`` object that
already carries your own tools.

Same requirements and CONFIDENTIALITY WARNING as browser_use_console.py: the LLM provider receives
pictures of the remote PC's screen, so the operator must authorise it (LOCALKVM_ALLOW_CLOUD_LLM=1).

    py -3.11 examples\\browser_use_tools.py --check          # no LLM: only checks LocalKVM Agent
    py -3.11 examples\\browser_use_tools.py "Open the Start menu and launch Calculator"
"""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from agent_kit.browser_use_tools import enforce_privacy_controls  # noqa: E402

enforce_privacy_controls()

from agent_kit import LocalKVMClient, LocalKVMError  # noqa: E402
from agent_kit.browser_use_tools import (  # noqa: E402
    CONSOLE_URL,
    SYSTEM_HINT,
    build_tools,
    recommended_browser_args,
)
from browser_use_console import make_llm, require_authorisation  # noqa: E402

TOOLS_ONLY_HINT = SYSTEM_HINT + (
    "- In this run, act on the remote computer ONLY with the kvm_* tools: never click, type or press "
    "keys inside the console page itself. Use the page only to look at the picture.\n"
)


def check(client: LocalKVMClient) -> int:
    """Verify that LocalKVM Agent answers and has a picture, without any LLM."""
    try:
        status = client.status()
    except LocalKVMError as exc:
        print(exc.describe(), file=sys.stderr)
        return 1
    print("LocalKVM Agent OK: link={} screen={} paused={}".format(
        status.get("link", {}).get("text"),
        status.get("screen", {}).get("available"),
        status.get("agent", {}).get("paused"),
    ))
    return 0


async def run(task: str, client: LocalKVMClient) -> None:
    enforce_privacy_controls()
    from browser_use import ActionResult, Agent, BrowserProfile, BrowserSession, Tools

    tools = Tools()

    @tools.action("Report the size of the remote PC's screen in pixels (from LocalKVM Agent).")
    async def remote_screen_size() -> ActionResult:
        screen = (await asyncio.to_thread(client.status)).get("screen", {})
        return ActionResult(extracted_content="remote screen {}x{}".format(screen.get("width"), screen.get("height")))

    build_tools(client=client, tools=tools)  # adds kvm_status, kvm_click, ... to the same Tools

    session = BrowserSession(browser_profile=BrowserProfile(args=recommended_browser_args(), headless=False))
    agent = Agent(
        task="Open {} and use it only to watch the remote PC. Then, using only kvm_* tools: {}".format(
            CONSOLE_URL, task
        ),
        llm=make_llm(),
        tools=tools,
        browser_session=session,
        extend_system_message=TOOLS_ONLY_HINT,
    )
    await agent.run(max_steps=40)


def main() -> int:
    client = LocalKVMClient()
    if len(sys.argv) >= 2 and sys.argv[1] == "--check":
        return check(client)
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    require_authorisation()
    asyncio.run(run(" ".join(sys.argv[1:]), client))
    return 0


if __name__ == "__main__":
    sys.exit(main())
