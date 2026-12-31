# 升级工作区

升级到新版本，继续使用原来的工作区、数据和每日更新。0.2.13 及更新版本的工作区可以直接打开，已有结果不会重新计算。先请智能体备份：

```text
我要升级 AlphaLattice。先备份工作区，再告诉我工作区和数据文件夹的完整路径。
```

回答应包括三项：备份已完成、工作区的绝对路径、数据根目录的绝对路径。记下两个路径，升级后要用它们打开原来的工作区。

## 升级之前 {#before-you-upgrade}

1. 备份工作区，并确认新备份出现在列表里：

    ```powershell
    alphalattice --workspace "<existing-workspace-path>" backup run --keep 7
    alphalattice --workspace "<existing-workspace-path>" backup list
    ```

2. 把智能体项目中的 `.alphalattice/user/` 文件夹复制到安装目录以外。其中是你的经验、更正和对指南的补充，新版本不会覆盖它。
3. 用**旧版本**的启动命令停止服务，把 `serve` 及其后面的选项换成 `host stop`。正在运行的任务会停在安全的位置，已完成的部分保留。看到工作区已释放后，再安装新版本。

## 安装新版本 {#release-wheel}

| 原来的安装方式 | 怎样升级 |
| --- | --- |
| 从 PyPI 启动 | 从[安装说明](https://alphalattice.dev/docs/guide/handbook/install/)复制新版本的启动命令，把其中的数据文件夹和工作区换成记下的绝对路径 |
| 源码 | 在源码目录运行 `git pull`，再按[英文说明](https://alphalattice.dev/docs/guide/handbook/upgrading/#source-checkout)同步依赖 |
| `uv tool install` | 下载新版本的 wheel，按[英文说明](https://alphalattice.dev/docs/guide/handbook/upgrading/#release-wheel)用 `--force` 重新安装 |

路径必须写绝对路径。写相对路径时，换一个目录启动就会打开另一个工作区。路径中有空格时加引号。

不同版本的工作区这样处理：

| 工作区版本 | 处理方式 |
| --- | --- |
| 0.2.13 或更新 | 直接用新版本打开 |
| 0.2.10 至 0.2.12 | [先升级到 0.2.13](https://alphalattice.dev/docs/guide/handbook/upgrading/#upgrade-from-0212)，再升级到新版本 |
| 0.2.10 之前 | 新版本不能打开。旧工作区仍用原版本，新研究另建文件夹 |

## 打开原来的工作区 {#continue-your-daily-update}

用记下的路径启动服务：

```powershell
alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
```

打开终端显示的工作台链接，在原来的智能体项目里照常提出请求：

```text
给我下一个交易日的持仓，要复核过的。
```

首次每日更新可能需要重新生成一次中间数据，用时比平常长，请等它完成。之后的更新会重复使用这些数据。原来的研究、报告和目标都在**研究记录**里。

要确认升级成功，看三处：

- **设置**中显示的是新版本号。
- **策略**页仍列出原来运行的策略。
- **数据**页的行情日期在更新后前进到最近的交易日。

## 升级被拒绝时 {#refused}

先看回答中的原因，再运行它给出的下一步。常见的有：

| 代码 | 怎样处理 |
| --- | --- |
| `data_layer.schema_mismatch` | 数据文件夹来自 0.2.10 之前。用原版本打开，新版本另建数据文件夹 |
| `research_workspace.manifest_before_blake3` | 工作区来自 0.2.10 之前，处理方式相同 |
| `research_workspace.data_root_conflict` | 指定的数据文件夹与工作区记录的不同。去掉 `--data-root`，并取消环境变量 `ALPHALATTICE_DATA_ROOT`，再试 |
| `data_layer.host_running` | 旧版本的服务还没有停止。先停止它 |

问题仍未解决时，生成一份报告：

```powershell
alphalattice --workspace "<workspace>" problem report --output "<workspace>/output/<session>/report.json"
```

报告已去除敏感内容，发送前仍请通读一遍，再到 [GitHub](https://github.com/xinglin-li/alphalattice/issues) 提交，附上运行的命令、预期结果和拒绝原因。智能体代为提交前，会先征得你的同意。各版本的变化见[发布记录](release-notes.md)。
