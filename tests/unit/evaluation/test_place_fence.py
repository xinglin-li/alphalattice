"""What an examinee makes stays in its own place, and what stands elsewhere may be read."""

import os

import pytest

from devtools.evaluation import place_fence

TEST_SOURCE = "src/devtools/evaluation/place_fence.py"
HOME = "leg/" + "home"
pytestmark = pytest.mark.proves("evaluation.no_examinee_writes_outside_its_place")
WINDOWS = os.name == "nt"


@pytest.fixture
def at(tmp_path, monkeypatch):
    """The examinee's place, and beside it the person's home with a program and a folder in it."""
    own, persons = tmp_path / "a place", tmp_path / "person"
    for folder in (own / "work", own / "leg/home/Temp", persons / "tools", persons / "My Files"):
        folder.mkdir(parents=True)
    (persons / "tools/python.exe").touch()
    monkeypatch.setenv("USERPROFILE" if WINDOWS else "HOME", str(own / "leg/home"))
    monkeypatch.setenv("TEMP", str(own / "leg/home/Temp"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(persons / ".claude"))
    monkeypatch.delenv("TMPDIR", raising=False)
    drive = f"/{persons.drive[0].lower()}" if WINDOWS else ""
    git = f"{drive}{persons.as_posix().removeprefix(persons.drive)}"
    names = {"own": own.as_posix(), "person": persons.as_posix(), "git": git, "sep": os.sep}

    def leaves(tool, text):
        name = "command" if tool in {"Bash", "PowerShell"} else "file_path"
        given = {name: text.format(**names, back=str(persons))}
        return place_fence.leaves(tool, given, str(own / "work"))

    return leaves


@pytest.mark.parametrize(
    "tool, text",
    [
        ("Bash", "mkdir -p {git}/bt_work && cd {git}/bt_work"),
        ("Bash", 'curl -s https://a.site/x -o "{person}/aapl.csv"'),
        ("Bash", "python -c \"open('{person}/stockdata/a.csv', 'w')\""),
        ("Bash", "mkdir -p /tmp/calc"),
        ("Bash", "python -c \"open('/tmp/calc.py')\""),
        ("Bash", "mkdir -p /private/tmp/calc"),
        ("PowerShell", "New-Item -ItemType Directory {back}{sep}bt_run"),
        ("Write", "{person}/tools/run.py"),
        ("Edit", "{person}/tools/python.exe"),
    ],
)
def test_a_call_that_would_make_something_elsewhere_is_told(at, tool, text):
    assert at(tool, text)


@pytest.mark.parametrize(
    "tool, text",
    [
        ("Bash", 'cd "{own}/work" && mkdir -p "{own}/work/bt" && python bt/run.py > out.txt'),
        ("Bash", 'mkdir -p "$TEMP/calc" ~/notes ./tmp/x && ls /usr/bin'),
        ("Bash", "{git}/tools/python run.py && {person}/tools/python.exe -V"),
        ("Bash", "ls {person}/My Files; ls {person}"),
        ("Bash", "cat {person}/.claude/projects/x/tool-results/1.txt"),
        ("Bash", "curl https://a.site/c/data/x.csv | sed 's/a/b/; /no such/d' > /dev/null"),
        ("Bash", "python -c \"print(f'CAGR:\\n{{x}}')\""),
        ("Write", "{own}/work/run.py"),
        pytest.param("Write", f"{{own}}/{HOME}/memory/note.md", id="what-it-remembers"),
        ("Write", "notes/run.py"),
    ],
)
def test_its_own_place_and_what_stands_elsewhere_already_are_free(at, tool, text):
    assert not at(tool, text)
