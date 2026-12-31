# 在智能体应用中使用 AlphaLattice

可在准备开展研究的文件夹中接入 AlphaLattice。不同应用读取项目指南和连接工具的方式有所不同。

<a id="what-the-app-must-do"></a>

## 我使用的应用能否接入？ {#can-i-use-my-agent-app}

请参阅[安装指南](install.md)，按所用应用配置插件或项目。Claude Code、Codex、OpenCode、DeepSeek Harness、Cursor 和 VS Code 各有相应的接入方式。Orca 在终端中启动所选智能体，请按该智能体所属应用的方式接入。

如应用能够读取项目指南并运行终端命令，可通过[通用接入方式](plugins.md#add-an-agent-app)提供指南和命令。部分应用须经使用者确认，才允许智能体连接项目工具。

<a id="check-it-then-try-it"></a>

## 如何在当前项目中开始使用？ {#how-do-i-start-in-my-project}

1. 在应用中打开用于保存研究的文件夹。
2. 按[安装指南](install.md)完成接入，然后在同一文件夹中开启会话。
3. 可先询问“我的研究数据存放在哪里？”。如应用提示允许连接 AlphaLattice 工具，请核对连接后再确认。

DeepSeek Harness 默认通过项目指南和终端命令使用 AlphaLattice。如需连接可选工具，请运行接入完成时显示的启动命令。请在拟授权的项目文件夹中确认此连接。

<a id="what-we-saw-in-each-app"></a>

<a id="first-request-after-setup"></a>

## 工具会自动出现吗？ {#do-the-tools-appear-by-themselves}

在 Codex 中，第一次提问时即可使用 AlphaLattice 的工具。在 Claude Code 和 OpenCode 中，工具可能在应用打开稍后才就绪；在此之前提问，智能体会按项目说明使用命令行。Cursor 和 VS Code 会询问是否允许使用项目工具，允许一次即可。在任何应用中，智能体也可以通过项目指南和终端命令完成工作。[各应用的检查记录](plugins.md#the-first-request-in-each-app)。

<a id="what-stays-the-persons"></a>

## 关闭应用后，哪些工作可以继续？ {#what-stays-if-i-close-the-app}

再次打开同一工作区，即可继续已保存的研究。在 Orca 中，可通过其内置浏览器打开工作台链接。若 Orca 任务使用独立的 Git 工作树，移除任务也会移除其文件夹。移除前，请将需保留的研究存放在持久工作区，或先[备份工作区](data-and-care.md#backup-and-restore)。

<a id="send-it"></a>

## 如何为产品新增应用接入？ {#how-do-i-add-another-app-to-the-product}

设置示例和检查方法见[新增智能体应用接入](plugins.md#add-an-agent-app)。

<a id="research-privacy"></a>

## 智能体应用可以读取哪些研究资料？ {#what-can-the-app-see-of-my-research}

智能体可以读取你要求它使用的资料。有关智能体可接收哪些内容，以及 AlphaLattice 可向本机之外发送哪些内容，请参阅[隐私](privacy.md)。
