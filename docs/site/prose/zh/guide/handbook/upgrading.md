# 升级工作区

升级到新版本时，原来的工作区、数据和每日更新都保留。0.2.13 及更新版本的工作区，用 0.3.3 可以直接打开，首次每日更新可能需要一次性重建中间数据。更早的版本要逐版升级，见[各版本的升级路径](#upgrade-paths)。

## 从 0.3.x 升级到 0.3.3：三步 {#upgrade-to-033}

适用于 0.3.2、0.3.1、0.3.0、0.2.16、0.2.15.2、0.2.15.1、0.2.15、0.2.14 和 0.2.13 的工作区。

1. **备份，并记下两个绝对路径。** 备份智能体项目中的 `.alphalattice/user/` 文件夹，并记下数据根目录和工作区的绝对路径。也可以请智能体代你备份：

    ```text
    我要升级 AlphaLattice。先备份工作区，再告诉我工作区和数据文件夹的完整路径。
    ```

    回答应包括三项：备份已完成、工作区的绝对路径、数据根目录的绝对路径。

    在命令行备份时，运行下面两条命令，并确认新备份出现在列表里：

    ```powershell
    alphalattice --workspace "<existing-workspace-path>" backup run --keep 7
    alphalattice --workspace "<existing-workspace-path>" backup list
    ```

2. **用旧版本停止服务。** 沿用旧版本的启动器和记下的绝对路径，把 `serve` 及其后面的选项换成 `host stop`。独立安装的 wheel 要保留旧版本的 `uvx` 前缀，包括它的 wheel、依赖和覆盖配置。等服务释放了工作区，再替换安装。细节见[升级之前](#before-you-upgrade)。

3. **安装 0.3.3，并用记下的路径启动。**
    - Wheel：复制 [0.3.3 的启动命令](install.md#start-alphalattice-033)，按你的终端替换下面的路径，然后整行运行。
        - PowerShell 中，把 `Join-Path $PWD.Path 'alphalattice-data'` 换成加引号的数据根目录绝对路径。
        - Bash 中，把 `"$PWD/alphalattice-data"` 换成加引号的数据根目录路径。
        - 两种终端中，都把 `./alphalattice-workspace` 换成加引号的工作区绝对路径。
    - 源码检出：见[源码检出](#source-checkout)，更新到 0.3.3，然后用更新后的检出的启动器，在同一数据根目录和工作区上启动。

后面的命令保留这一行的启动器前缀。接着见[打开原来的工作区](#continue-your-daily-update)。

## 各版本的升级路径 {#upgrade-paths}

下表每一行的步骤都与上面的三步相同，只是安装的版本和启动命令不同。两行的步骤不同，已在说明中注明。

| 原版本 | 升级到 | 启动命令 | 说明 |
| --- | --- | --- | --- |
| <a id="upgrade-from-032"></a>0.3.2 | 0.3.3 | [0.3.3 的启动命令](install.md#start-alphalattice-033) | 即上面的三步。0.3.1、0.3.0、0.2.16、0.2.15.2、0.2.15.1、0.2.15、0.2.14 和 0.2.13 的数据根目录和工作区也用它原地打开 |
| <a id="upgrade-from-031"></a>0.3.1 | 0.3.2 | [0.3.2 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.3.2/docs/public-source/install.md#start-alphalattice-032) | 同样适用于 0.3.0 至 0.2.13 的工作区 |
| <a id="upgrade-from-030"></a>0.3.0 | 0.3.1 | [0.3.1 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.3.1/docs/public-source/install.md#start-alphalattice-031) | 同样适用于 0.2.16 至 0.2.13 的工作区 |
| <a id="upgrade-from-0216"></a>0.2.16 | 0.3.0 | [0.3.0 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.3.0/docs/public-source/install.md#start-alphalattice-030) | 同样适用于 0.2.15.2 至 0.2.13 的工作区 |
| <a id="upgrade-from-02152"></a>0.2.15.2 | 0.2.16 | [0.2.16 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.16/docs/public-source/install.md#start-alphalattice-0216) | 同样适用于 0.2.15.1 至 0.2.13 的工作区 |
| <a id="upgrade-from-02151"></a>0.2.15.1 | 0.2.15.2 | [0.2.15.2 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.15.2/docs/public-source/install.md#start-alphalattice-02152) | 同样适用于 0.2.15、0.2.14 和 0.2.13 的工作区 |
| <a id="upgrade-from-0215"></a>0.2.15 | 0.2.15.1 | [0.2.15.1 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.15.1/docs/public-source/install.md#start-alphalattice-02151) | 同样适用于 0.2.14 和 0.2.13 的工作区 |
| <a id="upgrade-from-0214"></a>0.2.14 | 0.2.15 | [0.2.15 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.15/docs/public-source/install.md#start-alphalattice-0215) | 同样适用于 0.2.13 的工作区 |
| <a id="upgrade-from-0213"></a>0.2.13 | 0.2.14 | [0.2.14 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.14/docs/public-source/install.md#start-alphalattice-0214) | 同样适用于 0.2.12 的工作区 |
| <a id="upgrade-from-0212"></a>0.2.12 | 0.2.13 | [0.2.13 的启动命令](https://github.com/xinglin-li/alphalattice/blob/v0.2.13/docs/public-source/install.md#start-alphalattice-0213) | 同样适用于 0.2.11 的工作区 |
| <a id="upgrade-from-0211"></a>0.2.11 | 0.2.12 | [0.2.12 发布版](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.12) | **步骤不同**，见[0.2.10 和 0.2.11 的步骤](#old-release-steps)。同样适用于 0.2.10 的工作区 |
| <a id="upgrade-from-0210"></a>0.2.10 | 0.2.11 | [0.2.11 发布版](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.11) | **步骤不同**，见[0.2.10 和 0.2.11 的步骤](#old-release-steps)。0.2.11 原地打开 0.2.10 的数据根目录和工作区，不移动任何数据 |

源码检出的用户，每一行都先按[源码检出](#source-checkout)更新到该行的「升级到」版本，再用更新后的检出的启动器启动。

0.2.16 及之后的版本，升级时现有工作区沿用它当初的方法，所以下一次每日更新照常运行。升级后的第一次每日更新可能需要一次性重建中间数据。

## 0.2.10 和 0.2.11 的步骤 {#old-release-steps}

这两行用发布版的 wheel，而不是上面的三步。

1. 备份智能体项目的 `.alphalattice/user/` 文件夹，并记下工作区的绝对路径。
2. 用 `alphalattice host stop` 停止现有的服务，并等它释放工作区。
3. 用 Python 3.14 安装「升级到」列中版本的发布版 wheel。保留原来的 `ALPHALATTICE_DATA_ROOT` 或 `--data-root`，并在同一工作区上启动服务：

    ```powershell
    alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
    ```

## 升级之前 {#before-you-upgrade}

1. **备份要放在安装目录之外。** `.alphalattice/user/` 里是你的经验、更正和对指南的补充，新版本不会覆盖它。
2. **路径必须是绝对路径。** 相对路径在你更换安装目录后，可能指向另一个文件夹。
3. **服务会给任务留出关闭时间。** 服务会给任务 30 秒时间到达安全的位置，已完成的部分保留。停止过程中，服务的回复会列出仍在收尾的任务。关闭时间用完后会发生什么，见 [CLI](cli.md#background-host-residency)。等服务释放了工作区，再替换安装。

## 安装 wheel {#release-wheel}

把新版本的 wheel 下载到单独的安装目录。`<version>` 换成它的版本号。`--python` 设为该 wheel 声明的系列：0.3.3 为 3.14。依赖和解析器覆盖配置从同一个 wheel 中提取。下面的命令用 `--force` 覆盖现有的工具安装。

```powershell
python -c "from zipfile import ZipFile; from pathlib import Path; wheel = ZipFile('alphalattice-<version>-py3-none-any.whl'); Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-requirements.txt')); Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-overrides.txt'))"
uv tool install --force --compile-bytecode --python 3.14 ./alphalattice-<version>-py3-none-any.whl --with-requirements alphalattice-runtime-requirements.txt --constraints alphalattice-runtime-requirements.txt --overrides alphalattice-runtime-overrides.txt
```

要在 wheel 与源码检出之间切换，先运行 `uv tool uninstall alphalattice`。然后在现有的智能体项目中，按[开始使用](getting-started.md#release-wheel)中的 `doctor` 检查和配置步骤操作，再沿用下文的工作区继续。

## 源码检出 {#source-checkout}

在原有检出的根目录中，获取新源码：

```powershell
git pull
```

要使用某个特定版本，用 `git checkout <release-tag>` 切换到它已发布的标签。然后按[源码检出的首次运行](getting-started.md#first-run-from-a-source-checkout)中第 4 步之前的锁定同步、`doctor` 和配置步骤操作。之后沿用下文保存的工作区继续。

## 打开原来的工作区 {#continue-your-daily-update}

用记下的路径启动服务：

```powershell
alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
```

如果启动时要求你本人在一个终端中操作，就在那个终端中运行回答给出的命令一次，然后告诉智能体继续。这与原来工作区中的常开网络访问授权是两回事。

打开服务打印的工作台链接，可以在编程应用内置的浏览器中打开。在原来的智能体项目里照常提出请求：

```text
给我下一个交易日的持仓，要复核过的。
```

首次每日更新可能需要一次性重新生成中间数据，请等它完成。之后的更新会复用这些数据。原来的研究、报告和目标都保留在原来的工作区中。

升级成功后，看三处：

- **设置**中显示的是新版本号。
- **策略**页仍列出原来运行的策略。
- **数据**页的行情日期在更新后前进到最近的交易日。

## 从 0.2.10 起使用新数据 {#start-with-fresh-data-on-0210}

从 0.2.10 开始，AlphaLattice 只打开 BLAKE3 格式的数据。0.2.10 之前的版本不能原地升级。要从 0.2.10 之前的版本使用 0.3.3，请把原来的数据根目录、工作区和备份与原版本一起保留，用于读取和恢复。

1. 备份项目的 `.alphalattice/user/`，并记下原来的工作区和数据根目录的路径。如果要替换正在运行的安装，请用它现有的启动器和这些路径运行 `host stop`，并等它释放工作区。
2. 选择一个全新的数据根目录和一个新的工作区。
    - Wheel：从[安装并启动](install.md#start-alphalattice-033)中复制你所用终端的 0.3.3 启动命令。如果命令中默认的一对路径是全新的，直接运行。否则，在同一条命令中用两个全新的绝对路径替换它们，替换方法见[从 0.3.x 升级到 0.3.3](#upgrade-to-033)。运行一次该命令，并保留其前缀供后续命令使用。
    - 源码检出：按[源码检出的启动步骤](getting-started.md#first-run-from-a-source-checkout)，用全新的数据根目录和新工作区操作。
3. 在新工作区中开始首次使用。

0.2.10 之前的数据根目录会被拒绝，报错为 `data_layer.schema_mismatch`；之前的工作区报 `research_workspace.manifest_before_blake3`；之前的备份报 `workspace_backup.generation_before_blake3`。这些存储要用原版本打开。要在 0.2.10 或更新版本上开始研究，请使用全新的数据根目录和工作区。

## 0.2.9 及之前版本内的升级 {#upgrading-within-releases-through-029}

从 0.2.0 或更新版本升级到 0.2.9，使用以下步骤。继续使用原来的智能体项目和研究工作区。安装要求和设置修复见[开始使用](getting-started.md)与[命令行操作](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md)。

- 0.2.8 之前的工作区，其数据会在它第一次于 0.2.8 或更新版本上启动时移动一次，见 [0.2.8 的数据迁移](#the-028-data-move)。
- 0.2.8 升级到 0.2.9 不移动任何数据：0.2.9 直接使用 0.2.8 的数据根目录。
- 最后由 0.2.7 之前的版本打开过的工作区，仍保存着 0.2.7 已停用的数据表，会被拒绝，报错为 `feature_storage.workspace_before_0_2_7`。先用 0.2.7 打开它，再升级。

## 0.2.8 的数据迁移 {#the-028-data-move}

0.2.8 的服务启动时，会按顺序执行升级程序。迁移一个数据族之前，它要求机器数据根目录和每个待升级的工作区都有经过验证的备份。每个数据族切换到新存储之前，都会比较新旧读取结果。旧数据会保留。

备份验证会读取已保存的机器日志链、目录的完整文件集及其封存的文件字节，并检查每个工作区的版本及其保留的对象。只有清单文件不足以允许升级。第一个数据族开始前，机器备份必须与当前的日志末端一致，每个工作区版本也必须与它当前保持的状态一致。过旧的有效备份会被拒绝，第一次启动前请新建备份。

启动记录保留这些准确的备份版本。恢复时，会验证它们的封印，并沿用升级前的授权，即使某个数据族已经改动了存储也是如此。启动记录不会替换为更新的备份，也不要求已部分迁移的存储仍与升级前的副本相同。升级完成前，请保留记录中的备份版本。

中断的启动会从第一个未完成的数据族继续。比较失败时，服务会点名该数据族；服务不会提供部分完成的升级。下次启动前，先修复被点名的问题。已完成的数据族不会在下次启动时再次迁移。

迁移程序依次迁移下列数据族：

1. 行情数据
2. 执行结果
3. 策略实验车道
4. Alpha 数组
5. 受保护的检验
6. 风险协方差
7. 行业结果
8. 组合基准
9. 组合结果
10. 面板收盘数据
11. 研究输入
12. 机器备份中的研究输入副本

## 命令被拒绝时 {#if-a-command-refuses}

先读命令的说明，按它给出的下一步操作。问题仍未解决时，在工作区中选一个新的输出文件夹，生成报告：

```powershell
alphalattice problem report --output "<workspace>/output/<session>/report.json"
```

分享前请通读整份报告。然后[在 GitHub 上提交问题](https://github.com/xinglin-li/alphalattice/issues)，写明运行的命令、预期结果和拒绝信息，并附上已审阅的报告。智能体在提交前会先征得你的同意；命令本身只把报告写入文件。报告的内容和提交方式见[命令行操作中的报告问题](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md#report-a-problem)。

### 升级被拒绝时 {#refused}

先看回答中的原因，再运行它给出的下一步。常见的拒绝如下：

| 代码 | 怎样处理 |
| --- | --- |
| `data_layer.schema_mismatch` | 数据文件夹来自 0.2.10 之前。用原版本打开，新版本另建数据文件夹。早期版本打开已由新版本升级过的数据文件夹时，也会出现这个代码：请改用新版本，或恢复升级时写入的备份 |
| `research_workspace.manifest_before_blake3` | 工作区来自 0.2.10 之前，处理方式相同 |
| `workspace_backup.generation_before_blake3` | 备份来自 0.2.10 之前。用原版本读取或恢复它，新版本使用新的备份 |
| `feature_storage.workspace_before_0_2_7` | 工作区最后由 0.2.7 之前的版本打开。先用 0.2.7 打开一次，再升级 |
| `research_workspace.data_root_conflict` | 指定的数据文件夹与工作区记录的不同。去掉 `--data-root`，并取消环境变量 `ALPHALATTICE_DATA_ROOT`，再试 |
| `data_layer.host_running` | 旧版本的服务还没有停止。先停止它 |

各版本的变化见[发布记录](release-notes.md)。
