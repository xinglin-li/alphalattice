# strategy check

检查策略文件能否加载，并在受限环境的小样本上运行。检查通过后，tried_before 列出工作区内同一名单的历史试验，包括目标下的试验和独立试验。失败和表现更差的试验排在前面，各组按登记时间从新到旧排列。每条包含标签、改动、结果和原先给出的概率。omitted 统计因五条或 1,200 字符上限而省略的试验。

## 说明与限制

检查通过后，如需正式评估，请用 strategy judge。

用 strategy judge 评估检查通过的文件。

## 示例

```console
alphalattice strategy check example
```

```json
{
  "status": "PASSED",
  "strategy": "example",
  "sample.days": 12
}
```
