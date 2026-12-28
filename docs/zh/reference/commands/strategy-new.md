# strategy new

新建可编辑的策略文件，可从现有模板开始，也可按已保存表格的一列打分生成。

## 说明与限制

若策略文件已存在，请用 strategy check 检查。

编辑后用 strategy check 检查文件。

## 示例

```console
alphalattice strategy new example --like hold-the-list
```

```json
{
  "status": "WRITTEN",
  "file": "strategies/example.py"
}
```
