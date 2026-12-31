# 使用命令行

智能体用命令行操作 AlphaLattice，你也可以自己运行同样的命令。不知道用哪条命令时，直接写出想做的事：

```powershell
alphalattice lookup "这组持仓一天最多可能亏多少"
```

回答最多列出三项，最接近的在前。这个问题得到的是：

> `alphalattice portfolio risk`：使用组合更新的任务 ID 查看对应日期的组合风险。
>
> 单日风险价值（95% VaR）：这个数字的含义、算法、适用条件，以及由哪条命令给出。

在对话里也可以这样问：

```text
哪条命令能看这组持仓的风险？直接帮我运行。
```

`lookup` 支持中英文，也可以输入拒绝代码来查解决办法。它不需要启动服务，不改动任何内容，也不向外发送。

## 指定工作区 {#workspace}

命令的格式是 `alphalattice <object> <action>`。智能体在会话中首次操作工作区后，之后的命令可以省略工作区。自己在终端运行时，每条命令都要加上 `--workspace`，放在最前或最后都可以：

```powershell
alphalattice --workspace "<dir>" workspace show
alphalattice analyze look NVDA --help
```

没有写明时，命令会被拒绝，代码是 `local_client.workspace_unbound`。本页其余的例子省略了这个选项。

`--help` 列出一条命令的全部选项。`--lang zh` 让说明文字以中文显示，代码和字段名不变。

需要服务的命令会自动启动服务。后台服务没有任务且空闲 15 分钟后停止，下次使用时再启动。要一直保留，用 `alphalattice serve --detach --resident`；要立即停止，用 `alphalattice host stop`。

## 看懂回答 {#answers-and-refusals}

每个回答都是一段 JSON。先看 `outcome`，再看 `detail` 和 `next_action`：

| `outcome`（退出码） | 接下来 |
| --- | --- |
| `OK`（0） | 读取 `data` 中的结果 |
| `INVALID_INPUT`（1） | 按说明更正选项或文件 |
| `REFUSED`（2） | 看原因，运行回答给出的命令，或由你作出决定 |
| `PENDING`（3） | 任务仍在进行，或在等待决定 |
| `NO_HOST`（4） | 服务没有应答。用回答给出的命令启动后重试 |
| `NO_ANSWER`（5） | 服务仍在运行，只是没有及时回答。运行 `next_command`，它会继续同一项工作 |

后台任务会先返回任务 ID。加 `--wait` 等到任务结束，`--max-wait` 限定等待的秒数；等待超时后，任务仍会继续：

```powershell
alphalattice task show <id> --wait --max-wait 540
```

等待超时后不要重新提交，用同一个 ID 继续查看。

## 保存结果，稍后继续 {#saved-answers-and-live-continuations}

`--output` 保存完整的回答。屏幕上的内容可能有省略，保存的文件没有：

```powershell
alphalattice analyze compare JPM BAC --since 2023-12-22 --output "compare.json"
alphalattice answer show --file "compare.json" --list-sections
alphalattice answer show --file "compare.json" --section sentence
```

`answer show` 只读取文件，不重新计算，也不需要启动服务，回答标为 `HISTORICAL_SAVED_ANSWER_NOT_REVERIFIED`。需要最新结果时，用 `--from` 按原来的条件重新查询：

```powershell
alphalattice analyze compare --from "compare.json"
```

## 设置上限 {#limits}

对所有运行中的策略设置上限，只需说一次，例如「单只股票不要超过 10%」。对应的命令是：

```powershell
alphalattice strategy set-limit --largest-name 0.1
alphalattice strategy limits
```

| 选项 | 限制 |
| --- | --- |
| `--largest-name` | 单只股票的最高占比 |
| `--largest-sector` | 单个行业的最高占比 |
| `--traded-a-day` | 单日增持和减持的上限 |
| `--deepest-fall` | 自最高值起的最大回撤。超过后策略只减持，直到你用 `--open-again` 允许恢复 |

上限从下一次计划起生效，按每个策略自身组合的比例计算。已超出的持仓不会因此减持，只是不再增持。首次设置、放宽或取消上限都需要你确认，收紧不需要。

`alphalattice strategy watch` 比较运行中的策略与自身历史：`USUAL` 表示没有异常，`BELOW_ITS_HISTORY` 表示持续低于历史范围并给出开始日期，`TOO_FEW_DAYS` 表示计入的交易日少于 20 天。

## 联网权限 {#network}

```powershell
alphalattice network show
alphalattice network set --enabled false
```

第一条显示当前能否联网、由谁决定。第二条立即关闭，此前随同意而开启的每日更新也会一并关闭。重新允许联网后，每日更新要另行开启。

## 在浏览器中继续 {#open-the-workbench}

```powershell
alphalattice workbench link
```

打开回答中的 `workbench.launch_url`。每个链接只能打开一次，再次运行可得到新链接。命令创建的任务和发布的结果都会显示在工作台中。只想看看工作台的样子，运行 `alphalattice demo`，它不需要工作区，也不联网。

常用命令按用途列在[命令参考](commands.md)中。在对话中使用时，见[和研究智能体协作](agents.md)。
