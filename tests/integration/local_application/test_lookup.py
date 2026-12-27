"""One sentence asked of the product: found, short, and without a Host, a workspace or a model."""

from __future__ import annotations

import json
import re
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from alphalattice.interface.local_application import cli, client, example_host, lookup
from alphalattice.interface.local_application.cli_contract import command_table, flag
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError

TEST_SOURCE = "src/alphalattice/interface/local_application/lookup.py"
EXAM = """\
goal | how long did each stage of the goal take
activity | what were the newest requests and what did each read
experience record | before I start I need to know what was tried earlier on this idea
plugin | new plugin scaffold pls
experience | does an old finding still hold given the new one
committee | what does comitee think of the book
workbench | get me a one-time link to the workbench
goal | I want to open a goal for the filings signal and bind this session to it
experience | find the older notes most related to tax-loss selling
goal | add note to goal momentum failed in small caps
portfolio-update | show the latest portfolio update
score | show the score snapshot the strategy published
plugin | what plugins are installed and what do they take
analyst-reads | who reads analyst bundles now
plugin | run that installed capability with these parameters
usage-reading | turn on reading the agents' usage for this workspace
strategy | how's my strategy been doing lately
activity | I have to wait for this task to end without a timer
experience | this old lesson is about the wrong sector, fix it
book | export a delivery report for the book
data data-update | are the prices and filings current?
strategy | turn the strategy on so it runs forward day by day
backup | I should back up what the workspace cannot rebuild before the change
portfolio | I need to see where the portfolio book stands before the committee meets
decision | what is waiting on me right now
model | I want to test this model on a copy of the workspace before anything else
strategy | before I try the strategy I should check its file is fine
portfolio-update | plan portfolio update for yesterdays sessions
automation | turn daily update on for these pkgs
goal | take this session to the open goal
goal | stop the goal, it's not worth it, mark it abandoned
research-update | show the latest research update and its book
analyst-reads | I need the analyst bundles to be read by the lead from now on
book | draft a book from one candidate of the study
trial | run a trial on the factor I planned
goal | the goal's target changed, update its declaration
committee | I'm on the committee, what's been said on the floor so far
candidate | put these two saved candidates side by side
review | the CRO wants a dossier for this book, send it to me
committee | send my view to the committee
task activity | is anythng still running?
experience | what did we learn from the last few runs
result | compare two saved results whats diff
feature | list formula factors in plan
session | print the exporter settings for claude code
review | I have to request a CRO review of this book before publishing
decision | I need to know whether the person already answered the question I asked
study | compare two finished books on the same data
portfolio-update | run the planned portfolio update
goal | I'm done with this goal, close it out
experience | 把我对这次试验的复盘记下来
committee | 投委会对仓位那块有什么意见
decision | 你问我的那个问题，我的答复是：是
committee | 把我写的意见递交给投委会
research-update | 先规划一下研究更新，对到最新一个交易日
experience | 前面几次失败的尝试，结论都记在哪儿了
data-update | 昨晚更新的那批行情数据入库完成没？
committee | 有没有人在投委会点我的名
portfolio | 这个组合在大跌的月份最多能亏多少
analyst-reads | 现在谁在读分析师的材料包
session | 这次对话用了多少 token
activity | 跑完了通知我的 codex 线程
network | 工作区能不能联网，现在是开着还是关着
score | 策略发布的打分快照给我看下
backup | 把工作区里重建不了的东西备份一份
storage | 工作区占了多少盘
decision | 等我回答那个问题，等到回答为止
automation | 把这个组合的资金定成 200 万美元
data experience | 用 SQL 查一下上周每只股票的收盘价
portfolio-update | 为昨天的交易时段规划一次组合更新
task activity | 机器上还有没有在跑的活儿？
trial | 把我规划的因子跑一次试验
committee | 我在投委会里，台上现在讨论到哪一条了
handoff | 基于这次因子决定的 alpha 声明，先预览一下，什么都别跑
portfolio | 投资组合现在是什么状况
declaration | 把这个声明在 JSON 和 YAML 之间转一下
model | 这个模型能不能在工作区的复制品上先试一下
issue | 数据里有哪些待处理的问题
schema operation | 这个命令要填哪些字段，给我看下模板
evidence | SEC 文件里哪些提到了这个短语
strategy | 拿 2018 年以来的数据回放这个策略，给我打个分
strategy | 把这个策略挂上，让它开始逐日往前推
result | 把这个结果导出成文件
incident | 有没有没处理的事故记录
strategy | 我想把一个选股规则写成代码文件，好让系统执行
decision | 现在有什么在等我拍板
risk-link | 把这份风险研究报告挂到组合上当证据
upgrade | 升级之后改了哪些研究，给我看一眼
strategy | 眼下在跑的那个策略，停掉吧
release | 把保存好的开发结果冻结成候选
evidence-consent | SEC 下载额度现在还剩多少
curation | 这次因子研究里哪些因子该留下，给我看选择依据
experience record | 这个想法以前试过没有，结果咋样
study | 两份跑完的组合，同一份数据，比一比
event | 把我刚做的这件事记进活动流
calibration | 用打分快照校准组合输入
plugin | 装了哪些插件，各要什么输入
review | 这个文件夹里分析师的回答都提交了吗
review | 这个组合的 CRO 卷宗发给我
study history | 全部研究里，做过的回测一共几个
"""  # noqa: RUF001
"""A hundred sentences, half of them Chinese, each after the families that answer it. Their writer
saw every command's purpose and none of the sentences the search reads."""


ASKED = """\
factor/momentum | Do last year's winners keep rising?
factor/momentum | 过去一年涨得最多的股票还会继续涨吗？
trap/best-of-many | I tried thirty versions and the best one has a t-value of 2.4. Is it real?
trap/best-of-many | 我试了很多参数，最好的那个可信吗？
trap/looking-ahead | Can I use a company's quarterly numbers from the last day of the quarter?
trap/only-the-survivors | 我的股票池是今天的标普 500 成分股，回测十年会有什么问题？
trap/too-short-a-span | Is two years of backtest enough to tell?
trap/overlapping-returns | How do I test 21-day forward returns taken every day?
trap/a-model-that-knows-the-future | 能不能让语言模型读 2023 年的新闻来预测当时的股价？
model/trading-costs | The strategy trades half its book every week. What will costs leave?
model/optimised-weights | 组合优化比等权更好吗？
factor/52-week-high | Does buying stocks at their 52-week high work?
factor/short-term-reversal | 上个月跌得最多的股票会反弹吗？
factor/idiosyncratic-volatility | Are calm stocks better than volatile ones?
factor/hard-to-trade | What does amihud_21 tell me?
data/the-newest-day | 今天收盘后马上取数据，成交量准不准？
data/a-ticker-is-not-a-company | A company changed its ticker. How do I join its history?
filing/public-after-the-close | 10-K 是盘后发布的，当天收盘能用吗？
filing/current-reports | Which 8-K should I read first?
filing/a-late-report | 公司推迟提交年报意味着什么？
"""  # noqa: RUF001
"""What a research asks, each after the entry of knowledge that answers it."""


FRONT = [
    asked
    for page in ("README.md", "README.zh-CN.md")
    for asked in re.findall(
        r"^```text\n(.*(?:biggest gainers|a factor:|涨得最多的股票|一个因子).*)\n```$",
        (Path(__file__).parents[3] / page).read_text("utf-8"),
        re.MULTILINE,
    )
]


def _line(sentence: str, *before: str) -> int:
    return cli.main(
        [*before, "lookup", sentence], serve=lambda _line: pytest.fail("it started a Host")
    )


@pytest.fixture
def no_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "models"))


@pytest.mark.proves("local_application.a_sentence_finds_its_command")
@pytest.mark.parametrize(
    ("store", "least"),
    [
        pytest.param("the run's", {"words and meaning": 95, "words alone": 85}, id="as-installed"),
        pytest.param("none", {"words alone": 85}, id="words-alone"),
    ],
)
def test_the_right_family_is_among_the_first_three(
    store: str, least: dict[str, int], request: pytest.FixtureRequest
) -> None:
    """Of a hundred sentences by a writer who saw none of those searched, ninety-five find a right
    family among the first three, and eighty-five where no model is installed, each in 2 KB."""
    if store == "none":
        request.getfixturevalue("no_model")
    exam = [line.split(" | ") for line in EXAM.splitlines()]
    assert (len(exam), len(FRONT)) == (100, 4)
    missed, ways = [], set()
    for families, asked in exam:
        told = lookup.answer(asked, cli.needs)
        ways.add(told["searched_by"])
        assert len(json.dumps(told, ensure_ascii=False).encode()) <= 2_048
        if not {*families.split()} & {entry.get("family") for entry in told["found"]}:
            missed.append(asked)
    (way,) = ways
    assert len(exam) - len(missed) >= least[way], missed
    # The front pages' own research questions, word for word: none ends in knowledge alone.
    for asked in FRONT:
        told = lookup.answer(asked, cli.needs)
        named = {one.get("family") for one in told["found"]} | {*told.get("more", ())}
        assert {"study", "feature"} & named, asked


@pytest.mark.proves("local_application.a_question_finds_what_is_known")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_a_research_question_finds_its_entry(store: str, request: pytest.FixtureRequest) -> None:
    """Each of twenty questions finds the entry that answers it, as the nearest one or by name
    among the next two, with the installed model or by words alone, as the server sends its
    answer and as the command line prints it."""

    def printed(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 200}))

    if store == "none":
        request.getfixturevalue("no_model")
    missed = []
    for line in ASKED.splitlines():
        name, asked = line.split(" | ")
        for told in (
            lookup.answer(asked, cli.needs),
            lookup.answer(asked, cli.needs, sent=printed),
        ):
            near = [one for one in told["found"] if "knowledge" in one]
            named = [one for row in near for one in (row["knowledge"], *row.get("also", ()))]
            if name not in named:
                missed.append(asked)
    assert len(ASKED.splitlines()) == 20 and missed == []


@pytest.mark.proves("local_application.a_lookup_takes_one_said_sentence")
@pytest.mark.parametrize(
    "asked",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        pytest.param("x" * 513, id="too-long"),
    ],
)
def test_a_sentence_that_says_nothing_or_too_much_is_refused(
    asked: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty sentence or one past 512 characters is refused with its admitted length."""
    with pytest.raises(SystemExit):
        _line(asked)
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "local_client.usage_invalid"
    assert "1 to 512" in json.dumps(answer)


@pytest.mark.proves("local_application.a_lookup_adds_what_the_workspace_learned")
@pytest.mark.parametrize(
    "where",
    [
        pytest.param("served", id="served"),
        pytest.param("stopped", id="no-host"),
        pytest.param("nowhere", id="no-workspace"),
    ],
)
def test_a_line_adds_its_workspaces_lessons_and_starts_no_host(
    no_model: None,
    tmp_path: Path,
    fake_host: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    """A served workspace's own lessons follow the answer, each by its state; with no Host or no
    workspace the line answers the same without them, and none is started."""
    lessons = [{"lesson": f"成本 {n}", "state": "verified", "about": []} for n in range(3)]
    earlier = {"experience_id": "e0"}  # as a Host of an earlier release tells it
    first = {"lesson": "Not yet.", "state": "unverified", "about": []}
    hits = [
        earlier,
        {"experience_id": "e2", "lessons": [first, first]},
        {"experience_id": "e1", "lessons": lessons},
    ]
    fake_host.answer = {"status": "OK", "hits": hits}
    if where == "stopped":

        def absent(*_: Any, **__: Any) -> None:
            raise LocalResearchClientError("local_client.service_not_running")

        monkeypatch.setattr(client, "LocalResearchClient", absent)
    named = () if where == "nowhere" else ("--workspace", str(tmp_path))
    assert _line("what did we learn about costs", *named) == 0
    printed = capsys.readouterr().out
    answer = json.loads(printed)
    assert len(printed.encode()) <= lookup.ANSWER_BYTES
    assert answer["outcome"] == "OK" and answer["data"]["found"]
    told = [{"lesson": f"成本 {n}", "state": "verified", "experience": "e1"} for n in (0, 1)]
    kept = told if where == "served" else None
    assert answer["data"].get("learned_here") == kept


@pytest.mark.proves("local_application.a_lookup_adds_what_the_workspace_learned")
def test_a_printed_line_fills_its_room_and_never_passes_it(
    no_model: None, tmp_path: Path, fake_host: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """The longest lesson that is still told fills the line to exactly its room, counted with the
    longest elapsed time and the longest end of a line."""

    def line(size: int) -> tuple[bool, int]:
        lesson = {"lesson": "x" * size, "state": "verified"}
        fake_host.answer = {"hits": [{"experience_id": "e1", "lessons": [lesson]}]}
        assert _line("what did we learn about costs", "--workspace", str(tmp_path)) == 0
        printed = capsys.readouterr().out.rstrip("\n")
        took = json.loads(printed)["timing"]["elapsed_seconds"]
        longest = printed.replace(f'"elapsed_seconds": {took}', '"elapsed_seconds": 99999.999')
        return "learned_here" in json.loads(printed)["data"], len(f"{longest}\r\n".encode())

    told, left = 1, lookup.ANSWER_BYTES
    while left - told > 1:
        middle = (told + left) // 2
        told, left = (middle, left) if line(middle)[0] else (told, middle)
    assert line(told) == (True, lookup.ANSWER_BYTES)
    assert line(left)[1] <= lookup.ANSWER_BYTES


class _Reached(BaseException):
    """The line's request was whole: its Host would have it now."""


@pytest.mark.proves("local_application.no_command_asks_for_more_than_lookup_names")
def test_no_command_asks_for_more_than_its_answer_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each command's line, given exactly the inputs its answer names, reaches its Host or stops
    for another reason than an input; a command that asks for one more is named."""

    def reached(*_: Any, **__: Any) -> None:
        raise _Reached

    class Host:
        workspace, goal, timeout, workspace_purpose = tmp_path, None, 1.0, None

        def __init__(self, *_: Any, **__: Any) -> None: ...

        def __getattr__(self, _name: str) -> Any:
            return reached

    monkeypatch.setattr(client, "LocalResearchClient", Host)
    monkeypatch.setattr(example_host, "open_example", reached)  # it would stay open, in a browser
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(UUID(int=1)))
    monkeypatch.chdir(tmp_path)
    document = tmp_path / "document.json"
    document.write_text('{"operation": "STATUS"}', encoding="utf-8")
    offered = tmp_path / "answer.json"
    offered.write_text('{"next_requests": {"status": {"operation": "TASKS"}}}', encoding="utf-8")
    table = command_table()
    options = {flag(name): kinds for name, kinds in table["types"].items()}
    given = {
        "--action": "status",
        "--file": str(document),
        "--from": str(offered),
        "--dir": str(tmp_path / "new"),
        "--output": str(tmp_path / "output.json"),
        "--save-declaration": str(tmp_path / "declaration.yaml"),
        "--date": "2026-10-09",
        "<command>": "task show",
        "<name>": "my_idea",
    }
    values = {"array": "[]", "boolean": "true", "integer": "2", "number": "2", "object": "{}"}

    def value(need: str) -> str:
        kind = next((one for one in options.get(need, ()) if one in values), "")
        return given.get(need) or values.get(kind) or str(UUID(int=1))

    asked = {}
    for name, row in lookup.commands(cli.needs).items():
        ways = [need.split(" or ") for need in row["needs"]]
        for way in range(max((len(one) for one in ways), default=1)):
            line = name.split()
            for one in ways:
                for need in one[min(way, len(one) - 1)].split():
                    line += value(need).split() if need[0] == "<" else [need, value(need)]
            with suppress(_Reached, SystemExit):
                cli.main(["--workspace", str(tmp_path), *line], serve=lambda _line: 0)
            printed = capsys.readouterr().out.strip()
            answer = json.loads(printed.splitlines()[-1]) if printed else {}
            if answer.get("outcome") == "INVALID_INPUT":
                asked[name] = (
                    answer["failure_code"],
                    answer.get("usage_error", {}).get("observed"),
                )
    # Two read what their input names, a model this folder has none of; no other stops at its input.
    assert asked.keys() == {"model check", "model scaffold"}, asked
