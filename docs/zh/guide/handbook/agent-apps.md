# 接入自己的智能体应用

AlphaLattice 在你已经在用的智能体应用中运行。每个应用对应一个文件，说明该应用如何工作。接入一个新应用，就是编写它的文件：无需 Python，也无需扩展任何名称列表。本页供要接入应用的人阅读，也供代其接入的智能体阅读。

如果某个智能体能读取 `AGENTS.md` 并运行 shell 命令，它不需要专门的文件也能工作：用 `--host agent` 设置文件夹即可。此后，从该文件夹发出的所有请求都属于 `ALPHALATTICE_AGENT_SESSION` 指明的那一个会话；文件中没有 `start_member` 时，这一个智能体会自己完成每位专员的工作。为应用编写专门的文件之后，该应用才拥有自己的会话、等待方式和辅助智能体。

这些文件位于文件夹 `src/alphalattice/control/product_host/plugins/agent_apps/`。最简单的文件只有七行。[Claude Code 的文件](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/claude-code.json)有 83 行，[Codex 的文件](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/codex.json)有 157 行，因为安装时还要写入它们的设置，并读取它们的 token 用量。

在[源码检出](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md#first-run-from-a-source-checkout)中编写新应用的文件。Codex、Claude Code、VS Code、Cursor、DeepSeek Harness 和 OpenCode 都已有各自的文件。任何能读取 `AGENTS.md` 并运行 shell 命令的智能体，都可以使用通用的 `--host agent`。

## 应用必须具备的能力

要让你的智能体添加你的应用，请打开源码检出，然后对它说：“请按 `docs/public-source/agent-apps.md` 把这个应用加入 AlphaLattice。”本页就是它所需的全部内容。

应用必须做到以下三点：

- 在你打开的文件夹中运行 shell 命令。
- 读取项目的 `AGENTS.md`，或被告知去读取。
- 在它运行的每条命令的一个环境变量中，写明该命令所属的会话。服务据此把一个会话的研究与另一个会话的研究区分开。

请在应用自己的文档或源码中查找这些内容，并保留链接。不要猜测名称。

## 文件的最简内容

把下面的内容保存为 `my-agent.json`，文件名即应用的 id：

```json
{
  "host_id": "my-agent",
  "title": "My Agent",
  "session_variable": "MY_AGENT_SESSION_ID",
  "configuration": ".my-agent/settings.json",
  "first_request": {"guidance": "unmeasured", "tools": "unmeasured"},
  "follow": "on My Agent, run this command in the foreground with --max-wait 90 and act on its printed answer; at its cap, run the continuation it prints"
}
```

| 字段 | 含义 |
|---|---|
| `host_id` | 应用的 id：以小写字母开头，之后为小写字母、数字和连字符。文件名与之相同。 |
| `title` | 应用的名称，即人所看到的名称。 |
| `session_variable` | 保存会话 id 的环境变量名。 |
| `configuration` | 项目内应用的设置文件。安装在该文件所在的文件夹中留下标记。对声明了 `setup`、`toml` 或 `server` 的应用，安装还会把它自己的条目写入该文件，并保留其他所有设置。 |
| `follow` | 应用如何等待长时间的工作，用一句话写明。智能体每次等待时都会读取它。写明命令在该应用中最长可运行的时间，并把 `--max-wait` 设为低于它的值。等待结束后，工作仍会继续。 |

文件中没有 `start_member` 时，这一个智能体会自己完成每位专员的工作。下文第 4 步是能看出整个过程的首次使用：从提问到经过复核的报告。

首次请求项记录智能体何时收到项目指南和工具。没有录制记录时，填入 `unmeasured`。

## 文件还能声明什么

应用不做的事，文件里就不写。每个字段只增加一项能力：

| 字段 | 何时添加 |
|---|---|
| `start_member` | 应用会启动辅助智能体。写入它自己的调用方式，用 `{role}` 代表辅助智能体的名称。这样，每位专员的工作就各有一个辅助智能体。 |
| `serve` | 它的 shell 会保留所运行的命令，因此以 `--detach` 启动的服务在那里会被拒绝，应用则可以保持自己的一条命令运行。用一句话说明方法：拒绝信息中的 `terminal_command` 就是该命令，去掉 `--detach` 即可。 |
| `roles`, `role_suffix`, `role_model`, `role_effort` | 应用从 `.claude/agents` 之外的文件夹读取辅助智能体的卡片，或读取的形式不同。 |
| `role_tools` | 应用对辅助智能体的工具有自己的名称，或从 `.claude/agents` 之外的文件夹读取 Markdown 卡片。为 `Read`、`Write`、`Edit`、`Grep`、`Glob` 和 `Bash` 各给出应用中的名称，每个一个名称；若没有差别，就沿用同一个名称。名称只能由字母、数字、`_`、`.`、`/` 和 `-` 组成。之后安装会把辅助智能体的卡片以这些名称写入 `roles`，形式为 Markdown。安装从不覆盖你自己的卡片。 |
| `role_form` 为 `permissions` | 应用把辅助智能体的工具读作权限行（`action`、`resource`、`effect`），以最后一条适用的行为准，并用 `mode: subagent` 识别辅助智能体。`role_tools` 中的名称即为这些行的 action。我们的权限行会拒绝卡片未列出的工具，包括每个 MCP 服务器的工具。若卡片指明了命令，则拒绝其他一切命令，并允许卡片指明的命令，即使你自己的规则拒绝它们也是如此。其余规则，例如智能体不得打开的文件夹或文件，仍由你自己的规则决定，对辅助智能体的判断与对任何其他智能体相同。 |
| `role_withheld` | 与上一项同用：列出应用给予智能体、但我们的卡片都未列出的其他工具，以它们的 action 表示，`*` 代表任意字母。应全部列出，使辅助智能体只拥有其卡片列出的工具，不多也不少。 |
| `role_model`, `role_effort` 设为 `null` | 应用不读取卡片中的这一行。其辅助智能体使用你所选的模型。 |
| `server` | 应用把 MCP 服务器保存在 `configuration` 指向的 JSON 文件中。`place` 写明通往其中服务器的名称路径，`entry` 写明条目中与 `command` 并列的内容。安装会添加我们的条目，程序及其参数放在同一列表中，并保留你的全部其他设置。若 `alphalattice` 之下已有其他条目，安装会指出它，并保持该设置文件不变。 |
| `skill`, `guide` | 应用从 `.agents/skills` 和 `AGENTS.md` 之外的位置读取其 Skill 或指南。 |
| `shell` | 它的命令在 PowerShell 中运行。默认为 `posix`。 |
| `continuation` | 辅助智能体的卡片只在会话启动时读取。这里写的是在该文件夹中开启新会话的命令。 |
| `home_variable`, `default_home`, `session_directory` | 应用把设置和会话记录保存在一个主目录中。这三项分别是：移动该目录的变量、它的常用名称，以及其中记录所在的文件夹。 |
| `local_settings` | 项目中另有一个仅属于本机的设置文件。 |
| [`patch`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/deepseek-harness.json) | 安装需要写入 Cordis 项目配置。DeepSeek Harness 使用 `cordis`，路径见首次请求项。 |
| `setup`, `toml` | 安装需要写入应用的设置文件。参照 Claude Code 的文件（JSON）或 Codex 的文件（TOML）。 |
| `provider`, `telemetry`, `usage_channel`, `producer_id`, `exporter_fields` | 应用通过 OpenTelemetry 导出其 token 用量，而你可能希望把它显示出来。 |
| `supports_wake`, `wake_transport`, `queue_reach`, `rollout` | 其他程序可以把一行内容放进正在运行的会话，因此服务可以在工作结束时唤醒该会话。 |

每个字段及其类型见 [`HostProfile`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/protocols/plugin_contract/agent_host.py)。

可选的 `behavior` 对象沿用 `agent.json` 的设置，只写需要改的项；没有声明的应用也使用这份通用设置。`display_message` 填消息目录中的编号，决定应用在工作台里显示的名称。应用引用的消息必须有中英文两种文本，且不带参数。

| `behavior` 的字段 | 作用 |
| --- | --- |
| `windows_server_start`、`windows_loopback_failure` | 在 Windows 上由应用的 MCP 服务器启动服务时的说明，以及回环连接失败时的拒绝说明 |
| `windows_shell_precedence` | 同时设置了多个会话变量时，指明哪一个是外层终端 |
| `mcp_client_prefixes`、`mcp_session_tools` | 识别 MCP 客户端报告的名称；启用带会话标记的 MCP 请求 |
| `native_answers`、`helper_sessions`、`track_session_requests` | 说明应用保留哪些会话记录。声明 `supports_wake` 时，须同时启用 `track_session_requests`：会话已经读过结果，就不再发送完成通知 |
| `streams_shell_output` | 命令结束之前，应用是否显示它的输出 |
| `workspace_binding` | 应用无法写入项目标记时，允许由工作区保存绑定 |
| `first_use_message`、`first_use_launch_message`、`background_notice`、`question_form` | 选用哪段中英文引导语，以及提问用简单选项还是带说明的选项 |
| `usage_notice_form`、`skip_unobserved_goal_usage` | 用量提示写在回答里还是诊断输出里；应用不提供的观察不予记录 |
| `cached_input_in_total`、`usage_request_events`、`usage_completion_events`、`producer_aliases` | 用量记录的计数方式，以及对旧名称的识别 |
| `noninteractive_mcp_hints` | 客户端无法在调用前询问时，工具使用的标注。服务仍会检查命令的权限 |

## 各应用的情况

先看各应用验证到哪一步。

| 应用 | 接入标识 | 验证范围 | 日期 |
| --- | --- | --- | --- |
| aiassistant | `aiassistant` | 暂无验证记录 | — |
| aiderdesk | `aiderdesk` | 暂无验证记录 | — |
| amp | `amp` | 暂无验证记录 | — |
| antigravity-cli | `antigravity-cli` | 暂无验证记录 | — |
| antigravity-ide | `antigravity-ide` | 暂无验证记录 | — |
| augmentcode | `augmentcode` | 暂无验证记录 | — |
| bb | `bb` | 暂无验证记录 | — |
| bob | `bob` | 暂无验证记录 | — |
| Claude Code | `claude-code` | 已安装, 以测试脚本验证启动和调用 | 2026-12-27 |
| codebuddy | `codebuddy` | 暂无验证记录 | — |
| codewhale | `codewhale` | 暂无验证记录 | — |
| Codex | `codex` | 已安装 | 2026-12-27 |
| commandcode | `commandcode` | 暂无验证记录 | — |
| continue | `continue` | 已安装 | 2026-12-27 |
| copilotcli | `copilotcli` | 暂无验证记录 | — |
| crush | `crush` | 暂无验证记录 | — |
| Cursor | `cursor` | 已安装 | 2026-12-27 |
| deepagents | `deepagents` | 暂无验证记录 | — |
| deepcode | `deepcode` | 暂无验证记录 | — |
| DeepSeek Harness | `deepseek-harness` | 暂无验证记录 | — |
| devin | `devin` | 暂无验证记录 | — |
| factorydroid | `factorydroid` | 暂无验证记录 | — |
| gajaecode | `gajaecode` | 暂无验证记录 | — |
| gitlabduo | `gitlabduo` | 暂无验证记录 | — |
| goose | `goose` | 暂无验证记录 | — |
| grokbuild | `grokbuild` | 暂无验证记录 | — |
| jcode | `jcode` | 暂无验证记录 | — |
| junie | `junie` | 暂无验证记录 | — |
| kilo | `kilo` | 暂无验证记录 | — |
| kimchi | `kimchi` | 暂无验证记录 | — |
| kimi-code | `kimi-code` | 暂无验证记录 | — |
| kiro | `kiro` | 暂无验证记录 | — |
| kiro-cli | `kiro-cli` | 暂无验证记录 | — |
| kiro-ide | `kiro-ide` | 暂无验证记录 | — |
| maki | `maki` | 暂无验证记录 | — |
| mimocode | `mimocode` | 暂无验证记录 | — |
| omp | `omp` | 暂无验证记录 | — |
| OpenCode | `opencode` | 以测试脚本代替模型完成首次使用, 关闭应用后可恢复 | 2026-12-27 |
| Orca | 插件 | 使用真实模型完成首次使用, 关闭应用后 Host 继续运行 | 2026-12-26 |
| pi | `pi` | 暂无验证记录 | — |
| pool | `pool` | 暂无验证记录 | — |
| qoder | `qoder` | 暂无验证记录 | — |
| qodercn | `qodercn` | 暂无验证记录 | — |
| qwencode | `qwencode` | 暂无验证记录 | — |
| reasonix | `reasonix` | 暂无验证记录 | — |
| roo | `roo` | 暂无验证记录 | — |
| rovodev | `rovodev` | 暂无验证记录 | — |
| tabnine | `tabnine` | 暂无验证记录 | — |
| theia | `theia` | 暂无验证记录 | — |
| trae | `trae` | 暂无验证记录 | — |
| vibe | `vibe` | 暂无验证记录 | — |
| VS Code | `vs-code` | 暂无验证记录 | — |
| warp | `warp` | 暂无验证记录 | — |
| xum | `xum` | 暂无验证记录 | — |
| zcode | `zcode` | 暂无验证记录 | — |
| zed | `zed` | 暂无验证记录 | — |
| zoocode | `zoocode` | 暂无验证记录 | — |

### 安装后的首个请求

| 应用 | 版本 | 查询指引 | MCP 工具 |
| --- | --- | --- | --- |
| Claude Code | 2.1.358 | 从项目指南载入 | 录制的请求未包含 |
| Codex | 0.180.0 | 从项目指南载入 | 随首个请求提供 |
| Cursor | 3.29.15 | 未测量 | 未测量 |
| DeepSeek Harness | 0.4.0-alpha.1 | 从项目指南载入 | 从附加的项目配置载入 (`dsh --patch .dsh/alphalattice-mcp.patch.yml`) |
| OpenCode | 2.6.7 | 从项目指南载入 | 从发布启动程序提供 |
| VS Code | — | 未测量 | 未测量 |
| Orca | 1.4.323 | 由 Orca 启动的应用提供 | 由 Orca 启动的应用提供 |

以下是各应用需要知道的事。

在 Claude Code 和 Codex 中，AlphaLattice 的工具随插件接入。在其他应用中，由设置程序写入项目里该应用的配置，例如 Cursor 的 `.cursor/mcp.json` 和 VS Code 的 `.mcp.json`。DeepSeek Harness 没有项目级的配置，智能体在其中通过 AlphaLattice 的命令完成工作。

| 应用 | 需要知道的事 |
|---|---|
| Codex | 它的卡片无法把辅助智能体的 shell 限制为一条命令。卡片的文字指明应运行哪条命令，而套件的密钥只接受该套件的回答。 |
| VS Code | 它的卡片也是如此。请选择 Copilot 智能体：较旧的 Local 智能体不指定会话，而 VS Code 将于 2027 年 2 月移除它。后台命令在等待结束后继续运行，命令结束时会启动智能体的下一轮。智能体在集成浏览器中打开的页面，不与你自己的标签页共享登录状态，因此智能体会在那里打开完整的启动链接，且从不把它打印在对话中。VS Code 的 shell 会停止它启动的进程，除非调用时把 `mode` 设为 `async`、把 `detach` 设为 `true`。AlphaLattice 自己的服务器只能用这种方式在那里启动。 |
| DeepSeek Harness | 在 Windows 上，它的沙箱无法启动服务。请批准它显示的命令，或在你自己的终端中运行该命令。它会在你所打开的文件夹上留下低完整性标签。此后，该文件夹内的 Python（例如源码检出自带的 `.venv`）就无法写入你的研究记录，在应用之外同样如此。请把 AlphaLattice 安装在你所打开的文件夹之外，或从那里启动它。 |
| Cursor | 它的应用声明告诉智能体：对长命令使用 `block_until_ms`，并说明命令转入后台时如何恢复。Cursor 3.29.15 会在 30 秒后把命令转入后台，除非智能体请求更长的时间。该命令的行为是在该版本中核对的。首次使用的运行仍未验证。 |
| OpenCode | 三位专员只能运行 [AlphaLattice 自己的命令](#what-opencodes-cards-allow)。你对文件夹和文件设定的权限规则，对专员用自己的工具读写的内容仍然有效。但 OpenCode 不约束 shell 命令写入这些位置的内容。OpenCode 的 shell 会结束已完成命令留下的进程，因此 AlphaLattice 自己的服务器作为 OpenCode 保持运行的一条命令在那里运行：OpenCode 结束时它随之结束，下一次会话再把它启动。在后台继续运行的命令会自行返回，并启动智能体的下一轮。安装会把 AlphaLattice 的工具写入 `.opencode/opencode.json`，与 OpenCode 自己的工具并列。2026-12-27，在 Windows 上使用 OpenCode 2.6.7，由脚本代替模型，在那里以 Nasdaq-100 完成了一次首次使用，从一句话到经过复核的报告，每位专员都在各自的会话中。之后 OpenCode 被关闭，重新打开后，同一段对话得以继续。尚未运行的：用真实模型完成首次使用，以及在 macOS 或 Linux 上运行 OpenCode。 |
| Orca | 它不需要文件：它在自己的终端中运行 Claude Code 和 Codex，各自按其本身的设置接入。2026-12-26，在 Windows 上使用 Orca 1.4.323，Claude Code 在其终端中以 Nasdaq-100 完成了一次首次使用，从一句话到经过复核的报告，Workbench 通过启动链接在 Orca 的浏览器中打开。关闭该标签页和 Orca 本身之后，服务仍在继续运行。同一天，我们在那里不借助模型走查了两者：各自保留了其 shell、会话名称和辅助智能体。Orca 的钩子写入了用户设置，项目设置则保持安装时写入的样子。首次使用是在没有这些钩子的情况下运行的。普通文件夹上的任务在同一文件夹中工作。Git 项目上的任务会获得它自己的 worktree，删除该任务会删除其中保留的内容。安装和开场问题都会说明这一点，并指出一个持久的文件夹。请关闭 Orca 面向所有会话的那一个服务器：AlphaLattice 依据启动所在的文件夹找到工作区，在那里会按名称拒绝。尚未运行的：在那里用 Codex 完成首次使用，在 macOS 或 Linux 上运行 Orca，以及 Orca 自己的窗口，因为我们是通过其命令行驱动的。 |

### OpenCode 的卡片允许什么

三位专员负责审查其他智能体所写的内容。在 OpenCode 中，它们的卡片会拒绝除以下命令之外的所有命令：

| 专员 | `alphalattice` 的命令 |
|---|---|
| Evidence 分析师、CRO | `bundle submit`、`session bind`、`session unbind` |
| 投委会 CRO | `committee submit`、`committee wait` |

一行中若加入第二条命令，整行都会被拒绝。PowerShell 中命令前的调用符 `&`，以及程序路径两侧的引号，都不改变这一结果。命令可以把自己的输出写入文件，而 OpenCode 不要求该文件遵守你的文件夹规则。

即使你的权限规则拒绝了 shell，这些命令仍会运行，因为 OpenCode 在你的规则之后读取卡片的规则。要连它们也一并拒绝，请在你自己的 OpenCode 设置（适用于你所有项目的 `opencode.json`）中添加一条策略。卡片无法取消这条策略：

```json
{"policies": [{"action": "tool.use", "resource": "shell:*", "effect": "deny"}]}
```

加上这条策略后，任何专员都无法运行任何命令。若把 `shell:*` 换成 `shell:*alphalattice*submit*`，则只拒绝提交答案的命令。无法提交答案的专员，也就无法完成复核。这一做法于 2026-12-27 在 Windows 上使用 OpenCode 2.6.7 试过。

## 检查后再试用

请在源码检出中工作，并使用它的[锁定环境](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md#first-run-from-a-source-checkout)。

1. 在你编写文件的任何位置检查该文件。检查不会安装任何东西。

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup check-app my-agent.json
   ```

   `REFUSED` 在 `fields` 下列出每个有问题的字段，说明错在哪里；若附近有正确的名称或取值，也会一并给出。`APP_FILE_VALID` 在 `left_out` 下列出文件未声明的内容。

2. 把文件保存到上文所述的 `agent_apps` 文件夹中，与其他文件放在一起，然后为该应用设置源码检出：

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup configure --host my-agent
   ```

   缺少的要求会附带补齐它的命令。当 `status` 为 `LOCAL_DECLARATIONS_VALIDATED` 时，`continue_here` 给出你的智能体接下来要读取的文件。

3. 在没有模型的情况下走查该应用：

   ```powershell
   uv run python -m devtools.testing.app_walk my-agent.json
   ```

   它会打印一个本机地址。在该应用中为它配置一个模型，然后在该应用中打开源码检出，选择该模型，并说 `go`。该脚本支持 Chat Completions、OpenAI 的 Responses 和 Anthropic 的 Messages。Claude Code 把不含 `/v1` 的地址作为 `ANTHROPIC_BASE_URL`；Codex 则把它作为 `config.toml` 中某个模型提供方的 `base_url`。

   脚本代替模型作答：让应用运行一条命令、启动一个辅助智能体，并运行一条 150 秒的命令，这比大多数应用等待的时间都长。它不需要登录，也不需要密钥，不产生任何费用。

   `differs` 列出应用的做法与你的文件不一致的字段，`fields` 记录它实际的做法。`where_the_file_is_silent` 列出应用的工具、它对长命令的说法，以及该命令结束时是否启动了智能体的下一轮。对于辅助智能体的工具，它只比较 shell，而且辅助智能体不提交任何内容。请据此写出 `follow`。不接受自有模型地址的应用不会发送任何请求：请在该应用中手动完成同样的步骤。

4. 在该应用中打开源码检出，并请求一次首次使用。看到其经过复核的报告之后，才能称该应用受支持。

5. 运行应用自己的测试：

   ```powershell
   uv run python -m pytest tests/contract/plugin_contract/test_agent_host.py
   ```

## 文件无法表达的内容

文件只陈述事实，本身不运行任何东西。以下情况需要改动 AlphaLattice 本身。请[提交 issue](https://github.com/xinglin-li/alphalattice/issues)，并说明该应用如何实现：

- 应用的命令环境中不标明会话。在它这样做之前，请使用 `--host agent`。
- 应用没有 shell，或者既不读取 `AGENTS.md`，也不读取能指向它的文件。
- 应用唤醒会话的方式，`wake_transport` 无法描述。
- 应用的设置既不是 JSON，也不是 TOML，而安装必须写入其中。
- 应用把 token 用量保存在自己的文件中，服务不读取这些文件。

当某个事实不在应用的文档中，或某个字段不清楚时，也请在那里提问。

## 由你负责的部分

安装只在项目文件夹内写入。若应用把设置保存在主目录中，安装会读取该目录，但不在那里写入任何内容。它添加自己的文件和登记项，并保留所有已有的设置。登录、密钥和信任提示由你自己处理。AlphaLattice 自己不调用任何模型：思考由应用的智能体完成，使用的是你自己的套餐。

## 提交接入

提交一个拉取请求（pull request），内容包括：该文件、你核对每项事实时所读的链接、应用的版本，以及首次使用的结果，即它在哪里停下、等待持续了多久，以及它的报告。同时写明你没能核实的内容。
