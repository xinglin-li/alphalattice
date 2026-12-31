# 遥测字段与事件

本页列出 AlphaLattice 遥测的属性、片段和事件。

## 属性 {#attributes}

下表列出每个属性的名称、类型和含义。

| 属性 | 类型 | 含义 |
| --- | --- | --- |
| `agent_app` | string | 本地记录所声明的应用标识、MCP 客户端名称或终端；无法识别时为未知。 |
| `alphalattice.actor_id` | string | 对此操作负责的行为主体的标识。 |
| `alphalattice.actor_kind` | string | 对此操作负责的行为主体的种类。 |
| `alphalattice.call_parent` | string | CLI 调用的父片段 ID，作为 baggage 发送。 |
| `alphalattice.call_started_us` | string | CLI 调用开始的时间，Unix 微秒，作为 baggage 发送。 |
| `alphalattice.command` | string | CLI 命令名，作为 baggage 发送。 |
| `alphalattice.goal_id` | string | 此操作所服务的目标。 |
| `alphalattice.node` | string | 发出该观察的进程角色。 |
| `alphalattice.selection_id` | string | 此操作所服务的选择。 |
| `alphalattice.subject_id` | string | 被观察对象的身份。 |
| `alphalattice.subject_kind` | string | 被观察对象的类别。 |
| `alphalattice.trial_id` | string | 此操作所服务的研究试验。 |
| `alphalattice.workspace_id` | string | 此操作所服务的工作区。 |
| `call` | string | worker 的限定可调用名称。 |
| `call_inputs` | string | 本地历史保留有类型的输入（包括经产品模块确认的产品标识和名称），以及智能体不超过 2,000 字符的 SELECT 语句；前提是整条输入记录不超过 4,096 字节，更长的记录不保留任何值。未保留的输入只列出字段名。 |
| `caller` | string | 发起该产品操作的命令或界面。 |
| `channel` | string | 任务的阶段或进度通道。 |
| `code` | string | 向用户显示的问题的代码。 |
| `command` | string | CLI 命令名。 |
| `event_kind` | string | 智能体客户端报告的活动类型。 |
| `exit_code` | int | CLI 进程的退出码。 |
| `failure_code` | string | 产品的拒绝代码，即 CLI 调用的回答所给出的代码：冒号之前的部分；若整个回答符合代码格式，则保留整个回答，包括冒号之后最多 160 字符的细节。被架构拒绝的请求，会带上其被拒绝字段的名称。 |
| `goal_id` | string | 被记录的 CLI 或 worker 片段所继承的目标。 |
| `links` | string[] | 同一智能体对话中，上一次 CLI 调用的追踪 ID 和片段 ID，以连字符相连；至多一项，没有则不出现。 |
| `operation` | string | 产品操作或请求路由。 |
| `route` | string | 请求的方法和匹配的路由。 |
| `selection_id` | string | 返回给服务（Host）的 worker 片段所继承的选择。 |
| `source` | string | 任务的遥测来源路径。 |
| `state` | string | 问题是已提出还是已回答。 |
| `trial_id` | string | 返回给服务的 worker 片段所继承的试验。 |
| `unattributed` | boolean | 没有智能体调用者的 CLI 调用记为 true；其他情况不出现。 |

## 片段 {#spans}

下表列出各类片段及其必需属性。

| 片段类型 | 必需属性 | 说明 |
| --- | --- | --- |
| `cli.call` | `command` | 服务记录的一次 CLI 调用。由脚本发起的调用，以该脚本的运行为父片段；脚本正文及其输出只留在本机，不出现在任何片段中。 |
| `gen_ai.execute_tool` | `gen_ai.operation.name`, `gen_ai.tool.name` | 描述工具执行的片段。 |
| `gen_ai.invoke_agent.internal` | `gen_ai.operation.name` | 描述进程内 GenAI 智能体、工作流或框架入口的调用。 |
| `gen_ai.memory.client` | `gen_ai.memory.store.id`, `gen_ai.operation.name` | 描述记忆操作，包括记忆库的生命周期操作和记忆记录操作。 |
| `gen_ai.retrieval` | `gen_ai.operation.name` | 描述检索操作，即执行框架的检索管道，返回与查询相关的文档。 |
| `host.request` | `operation` | 服务所处理的请求。 |
| `product.operation` | `caller`, `operation` | 服务所处理的产品操作。 |
| `task.telemetry` | `channel`, `source` | 任务的进度更新或已完成的阶段。 |
| `worker.call` | `call` | 服务某个步骤所发起的 worker 调用。 |

## 事件 {#events}

下表列出各类事件及其必需属性。

| 事件 | 必需属性 |
| --- | --- |
| `agent.activity` | `event_kind` |
| `artifact.verified` | — |
| `clock.correlated` | — |
| `person.question` | `code`, `state` |
| `request.refused` | `caller`, `failure_code`, `operation` |
| `task.transition` | — |

## 上游 schema {#upstream-schemas}

遥测所依据的上游 schema 如下。

- https://opentelemetry.io/schemas/1.45.0
- https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-unreleased
