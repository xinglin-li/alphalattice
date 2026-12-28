# 架构与职责

## 谁负责计算和判断 {#research-owners}

工作台与命令行共用本地 Host。Host 验证请求，管理权限、计算、任务和发布。Claude Code 或 Codex 中的智能体解释证据、提出方案。实际计算由 AlphaLattice 已注册的功能完成。

准备阶段发布的输入版本固定不变。Factor 的证据和筛选结果可以构成一份非当前版本的 Alpha Foundation，供 Alpha 研究使用。Risk 与 Alpha 同为 Portfolio 的上游环节。Portfolio 根据声明的输入构建研究组合，再由 Evidence 与 CRO 复核选定的组合。

## 怎样保留历史记录 {#history-and-records}

价格、特征和原始证据保存在本地。已发布的面板仍引用原来的数据版本。股票池变动从生效日开始计入。缺少数据、权限、资源包或已发布的结果时，Host 会拒绝请求。历史数据的适用范围见[时间口径](temporal-statements.md)。
