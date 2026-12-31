# 开始使用

新建一个空文件夹，在你的智能体应用中打开，[装好 AlphaLattice](install.md)，然后直接说你想知道什么。本页从第一个问题讲到第一份持仓，最后是工程师从源码运行时需要的内容。

想让智能体代你安装，把仓库链接和一句要求发给它即可。它按 [AI 智能体说明](https://github.com/xinglin-li/alphalattice/blob/main/README.md#for-ai-agents)配置好文件夹，请你新开一个会话，再把要求发一遍。Claude Code 插件在同一会话中继续。

## 先问一个问题 {#ask-a-question-first}

<a id="first-question"></a>

直接问某家公司、某只基金或某个指数，写名称或代码都可以：

```text
Rocket Lab 今年表现怎么样？
```

AlphaLattice 会建好工作区，询问一次能否联网，取来行情，然后回答。不用先选股票池。行业对比、排名和策略需要一份名单，这时回答会说明原因，并指出首次使用的方法，之后在同一文件夹里随时可以开始。

## 第一份持仓 {#first-preparation}

需要某一天的研究持仓时，说出日期：

```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

1. 智能体准备纳斯达克 100 的数据，运行一个很短的策略文件。这个文件你可以打开、提问或修改。想用约 500 家公司和两个训练好的模型，就说要标普 500。
2. 得出当天的持仓后，对照各公司的 SEC 公告复核，召开投委会，写出报告。
3. 你读报告时，更早几年的行情会自动补齐，策略随后在这些年份上接受检验，每一天只使用当时的指数成分股。结果显示在**策略**页，并列出缺少行情的公司。这一步不需要你提出，想停止时在页面上结束它的任务。

### 它只问你一个问题 {#the-one-question-it-asks}

首次使用会问：以后每个交易日是否自动更新。它不等你回答，会先继续工作。同意后，以下事项都得到允许，直到你说停止：

- 按默认额度下载行情和 SEC 公告：每家公司最多 3 份公告，合计 600 份、3 GB；
- 最多三个助手智能体阅读公告，用量计入你自己的账号。应用不能启动助手时，问题里会写明由同一个智能体阅读；
- 首次使用结束后，对正在运行的策略每日更新；
- 指数成分变动：连续两个交易日读到同一项变动、其间没有读到别的变动时，更新会采用它。报告写明新进和退出的公司，下一个交易日的报告写明因此退出的持仓。

遇到异常变动仍会先问你，例如一次有很多家公司变动，或某家公司只是更换了代码。其中任何一项都可以随时要求修改。

### 智能体能代你做什么 {#what-your-agent-may-do-for-you}

你说的第一句话就是这次的目标，不会被改写。之后 24 小时内，智能体代你完成准备并启动策略，每做一件事都会告诉你。首次使用完成、放弃或到期后，这项委托随之结束。每日更新的授权不受影响，直到你收回。哪些事[只能由你决定](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides)，见[智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md)。

## 之后的每个交易日 {#each-trading-day}

<a id="daily"></a>

开启每日更新后，只要 AlphaLattice 在运行，每个交易日都会更新行情和研究持仓。更新本身不做复核。需要复核过的报告时，在同一文件夹里新开一个会话：

```text
给我下一个交易日的持仓，要复核过的。
```

它会更新数据、复核当天的持仓，并按你的投委会设置执行。没有需要你决定的事项时，不再提问。

更新在美股收盘两小时后开始，通常是纽约时间 18:00。电脑当时在休眠，唤醒后就会开始更新。电脑当时已关机，则要先让 AlphaLattice 重新运行，因为它不会随电脑启动。对智能体说「把我的持仓更新到最新」即可，一次更新会按顺序补上错过的每个交易日。

在对应交易日开盘前完成的持仓算作及时。晚于开盘的仍会保留，并标为不及时；AlphaLattice 判断[策略启用后的表现](cli.md#see-whether-it-still-does-as-its-history-did)时，不计入这些日子。

首次使用自带一轮投委会。之后的日期默认给出组合经理的意见，你可以随时要求某一天或每一天召开投委会。

想停止运行中的持仓，或[换用另一个策略](cli.md#put-another-strategy-to-work)，告诉智能体即可。**设置**中的**每日更新**可以关闭自动更新。工作台中的**停止**用来结束一个目标，正在运行的任务需要另外取消。

## 检验一个策略想法 {#try-a-strategy-idea}

<a id="first-study"></a>

```text
买入过去一年涨幅最大的股票，能不能跑赢等权持有？试八个版本，每次只改一处。
```

智能体写出各个版本并逐个检验。看收益时，要同时看结论、试过几个版本、检验了哪些日期，见[怎样阅读结果](../strategy-lead.md)。

- `strategy judge` 加上 `--vary`，从一个文件生成并检验一组版本。检验已有的几个文件时，把它们一起写上，不加 `--vary`。
- 文件中的 `universe` 指定股票池，可选范围是工作区能读取的名单。
- 已有一张给股票排好名次的表格时，用 `strategy new my-idea --from-table ranked --score score` 直接生成策略。
- `strategy limits` 显示你设定的上限。告诉智能体要限制什么，需要你决定时它会来问你。

在**评估**页，可以采纳已完成的结果、要求重做或弃用。详细做法见[编写自己的策略](extending.md#a-strategy-of-your-own)。

## 先看示例 {#look-before-you-begin}

<a id="look-first"></a>

- **示例工作区：** 运行 `alphalattice demo`，在浏览器中打开一个已经完成的工作区，里面有一个策略、它几天内的持仓、复核结果，以及一项研究试过的全部版本。它不下载数据，不运行智能体，内容也不能修改。
- **五分钟试用：** 对智能体说「带我试用五分钟」。首次约下载 150 MB：纳斯达克 100 的行情、其中八家公司的 SEC 公告，以及两个用于检索公告的小模型。这些内容都留在本机，试用结束后联网权限随之关闭。智能体按过去一年的收益（不含最近一个月）给纳斯达克 100 排名，复核前八家并给出一份示例报告。这份报告只作演示，不是可以持有的仓位。

## 中断或被拒绝时 {#when-it-stops-or-refuses}

<a id="continue"></a>

每个回答都会写明下一步。被拒绝时，回答会说明缺少什么：数据、授权，还是需要你作决定。先看原因，再运行它给出的命令。

- 首次使用中途出错时，智能体在同一工作区按给出的步骤继续，已完成的部分会保留。
- 行情提供方要求等待时，已取到的股票和名单会保留，之后从那里继续。
- 服务（Host）在接受任务后停止时，回答会说明怎样重新启动它，并读取原来的任务。

恢复方法见[管理数据与工作区](data-and-care.md)。

## 联网权限 {#network-access}

工作区默认不联网。设置 `ALPHALATTICE_NETWORK_DISABLED=1` 后，即使工作区允许联网，AlphaLattice 也保持离线。研究计算始终离线完成。只有当回答指出缺少的正是联网，并且你的同意涵盖它时，智能体才会联网。首次使用不会替换你自己的联网设置。准确的授权文字、每次访问的记录和停止方法，见[隐私](privacy.md#workspace-network-and-consent)。

## 各系统的准备 {#prerequisites-by-system}

0.3.3 的源码和 wheel 都需要 Python 3.14、uv 和浏览器，其中 Python 由 uv 自动下载。从源码运行时，还会用锁定版本的 Node 依赖构建工作台。

- **Windows：** 不用另装软件。
- **macOS：** 需要 Apple 芯片和 macOS 14 或更新版本，不用另装软件。Intel 芯片的 Mac 无法安装，因为检索用到的一个软件包没有对应的版本。模型使用 scikit-learn 自带的 OpenMP 运行库，装有 Homebrew 的 `libomp` 时使用后者。0.2.16 及更早的版本需要先运行 `brew install libomp`。
- **Linux：** 需要两个系统包：构建工作台的 Node 用到 libatomic1，训练和评分模型的 LightGBM 用到 libgomp1。运行 `sudo apt install libatomic1 libgomp1`，或安装你所用发行版的对应软件包。

这两个系统包不在版本锁定范围内。环境检查（同步依赖后运行 `uv run python -m alphalattice.interface.local_application.native_setup doctor`）会在 `system_libraries` 中列出缺少的软件包，智能体在安装前会问你一次。

已有 0.3.1、0.3.0、0.2.16、0.2.15.2、0.2.15.1、0.2.15、0.2.14 或 0.2.13 的工作区，[直接升级](upgrading.md#upgrade-from-031)即可，沿用原来的数据和工作区。0.2.10 之前的版本，需要[另建数据文件夹和工作区](upgrading.md#start-with-fresh-data-on-0210)。

## 从源码运行 {#first-run-from-a-source-checkout}

在源码根目录中使用 Windows PowerShell。智能体也按这些步骤操作，完整的安装和启动方法见[操作说明](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md)。

1. 先安装锁定版本的环境，再运行任何产品模块：

    ```powershell
    uv sync --locked --all-extras
    ```

2. 用这个环境的解释器检查还缺什么：

    ```powershell
    uv run python -m alphalattice.interface.local_application.native_setup doctor
    ```

    `host_readiness` 中每个缺少的项目都带有 `who_decides` 和修复方法，照做即可。已经具备的项目没有 `who_decides`，不需要处理。命令写在 `facts.commands` 中，构建工作台的命令写在 `facts.command` 中。源码环境常用的修复命令：

    ```powershell
    uv run python scripts/build_local_web_ui.py --product
    uv export --locked --all-extras --no-dev --no-emit-project --no-hashes --output-file .venv/alphalattice-runtime-requirements.txt
    uv run python -c "from pathlib import Path; from scripts.release.wheel_build import runtime_overrides; Path('.venv/alphalattice-runtime-overrides.txt').write_bytes(runtime_overrides().encode())"
    uv tool install --compile-bytecode --python 3.14 --editable . --with-requirements .venv/alphalattice-runtime-requirements.txt --constraints .venv/alphalattice-runtime-requirements.txt --overrides .venv/alphalattice-runtime-overrides.txt
    ```

    检索组件的离线安装，原样运行检查结果给出的命令。软件包缓存为空时，改用它给出的联网命令，并遵守其中写明的下载许可。安装后找不到命令时，智能体可以直接使用配置返回的绝对路径，不用重启终端；也可以运行 `uv tool update-shell`，再重启会话或终端。锁定范围以外的依赖，安装前需要你同意。

3. 在同一目录配置智能体项目：

    ```powershell
    uv run python -m alphalattice.interface.local_application.native_setup configure --host claude-code
    ```

    Codex 用 `--host codex`，省略这一项时默认也是 Codex。其他应用使用[智能体应用](agent-apps.md)中各自的文件名，或 `--host agent`，并在同一会话中继续。在 Claude Code 中，负责安装的智能体读取 `continue_here` 列出的文件后，在同一会话中继续。在 Codex 中需要在这个文件夹里新开会话，因为服务只在会话开始时启动。在没有智能体会话的终端里，检查时也要写上同样的 `--host`，否则默认按 Codex 检查。

4. 修复和配置完成后，再检查一次。首次使用之前，必需的项目都要齐全。与工作区有关的项目，在服务启动之前可能显示为不可用。可选的用户内容及其备份，不是研究的前提。

5. 选一个新的数据根目录，在新工作区上启动服务，并保留它打印的链接。运行命令的文件夹中，`alphalattice-data` 对 0.3.3 来说必须是新的：

    ```powershell
    $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'
    alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
    ```

    启动方式因应用而异：

    | 应用 | 怎样启动 |
    | --- | --- |
    | Claude Code 桌面版 | 智能体可以在应用的终端面板中启动。没有终端面板时，请在你自己的终端里运行一次回答给出的 `terminal_command`；回答含有 `terminal_environment` 时，先设置其中的环境变量。启动后告诉智能体继续 |
    | Windows 上的 Codex | 用 AlphaLattice 的 `serve_workspace` 工具，参数由回答给出。没有这个工具时，在该文件夹中新开会话，并在提示时信任文件夹 |
    | Windows 上在沙盒中运行命令的应用，例如 DeepSeek Harness | 启动会被拒绝，回答给出在沙盒之外运行的命令。在应用中批准它，或在你自己的终端里运行 |

    后台服务没有待处理的工作时，空闲 15 分钟后停止。要让它常驻，为这一次启动加上 `--resident`，或设置 `ALPHALATTICE_HOST_RESIDENT=1`，对以后的启动都有效。启动服务与联网授权是两件事。

    智能体怎样在应用中打开工作台，见[智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md)。服务已在运行时，执行 `alphalattice --workspace "workspaces/my-research" workbench link`，在应用的面板或浏览器中打开 `workbench.launch_url`。

6. 如果检查结果说项目还没有绑定会话，等服务就绪后，在要使用的智能体会话中，从该项目运行给出的绑定命令，数据根目录保持不变：

    ```powershell
    alphalattice --workspace "workspaces/my-research" session bind
    ```

7. 用你的原话和指定的日期开始首次使用：

    ```powershell
    alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "<your own words>" --date 2026-10-19
    ```

    已绑定的智能体会话会自动带上目标。没有智能体会话的终端，之后每一步都要写明工作区，并加上回答中的 `--goal <goal_id>`。同一句话、同一日期会沿用这个工作区已有的首次使用，按它给出的下一步继续。

### 从发布的 wheel 安装 {#release-wheel}

不需要源码。锁定依赖的安装方法见[操作说明](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md)。用已安装工具自己的解释器检查和配置，并指定你的智能体项目文件夹：

```powershell
$toolDir = uv tool dir
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" doctor --host claude-code
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" configure --host claude-code
```

macOS 和 Linux 上，解释器是 `bin/python`。Codex 在两条命令中都用 `--host codex`。配置后读取 `continue_here` 列出的文件，再检查一次。

然后在配置好的智能体项目中，用新的数据根目录和新的工作区启动服务。PowerShell：

```powershell
$env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'
alphalattice --workspace "./alphalattice-workspace" serve --no-browser
```

Bash：

```bash
export ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data"
alphalattice --workspace "./alphalattice-workspace" serve --no-browser
```

之后的命令沿用这个数据根目录。检查结果要求绑定会话时，在要使用的智能体会话中运行它给出的 `session bind` 命令，并写明这个工作区。首次使用和目标的规则与上文相同。

## 实测用时与 CPU 上限 {#measured-preparation-and-cpu-budget}

0.3.3 在纳斯达克 100 上实测，从开始到投委会报告：Claude Code 配合 Haiku 用时 9.6 分钟，Codex 配合 GPT-6 Luna 用时 17.0 分钟。完整表格见[发布记录](release-notes.md#033)。

可以限制 AlphaLattice 使用的处理器：

```powershell
alphalattice cpu-budget show
alphalattice cpu-budget set --cores 8
alphalattice cpu-budget set --cores auto
```

`show` 显示容量、负载和正在运行的工作。`auto` 使用工作开始时空闲的处理器；写一个正整数，则限制准备数据时使用的核心数，计算结果不变。能排队的任务数用 `--queue` 另外设置。共享数据目录使用的 DuckDB 连接池在服务启动时确定大小，修改后需要重启服务才对它生效。

接下来可以读[研究流程](research-flows.md)了解各种研究，读[使用命令行](cli.md)了解回答和后续步骤，读[第三方软件与数据](third-party-and-data.md)了解数据来源、模型及其条款。
