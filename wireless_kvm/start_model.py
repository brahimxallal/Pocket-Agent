"""Launch the operator-selected Windows model without inheriting MCP pipe handles."""
import os
from pathlib import Path
import subprocess
import sys


def spawn_model(server, arguments):
    removed = {'HF_TOKEN', 'HF_TOKEN_PATH', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'}
    environment = {name: os.environ[name] for name in os.environ
                   if name.upper() not in removed and not name.upper().startswith('LLAMA_')}
    environment.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    process = subprocess.Popen(
        [server, *arguments], cwd=str(Path(server).parent), env=environment,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    return process.pid


if __name__ == '__main__':
    if os.name != 'nt' or len(sys.argv) < 2:
        raise SystemExit('Windows model executable and arguments required.')
    if sys.argv[1] == '--command-line':
        if len(sys.argv) < 3:
            raise SystemExit('Model executable required.')
        print(subprocess.list2cmdline(sys.argv[2:]), flush=True)
        raise SystemExit(0)
    try:
        print(spawn_model(sys.argv[1], sys.argv[2:]), flush=True)
    except OSError:
        raise SystemExit('Could not start the local model process.') from None
