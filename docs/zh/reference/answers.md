# 回答格式、退出码与拒绝

每条命令返回同一种 JSON：结果、状态、数据、拒绝原因和下一步。

本页供编写脚本和接入智能体应用的开发者使用。每条命令都返回一个 JSON 对象，外层字段相同，命令自己的内容在 `data` 中。

```json
{
  "operation": "ANALYZE_COMPARE",
  "outcome": "OK",
  "status": "ANALYZE_COMPARE",
  "failure_code": null,
  "detail": null,
  "next_requests": {},
  "timing": {"elapsed_seconds": 7.583},
  "data": {
    "subjects": [
      {
        "name": "JPM",
        "figures": {
          "return": {
            "value": -0.026002,
            "unit": "fraction",
            "count": 252,
            "from": "2025-12-23",
            "through": "2026-12-24"
          }
        }
      }
    ]
  }
}
```

以上摘自摩根大通与美国银行的[比较](../ask/compare.md)，省略了部分字段。

## 外层字段

| 字段 | 内容 |
| --- | --- |
| `operation` | 执行的操作 |
| `outcome` | 结果，与退出码一一对应 |
| `status` | 该操作自己的状态 |
| `data` | 回答的内容，或适合显示的精简版本 |
| `failure_code` | 被拒绝时的代码 |
| `detail` | 用一句话说明原因 |
| `next_action` | 已经开始的工作还在等什么、还缺哪一步，或者被拒绝后的解决办法。没有这一项时，接下来做什么由你决定 |
| `next_requests`、`next_commands` | 可以接着做、并且能直接执行的操作，按名称排列，不分主次 |
| `next_templates` | 可以接着做、但需要先填写内容的操作 |
| `next_gives` | 以上每条命令的用途 |
| `task_id` | 仍在进行的任务 |
| `omitted_sections` | 精简显示时省略的部分，以及怎样读取 |
| `timing` | 所用秒数 |

## 数字

每个数字都附有单位和样本：

| 字段 | 内容 |
| --- | --- |
| `value` | 数值。单位为 `fraction` 时，0.05 表示 5% |
| `unit` | 单位 |
| `count` | 使用了多少个观测值 |
| `from`、`through` | 起止日期 |
| `error` | 标准误，仅在有估计误差时给出 |

## 退出码

脚本只需读取退出码，就能决定下一步：

| 退出码 | 含义 |
| --- | --- |
| 0 `OK` | 回答在 `data` 中。 |
| 1 `INVALID_INPUT` | 请求有误。按 `detail` 修改后再试。 |
| 2 `REFUSED` | 请求有效，但未执行。按给出的下一步处理。 |
| 3 `PENDING` | 任务仍在进行。用 `task_id` 跟踪。 |
| 4 `NO_HOST` | 后台服务未运行。按回答中的方法启动。 |
| 5 `NO_ANSWER` | 服务正在运行，但未在限定时间内回答。执行 `next_command` 中的命令，它会读取同一项任务。 |

## 拒绝

拒绝不是故障。它说明缺少什么，或者哪一步需要由人决定。

1. 读取 `failure_code` 和 `detail`。
2. 按 `next_requests` 或 `next_commands` 继续。
3. 需要本人决定时，向本人询问，不能代为同意。

每个拒绝代码都可以查询含义和处理方法：

```powershell
alphalattice search docs "asked_names.source_busy"
```

## 保存回答

`--output` 把 `data` 的完整内容保存为文件。`--view full` 直接显示完整回答，`--section` 只读取指定部分。

智能体应用给出的回答链接在发出它的工具连接中有效。连接结束后，仍可重新打开已保存的回答文件。

终端操作方式见[命令中止后如何处理](https://alphalattice.dev/docs/zh/guide/handbook/cli/#answers-and-refusals)。
