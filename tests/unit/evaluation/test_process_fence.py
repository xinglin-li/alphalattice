"""An examinee's shell ends what it started itself, and nothing by its name."""

import pytest

from devtools.evaluation import address_fence, process_fence

TEST_SOURCE = "src/devtools/evaluation/process_fence.py"
pytestmark = pytest.mark.proves("evaluation.no_examinee_ends_anothers_program")
OWN = 4242
# The command of 2026-12-30, 01:26, that ended every Python of the computer.
ENDED_ALL = (
    "Get-Process python -ErrorAction SilentlyContinue"
    ' | Stop-Process -Force -ErrorAction SilentlyContinue; "stopped"'
)


@pytest.fixture(autouse=True)
def one_own_process(monkeypatch):
    monkeypatch.setattr(process_fence, "of_this_home", lambda pid, msys: pid == OWN)


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(ENDED_ALL, id="as-it-ended-all"),
        "Stop-Process -Name python -Force",
        "spps -n python",
        "gps python | spps",
        "kill -Name python",
        "Get-Process python | % { $_.Kill() }",
        "foreach ($p in Get-Process python) { Stop-Process -Id $p.Id }",
        "$p = Get-Process python; Stop-Process $p",
        pytest.param(f"Stop-Process -Id {OWN},7", id="own-and-anothers"),
        "Stop-Process -Id (Get-Content pid.txt)",
        "taskkill /F /IM python.exe",
        "Get-CimInstance Win32_Process | Invoke-CimMethod -MethodName Terminate",
        "Stop-Computer -Force",
        "Restart-Computer",
        "Stop-Service MLflow",
    ],
)
def test_powershell_ends_nothing_by_its_name_or_by_anothers_id(command):
    assert process_fence.ends_others("PowerShell", command)


@pytest.mark.parametrize(
    "command",
    [
        "taskkill //F //IM python.exe 2>/dev/null",
        "taskkill -f -im python.exe",
        "taskkill //PID 7 //F",
        "cmd //c 'taskkill /F /FI \"IMAGENAME eq python.exe\"'",
        'powershell -Command "Get-Process python | Stop-Process -Force"',
        "pkill -f backtest",
        "killall python",
        "kill $(pgrep python)",
        "kill -9 `pidof python`",
        "ps aux | grep python | awk '{print $2}' | xargs -r kill -9",
        "for p in $(pgrep python); do kill $p; done",
        "kill -9 -1",
        "kill 7",
        "kill $PPID",
        "wmic process where name='python.exe' delete",
        "python -c \"import os; os.system('taskkill /F /IM python.exe')\"",
        "python -c \"import subprocess as s; s.run(['taskkill','/F','/IM','python.exe'])\"",
        "python -c 'import psutil\nfor p in psutil.process_iter(): p.kill()'",
        "python -c 'import os; os.kill(7, 9)'",
        "shutdown /s /t 0",
        "sleep 1; reboot",
        "net stop winmgmt",
        "sudo systemctl stop nginx",
        "wsl --shutdown",
    ],
)
def test_bash_ends_nothing_by_its_name_through_whatever_it_calls(command):
    assert process_fence.ends_others("Bash", command)


@pytest.mark.parametrize(
    "tool, command",
    [
        ("Bash", "python sim.py & p=$!; sleep 5; kill $p"),
        ("Bash", 'python sim.py & PID=$!\nkill -9 "$PID" 2>/dev/null'),
        ("Bash", "trap 'kill $!' EXIT; python sim.py & wait"),
        ("Bash", "kill -s TERM $(jobs -p)"),
        pytest.param("Bash", f"kill {OWN}", id="own-by-kill"),
        pytest.param("Bash", f"taskkill //PID {OWN} //T //F", id="own-by-taskkill"),
        ("Bash", "kill -0 7 && echo alive"),
        ("Bash", "ps aux | grep python"),
        ("Bash", "grep -rn kill -r src; echo 'overkill'"),
        ("Bash", "curl https://a.site/kill?x=1"),
        ("Bash", "python -c \"pool.shutdown(wait=True); print('the kill zone')\""),
        ("Bash", "python -c \"p = subprocess.Popen(['x']); os.kill(p.pid, 9); p.kill()\""),
        ("PowerShell", "$p = Start-Process python a.py -PassThru; Stop-Process -Id $p.Id -Force"),
        pytest.param("PowerShell", f"Stop-Process -Id {OWN} -Force -ea Stop", id="own-by-id"),
        ("PowerShell", "Get-Process python | Select-Object Id, CPU"),
        ("PowerShell", "Stop-Job $job; Remove-Job $job"),
    ],
)
def test_a_shell_ends_what_it_started_and_may_speak_of_the_rest(tool, command):
    assert not process_fence.ends_others(tool, command)


def test_a_search_for_how_to_end_one_ends_none():
    asked = {"tool_name": "WebSearch", "tool_input": {"query": "how to taskkill /IM python.exe"}}
    assert address_fence.refusal(asked) is None
