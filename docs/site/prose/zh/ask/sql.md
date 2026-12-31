---
title: 用 SQL 查数据
description: 用一条只读查询，查看本机保存的行情、因子值、公司、指数成分、公告和财务数据。
---

# 用 SQL 查数据

```text
股票池里每个行业各有多少家公司？
```

智能体会把问题写成一条查询，也可以自己写：

```sql
SELECT sector, count(*) AS companies
FROM price
WHERE day = (SELECT max(day) FROM price)
GROUP BY sector
ORDER BY companies DESC
```

| 行业 | 公司数 |
| --- | ---: |
| Technology | 83 |
| Financial Services | 68 |
| Industrials | 67 |
| Healthcare | 56 |
| Consumer Cyclical | 52 |

以上是示例工作区查询结果的前五行。

## 可查询的表 {#tables}

| 表 | 每行内容 |
| --- | --- |
| `price` | 一家公司一个交易日的行情 |
| `company` | 一家公司 |
| `member` | 一家公司在某个指数中的一段时间 |
| `filing` | 一份 SEC 公告 |
| `figure` | 一项财务数据及其报告期 |
| `factor` | 一家公司一个交易日的因子值，以本工作区选用的为准 |

过去的研究记录也可以查询。自己接入的数据源存放在单独的表中。

## 导出数据 {#export}

```text
把苹果和微软十年的每日收盘价保存成文件。
```

回答最多显示 1,000 行。超过此数时，回答会注明总行数；若行情结果不超过五百万行，则将完整表格保存到工作区，并注明文件路径及包含的列。若无法完成计数或保存文件，仍会显示已读出的预览。每次导出使用尚未占用的文件名。研究历史只在回答中显示，不随文件导出。

在终端中，`data ask --sql` 接受一条 SELECT 查询。`data take --sql` 将同一查询的结果保存成文件。

## 适用范围 {#limits}

- 查询只能读取数据，不能修改数据、打开文件或访问网络。
- 每次执行一条查询，最长 8,192 个字符。
- 需要最新行情时，可以让智能体更新数据。

## 接着问 {#next}

想直接得到带结论的回答，可以接着问：[科技行业过去一年表现怎么样？](performance.md)
