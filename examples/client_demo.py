"""LocalKVM Agent - plain Python client demo (stdlib only).

Needs LocalKVM Agent running (LocalKVM.bat) with the capture card open and the ESP32 connected.

    py -3 examples\\client_demo.py
    py -3 examples\\client_demo.py --url http://127.0.0.1:8766 --token-file agent-token --yes
"""

import argparse
import os
import sys
import tempfile
from typing import Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_kit import LocalKVMClient, LocalKVMError  # noqa: E402


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Click the remote screen centre and type 'hello'.")
    parser.add_argument("--url", help="LocalKVM Agent address (default http://127.0.0.1:8766)")
    parser.add_argument("--token-file", help="agent token file (default: agent-token in the repo)")
    parser.add_argument("--yes", action="store_true", help="do not ask before clicking and typing")
    args = parser.parse_args(argv)

    kvm = LocalKVMClient(base_url=args.url, token_file=args.token_file)
    try:
        status = kvm.status()
        link, screen, agent = status.get("link", {}), status.get("screen", {}), status.get("agent", {})
        print("link:   {} (keyboard/mouse {})".format(link.get("text"), "on" if link.get("hid") else "OFF"))
        print("screen: {}x{} available={}".format(screen.get("width"), screen.get("height"), screen.get("available")))
        print("agent:  paused={} {}".format(agent.get("paused"), agent.get("reason") or ""))

        shot = kvm.screenshot(max_width=1280)
        suffix = ".png" if shot.mime == "image/png" else ".jpg"
        fd, path = tempfile.mkstemp(prefix="localkvm-screenshot-", suffix=suffix)
        os.close(fd)
        shot.save(path)
        print("screenshot {}x{} of {}x{} saved to {} (private: delete it when done)".format(
            shot.image_w, shot.image_h, shot.screen_w, shot.screen_h, path))

        if not args.yes:
            answer = input("Click the CENTRE of the REMOTE PC and type 'hello' there? Type YES to continue: ")
            if answer.strip() != "YES":
                print("Cancelled; nothing was sent.")
                return 0

        result = kvm.click(50, 50, space="percent")
        print("click: {} (ticket {}, {} ms)".format(result.get("status"), result.get("ticket"), result.get("elapsed_ms")))
        result = kvm.type_text("hello")
        print("type:  {} (ticket {}, {} ms)".format(result.get("status"), result.get("ticket"), result.get("elapsed_ms")))
    except LocalKVMError as exc:
        print(exc.describe(), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
