"""Windows launcher behavior with fake process/HTTP boundaries, never KVM hardware."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which('pwsh')
pytestmark = pytest.mark.skipif(PWSH is None or os.name != 'nt', reason='Windows PowerShell 7 required')


def run_ps(script):
    return subprocess.run([PWSH, '-NoProfile', '-NonInteractive', '-Command', script],
                          text=True, capture_output=True, timeout=15)


def quote(path):
    return "'" + str(path).replace("'", "''") + "'"


@pytest.mark.parametrize(('mode', 'tokens'), [
    ('start', 1024), ('start', 768), ('start', 512), ('start', 256),
    ('reuse', 1024), ('reuse', 768), ('reuse', 512), ('reuse', 256),
    ('foreign', 1024), ('wrong_process', 1024), ('wrong_tokens', 512),
    ('duplicate_override', 1024), ('missing_offline', 1024), ('wrong_port', 1024),
])
def test_holo_start_reuse_or_refuse_foreign_service(tmp_path, mode, tokens):
    model = tmp_path / 'model with spaces'
    runtime = tmp_path / 'runtime'
    model.mkdir()
    runtime.mkdir()
    for path in (model / 'Holo2-4B.IQ4_XS.gguf', model / 'Holo2-4B.mmproj-Q8_0.gguf',
                 runtime / 'llama-server.exe'):
        path.touch()
    argv = [str(runtime / 'llama-server.exe'), '-m', str(model / 'Holo2-4B.IQ4_XS.gguf'),
            '--mmproj', str(model / 'Holo2-4B.mmproj-Q8_0.gguf'),
            '--alias', 'holo2-4b-local', '--host', '127.0.0.1', '--port', '18879',
            '-ngl', '99', '-c', '2048', '-np', '1', '-t', '4', '-fa', 'on', '--jinja',
            '--image-min-tokens', str(tokens), '--image-max-tokens', str(tokens),
            '--offline', '--no-webui', '--no-agent', '--no-ui-mcp-proxy', '--no-slots',
            '--cache-ram', '0', '--cache-reuse', '0', '--log-disable']
    expected = subprocess.list2cmdline(argv)
    actual = expected
    if mode == 'wrong_tokens':
        actual = actual.replace('--image-max-tokens 512', '--image-max-tokens 1024')
    elif mode == 'duplicate_override':
        actual += ' --host 0.0.0.0'
    elif mode == 'missing_offline':
        actual = actual.replace(' --offline', '')
    elif mode == 'wrong_port':
        actual = actual.replace('--port 18879', '--port 18880')
    script = f'''
$ErrorActionPreference = 'Stop'
$global:started = 0
$global:fakeMode = '{mode}'
$global:runtime = {quote(runtime)}
$global:model = {quote(model)}
$global:expected = {quote(expected)}
$global:actual = {quote(actual)}
function Get-NetTCPConnection {{
    if ($global:fakeMode -ne 'start' -or $global:started) {{
        [pscustomobject]@{{LocalAddress='127.0.0.1'; OwningProcess=123}}
    }}
}}
function Get-CimInstance {{
    $executable = if ($global:fakeMode -eq 'wrong_process') {{'C:\\unexpected.exe'}} else {{Join-Path $global:runtime 'llama-server.exe'}}
    [pscustomobject]@{{ExecutablePath=$executable;
        CommandLine=$global:actual}}
}}
function Invoke-RestMethod {{
    param($Uri, [switch]$NoProxy, $TimeoutSec)
    if ($Uri.EndsWith('/health')) {{ return @{{status='ok'}} }}
    $alias = if ($global:fakeMode -eq 'foreign') {{'unexpected-model'}} else {{'holo2-4b-local'}}
    return @{{data=@(@{{id=$alias}})}}
}}
function Invoke-SyntheticPython {{
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$ArgumentList)
    if ($ArgumentList -contains '--command-line') {{ $global:LASTEXITCODE = 0; return $global:expected }}
    if (-not ($ArgumentList -contains (Join-Path $global:model 'Holo2-4B.IQ4_XS.gguf'))) {{throw 'Wrong weights'}}
    if ($ArgumentList[$ArgumentList.IndexOf('--image-min-tokens') + 1] -ne '{tokens}' -or
        $ArgumentList[$ArgumentList.IndexOf('--image-max-tokens') + 1] -ne '{tokens}') {{throw 'Wrong image budget'}}
    $global:started += 1
    $global:LASTEXITCODE = 0
    123
}}
function Get-Process {{
    [pscustomobject]@{{Id=123; HasExited=$false}}
}}
try {{
    $result = & {quote(ROOT / 'wireless_kvm/start-holo.ps1')} -ModelRoot $global:model -RuntimeRoot $global:runtime -Port 18879 -Python Invoke-SyntheticPython -ImageTokens {tokens}
    @{{result=$result; started=$global:started}} | ConvertTo-Json -Depth 5 -Compress
}} catch {{ @{{error=$_.Exception.Message; started=$global:started}} | ConvertTo-Json -Compress; exit 3 }}
'''
    result = run_ps(script)
    data = json.loads(result.stdout)
    if mode not in ('start', 'reuse'):
        assert result.returncode == 3
        assert data['started'] == 0
        assert 'Unexpected' in data['error']
    else:
        assert result.returncode == 0, result.stderr + result.stdout
        assert data['result']['ready'] is True
        assert data['started'] == (mode == 'start')
        assert data['result']['reused'] == (mode == 'reuse')
        assert data['result']['image_tokens'] == tokens


@pytest.mark.parametrize('mode', ['off', 'full'])
def test_system_stdout_is_only_mcp_and_autonomy_is_explicit(tmp_path, mode):
    source = ROOT / 'wireless_kvm/start-system.ps1'
    assert source.exists(), 'Unified system launcher is missing'
    shutil.copyfile(source, tmp_path / source.name)
    (tmp_path / 'start-holo.ps1').write_text(
        "param($Port,$Python,$ImageTokens)\nif ($ImageTokens -ne 768) {throw 'Image budget not forwarded'}\n"
        "[pscustomobject]@{pid=123;ready=$true;endpoint='http://127.0.0.1:8080'}\n",
        encoding='utf-8')
    (tmp_path / 'start-agent.ps1').write_text(
        'param($DeviceUrl,$KeyboardLayout,$Python,[Parameter(ValueFromRemainingArguments=$true)][string[]]$AgentArguments)\n'
        '@{url=$DeviceUrl;layout=$KeyboardLayout;args=$AgentArguments} | ConvertTo-Json -Compress\nexit 0\n',
        encoding='utf-8')
    result = run_ps(f"& {quote(tmp_path / source.name)} -DeviceUrl https://192.0.2.20 -KeyboardLayout fr -Autonomy {mode} -ImageTokens 768")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data['layout'] == 'fr'
    argv = data['args']
    assert argv[argv.index('--autonomy') + 1] == mode
    assert argv[argv.index('--grounding-family') + 1] == 'holo2'
    assert '--protocol-compatibility' in argv
    assert ('--autonomy-max-actions' in argv) == (mode == 'full')
    assert 'Holo ready' in result.stderr
    assert '--engine' not in argv and '--pin-certificate' not in argv


@pytest.mark.parametrize('extra,expected,ok', [
    ('-Engine -SpeedProfile robotic -TargetOs linux -PinCertificate',
     ['--engine', '--profile', 'robotic', '--target-os', 'linux', '--pin-certificate'], True),
    ('-Engine', ['--engine', '--profile', 'normal', '--target-os', 'unknown'], True),
    ('-SpeedProfile human', [], False),
    ('-TargetOs windows', [], False),
])
def test_system_engine_switches_are_explicit(tmp_path, extra, expected, ok):
    source = ROOT / 'wireless_kvm/start-system.ps1'
    shutil.copyfile(source, tmp_path / source.name)
    (tmp_path / 'start-holo.ps1').write_text(
        "param($Port,$Python,$ImageTokens)\n"
        "[pscustomobject]@{pid=123;ready=$true;endpoint='http://127.0.0.1:8080'}\n",
        encoding='utf-8')
    (tmp_path / 'start-agent.ps1').write_text(
        'param($DeviceUrl,$KeyboardLayout,$Python,[Parameter(ValueFromRemainingArguments=$true)][string[]]$AgentArguments)\n'
        '@{args=$AgentArguments} | ConvertTo-Json -Compress\nexit 0\n',
        encoding='utf-8')
    result = run_ps(f"& {quote(tmp_path / source.name)} -DeviceUrl https://192.0.2.20 -KeyboardLayout fr {extra}")
    if not ok:
        assert result.returncode != 0
        assert 'require -Engine' in result.stderr
        assert '--engine' not in result.stdout
        return
    assert result.returncode == 0, result.stderr
    argv = json.loads(result.stdout)['args']
    start = argv.index('--engine')
    assert argv[start:start + len(expected)] == expected
    assert argv[argv.index('--autonomy') + 1] == 'off'


@pytest.mark.parametrize('tokens', [0, 255, 257, 2048])
def test_holo_rejects_unbounded_image_budget_before_process_work(tokens):
    result = run_ps("function Get-NetTCPConnection {throw 'Process work must not be reached'}; "
                    f"& {quote(ROOT / 'wireless_kvm/start-holo.ps1')} -ImageTokens {tokens}")
    assert result.returncode != 0
    assert 'ValidateSet' in result.stderr or 'does not belong to the set' in result.stderr


def test_model_command_line_matches_windows_spawn_quoting_without_starting():
    argv = ['C:/fake runtime/llama-server.exe', '-m', 'C:/fake model/model.gguf', '--offline']
    result = subprocess.run([sys.executable, '-B', str(ROOT / 'wireless_kvm/start_model.py'),
                             '--command-line', *argv], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == subprocess.list2cmdline(argv)


def test_unavailable_holo_does_not_start_mcp(tmp_path):
    shutil.copyfile(ROOT / 'wireless_kvm/start-system.ps1', tmp_path / 'start-system.ps1')
    (tmp_path / 'start-holo.ps1').write_text("throw 'Synthetic model unavailable'\n", encoding='utf-8')
    (tmp_path / 'start-agent.ps1').write_text("Write-Output 'MCP MUST NOT START'\n", encoding='utf-8')
    result = run_ps(f"& {quote(tmp_path / 'start-system.ps1')} -DeviceUrl https://192.0.2.20 -KeyboardLayout fr")
    assert result.returncode != 0
    assert result.stdout == ''
    assert 'Synthetic model unavailable' in result.stderr


def test_model_spawn_is_local_offline_and_detaches_standard_streams(monkeypatch):
    from wireless_kvm.start_model import spawn_model
    seen = {}
    monkeypatch.setenv('LLAMA_MODEL', 'unwanted')
    monkeypatch.setenv('HF_TOKEN', 'synthetic-do-not-inherit')
    monkeypatch.setenv('HTTP_PROXY', 'http://192.0.2.1')

    def fake_process(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return type('Child', (), {'pid': 123})()

    monkeypatch.setattr(subprocess, 'Popen', fake_process)
    assert spawn_model('C:/runtime/llama-server.exe', ['--offline']) == 123
    assert seen['stdin'] == seen['stdout'] == seen['stderr'] == subprocess.DEVNULL
    assert seen['close_fds'] is True
    assert seen['env']['HF_HUB_OFFLINE'] == '1'
    assert not {'HF_TOKEN', 'HTTP_PROXY', 'LLAMA_MODEL'} & seen['env'].keys()
    assert seen['creationflags'] & subprocess.DETACHED_PROCESS


def test_detached_model_does_not_keep_parent_output_pipe_open():
    import signal
    from wireless_kvm import start_model  # noqa: F401
    script = ('import sys; from wireless_kvm.start_model import spawn_model; '
              'print(spawn_model(sys.executable, ["-c", "import time; time.sleep(5)"]), flush=True)')
    process = subprocess.Popen([sys.executable, '-B', '-c', script], cwd=ROOT,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    child = None
    try:
        stdout, stderr = process.communicate(timeout=3)
        assert process.returncode == 0, stderr
        child = int(stdout.strip())
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=7)
        if child is not None:
            os.kill(child, signal.SIGTERM)
