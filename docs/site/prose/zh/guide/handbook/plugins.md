# 安装与开发插件

## 核对插件声明 {#scaffold-and-verify}

安装前，查看插件声明的功能、版本、依赖和所需权限，再运行插件验证。核对声明与实际提供的工具或数据源是否一致。验证结果会标出不符之处。

## 启用插件与授权 {#enable-and-approve}

验证通过后，还须按工作区提示启用所需功能。插件只能在当前工作区批准的范围内使用数据。向外部发出请求还须符合工作区的网络设置。

## 核对已发布的结果 {#staging-commit-and-effects}

支持暂存写入的插件先将结果写入暂存区。Host 核对返回结果、暂存文件和输入版本，确认无误后提交结果和回执。单独验证插件时只使用临时目录，不向工作区发布结果。

读取已发布的结果时，核对日期、来源和版本。添加数据源前，先读[扩展研究能力](extending.md)和[外部数据来源](third-party-and-data.md)。

## 接入数据来源 {#add-a-source-of-data}

运行 `alphalattice plugin new my-prices --kind data` 创建插件。填写来源声明、读取函数和样本，再运行 `alphalattice plugin record my-prices` 录制样本，用 `alphalattice plugin verify my-prices` 离线验证。字段及示例见[数据源插件模板](https://alphalattice.dev/docs/guide/handbook/plugins/#add-a-source-of-data)。

自定义数据源的记录可通过 `data ask` 查看，也可通过 `data take` 导出。因子、模型和策略研究仍使用工作区已准备的市场数据。

### 数据来源条款 {#terms-for-files-and-endpoints}

在插件的 `plugin.json` 中查阅 `source.terms.page`。OpenBB 以 `source.library.openbb.provider` 指定的供应商条款为准，CCXT 以插件调用 `candles` 时指定的交易所条款为准。使用 AKShare 时，可按 `source.reach` 声明的域名查阅 `stock_zh_a_hist_tx` 和 `stock_history_dividend_detail` 所用源站的条款。自有接口以接口所有者的条款为准，本地文件以原始数据供应商的条款为准。
