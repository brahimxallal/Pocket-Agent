"""Separate offline planning CLI. Suggestions never execute; standalone execution is blocked."""
import json
import sys

from agent_kit import offline


def main(argv=None):
    parser = offline.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--suggest", action="store_true",
                      help="experimental local model suggestion; never executes")
    mode.add_argument("--execute", action="store_true",
                      help="reserved exact-command execution; currently refuses without acquiring control")
    parser.add_argument("task", help="exact command, or a bounded natural-language task with --suggest")
    args = parser.parse_args(argv)
    status = 0
    if args.suggest:
        try:
            result = offline.suggest(args.task)
        except offline.OfflineError as exc:
            result = {"ok": False, "code": str(exc), "executed": False}
            status = 2
    else:
        action = offline.exact_action(args.task)
        if action is None:
            result = {"mode": "exact", "action": "abstain", "ok": False,
                      "code": "unknown_exact_command", "executed": False}
            status = 2
        elif args.execute:
            # Existing firmware /connect replaces an owner. Do not read configuration,
            # construct a controller, Resume, or invent a host-only ownership lock.
            result = {"mode": "exact", "action": action, "ok": False,
                      "code": "exclusive_controller_unavailable", "executed": False}
            status = 2
        else:
            result = {"mode": "exact", "action": action, "executed": False,
                      "handoff": offline.workflow_request(action)}
    print(json.dumps(result, ensure_ascii=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
