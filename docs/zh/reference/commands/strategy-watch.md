# strategy watch

查看工作区所跟踪策略的当前状态。

## 在 AlphaLattice 中使用

```console
alphalattice strategy watch <strategy_package_id>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `strategy_package_id` | string | 选填 |

## 说明与限制

若需在安装前评估策略文件，请用 strategy judge。

打开待查策略对应的记录。

## 示例

```console
alphalattice strategy watch
```

```json
{
  "status": "WATCHED",
  "strategies": []
}
```
