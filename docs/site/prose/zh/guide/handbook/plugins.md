# 安装与开发插件

把自己的行情文件、网页接口或因子接入工作区。最常见的是一份 CSV：

```text
把 C:/Books/Mine/prices.csv 接进来，以后可以直接查询。
```

智能体创建一个插件，写明每一列的含义，用几行样本验证，再请你确认启用。文件只在本机读取，不会上传。验证通过时的回答是：

> 已读取 3 行样本，十项检查全部通过。启用后即可查询。

## 接入自己的 CSV {#add-a-source-of-data}

先创建插件，工作区中会出现 `plugins/my-prices` 文件夹。自己在终端运行时，要加上 `--workspace`，见[使用命令行](cli.md#workspace)。

```powershell
alphalattice plugin new my-prices --kind data
```

假设文件的表头是 `代码,日期,开盘价,最高价,最低价,收盘价`，日期写作 `2026-08-03`。接着改三个文件。

`plugin.json` 说明文件的位置和各列的含义：

```json
{
  "kind": "data",
  "entry": "my_prices:fetch",
  "files": ["my_prices.py"],
  "source": {
    "serves": "prices",
    "names": "与文件中的代码一致",
    "file": "C:/Books/Mine/prices.csv",
    "answers": "text/csv",
    "columns": {
      "name": "代码", "day": "日期",
      "open": "开盘价", "high": "最高价", "low": "最低价", "close": "收盘价",
      "volume": null
    },
    "public_on": "close",
    "may_change": "never",
    "market": {"calendar": "XNYS", "currency": "USD"},
    "prices_are": "split_adjusted",
    "volume_is": "shares",
    "actions": "none"
  }
}
```

`my_prices.py` 只需一行：

```python
from alphalattice.protocols.plugin_contract.csv_file import fetch
```

`sample.json` 写明用哪几行验证：

```json
{"names": ["DEMO"], "first_day": "2026-08-03", "last_day": "2026-08-05"}
```

容易填错的有四项：

- `prices_are`：未复权填 `raw`，已按拆股调整填 `split_adjusted`，拆股和分红都已调整填 `adjusted`。
- `calendar`：美股填 `XNYS`，上海证券交易所填 `XSHG`，全天交易的市场填 `24/7`。
- `volume`：文件没有成交量时填 `null`。
- `actions`：文件不含拆股和分红时填 `none`。这样的行情只适合查看，拆股当天会显示为下跌，每个回答都会注明。

然后录制样本并验证：

```powershell
alphalattice plugin record my-prices
alphalattice plugin verify my-prices
```

## 通过接口或现成的库取数 {#libraries}

已有的库能读取数据源时，不用编写取数代码：

| 库 | 可以读取 |
| --- | --- |
| [OpenBB](https://docs.openbb.co) | 其供应商和公共机构提供的行情、拆股、分红和时间序列 |
| [AKShare](https://akshare.akfamily.xyz) | 沪深北交易所的日行情、拆股和分红 |
| [CCXT](https://docs.ccxt.com) | 加密货币交易所的日线 |

在 `plugin.json` 的 `source` 中写明 `library`，再运行 `alphalattice plugin library my-prices`。它先列出需要哪些软件包、多大、会访问哪些网站，你同意后才安装，且与 AlphaLattice 自身的环境分开。

其他网页接口需要写一个 `fetch(ask, get)` 函数，并声明允许访问的网站、请求频率和单次用量上限。`plugin record` 会实际请求一次，需要工作区允许联网；`plugin verify` 只读取录制的样本，从不联网。字段的完整说明见[数据源插件模板](https://alphalattice.dev/docs/guide/handbook/plugins/#add-a-source-of-data)。

需要密钥时，在启动 AlphaLattice 的环境里设置变量，名称由接收密钥的网站决定。例如 `api.tiingo.com` 对应 `ALPHALATTICE_KEY_API_TIINGO_COM`。密钥只随发往该网站的请求送出，函数读取不到，录制的样本里也不会出现。

## 接入自己的数据库 {#read-your-own-database}

“我的行情存在自己的数据库里，能直接读吗？”

数据库来源通过声明中的一条只读 SELECT 语句，从 SQLite、PostgreSQL 或 MySQL 读取行情或序列。
读到的行进入原有的数据来源流程。每份声明对应一种记录。下面的 `source` 声明读取 SQLite 数值序列。

~~~json
{
  "serves": "series",
  "names": "按请求的名称",
  "public_on": 1,
  "may_change": "versions",
  "database": {
    "engine": "sqlite",
    "file": "D:/data/rates.sqlite",
    "select": "SELECT ticker, CAST(observed_on AS DATE) AS day, rate FROM source.main.rates WHERE ticker = ANY($names) AND CAST(observed_on AS DATE) BETWEEN $first_day AND $last_day"
  },
  "columns": { "name": "ticker", "value": "rate" }
}
~~~

插件模块只需这一行：

~~~python
from alphalattice.protocols.plugin_contract.database_source import fetch
~~~

查询使用 `source` 目录。SQLite 的模式名为 `main`，PostgreSQL 通常为 `public`。
使用 `ANY($names)` 绑定名称，用 `$first_day` 和 `$last_day` 绑定日期。若三个参数都不用，
需在声明中写明 `"whole": true`。需要优化扫描时，请在自己的数据库中为名称和日期建索引。
上限约束运行和返回结果。默认上限为 100,000 行、16 MiB 和 120 秒。录制时只保留声明的列。
超过任一上限，本次不保存任何记录。如果单个值超过字节上限，提示会指出该列。

Host 只读取至多 4 GiB 的 SQLite 文件副本。若日志仍在使用，请先关闭写入程序，或在自己的 SQLite
连接中执行 `VACUUM INTO 'source-copy.sqlite'`。文件过大时，可只导出查询所需的表。

接入 PostgreSQL 或 MySQL 时，将 `file` 换成 `host`、`port` 和 `database`，
并将 `engine` 设为 `postgres` 或 `mysql`。在 Host 的进程环境中设置该主机对应的密钥变量，
值为 `user:password`。变量名按上文的主机密钥命名规则生成。
请勿将值写入插件、命令行或对话。远程连接默认使用 TLS 并验证证书。本机回环连接默认不用 TLS。
若要为远程主机设置 `"encrypted": false`，需由本人确认。MySQL 将 `localhost` 作为
`127.0.0.1` 连接。

对 PostgreSQL 或 MySQL，先用 `plugin library NAME` 查看扫描器的版本和下载大小，本人确认后安装。
SQLite 已带扫描器。运行 `plugin record NAME`，由本人确认此指纹的请求，再次运行录制命令。
`plugin verify NAME` 从录制的样本离线验证。数据仍可通过原有的来源表查询，并用 `source forget` 删除。

查询可返回日期、数值或文本。SELECT 和数据库会话使用行情市场的时区或序列的 `zone`，
带时区时间也按该时区换算成日期。
若时间未注明时区，可用 `CAST(clock AS DATE)` 返回已有的业务日期，或用
`clock AT TIME ZONE 'America/New_York'` 指定实际时区。序列的发布时间保留其原有时刻。

SQLite 和 PostgreSQL 已用本地数据库验证。MySQL 尚未连接真实服务器验证。可用软件包中的 MySQL 5.5 早于所需的只读事务模式。

### 数据库读取受拒时 {#database-read-refusals}

| 拒绝代码 | 处理方式 |
| --- | --- |
| `task_control.source_database_file` | 在 `database.file` 中填写可读取的本机 SQLite 文件的完整路径。 |
| `task_control.source_database_format` | 将声明指向有效的独立 SQLite 数据库文件。 |
| `task_control.source_database_snapshot` | 关闭写入程序，或用 `VACUUM INTO` 生成独立副本供来源读取。 |
| `task_control.source_database_copy_limit` | 只导出查询所需的表，使 SQLite 文件不超过 4 GiB。 |
| `task_control.source_database_parameters` | 绑定参数只可使用 `$names`、`$first_day` 和 `$last_day`。 |
| `task_control.source_database_whole` | 绑定名称或日期。确需读取整表时，在声明中写明 `"whole": true`。 |
| `task_control.source_database_statement` | 在 `database.select` 中填写一条有效的 `SELECT` 语句。 |
| `task_control.source_database_surface` | 查询 `source` 目录中的表，使用普通的 SELECT 表达式和类型转换。 |
| `task_control.source_database_password` | 检查服务进程的密钥环境变量，确认其中的数据库登录信息正确。 |
| `task_control.source_database_tls` | 确认服务器提供受信任的证书，而且证书与声明中的主机名一致。 |
| `task_control.source_database_table` | 检查所声明数据库中的模式名和表名。 |
| `task_control.source_database_column` | 为查询结果中的列指定明确且唯一的名称，并在 `columns` 中填写对应的列名。 |
| `task_control.source_database_types` | 在 SELECT 中将结果列转换为日期、数值或文本。 |
| `task_control.source_database_naive` | 用 `CAST(clock AS DATE)` 返回已有的业务日期，或用 `AT TIME ZONE` 为时间戳指定其实际时区。 |
| `task_control.source_database_day_zone` | 声明序列的 `zone`，或让 SELECT 直接返回 `DATE`。 |
| `task_control.source_database_secret_result` | 调整查询，排除含登录凭据的结果值和列别名。 |
| `task_control.source_database_limit` | 缩小名称或日期范围。提示指出某一列过大时，请缩短该列中的内容或去掉该列。 |
| `task_control.source_database_read` | 检查声明所指向的数据库和 SELECT 语句，再重试。 |

## 在训练期为模型调参 {#tune-a-model-on-its-training-days}

`alphalattice model new NAME --like tuned-ranker` 会写出一个岭回归排序模型，使用
scikit-learn 的 `RandomizedSearchCV` 选参。`day.folds(n)` 按完整交易日划分行索引，
训练期逐步扩展，验证期始终在其后。标签用到的最后一个价格是该行之后第 `ahead + 1` 个
交易日的开盘价，必须早于训练或验证的边界。模板默认三折、单线程和固定随机种子。

调参只使用首个检验日之前的数据。检验期内重新拟合时沿用 `day.fixed_settings`，并报告参数的
选定日期。日常运行中的每次计划拟合可以重新调参。每次拟合最多保留 4 KB 调参记录，包括尝试
次数、所选与初始参数的验证得分，以及模板列出的最多三组其他参数。每个文件计为一次尝试。
用 `model show --trial ID` 或 `strategy show --trial ID` 查看已保存的记录。若达到耗时或内存上限，请调低 `n_iter`
（模板中的 `TRIES`）。

## 编写因子插件 {#scaffold-and-verify}

公式写不出的因子，可以用 Python 编写：

```powershell
alphalattice plugin new my-factor
alphalattice plugin verify my-factor
```

在生成的 `my_factor.py` 中修改 `run(params, context)`。它收到日期、收盘价和成交量，返回 `{"dates": 日期, "values": 数值}`，日期和股票的顺序与收到的相同，缺失处为 `None`。验证会运行两遍核对结果是否一致，并去掉最后三个交易日再算一遍，以确认没有用到未来的数据。验证全程断网。

未通过时，看回答中的 `failed.what` 和 `failed.change`：前者是问题，后者是修改方法。改好后重新验证。能用公式表达的因子，见[公式因子](formula-factors.md)。

## 启用和授权 {#enable-and-approve}

把验证返回的 `fingerprint` 写入工作区的 `plugins.toml`：

```toml
[enabled]
"my-prices" = "<verify 返回的 fingerprint>"
```

保存 `plugins.toml` 后，停止并重新启动 AlphaLattice 的服务，插件才会出现在 `plugin list` 中。

启用只表示允许使用。取数或在研究中记录因子结果时，还会请你确认这份插件。把要取的代码和日期按 `sample.json` 的格式存为 `params.json`，再运行：

```powershell
alphalattice plugin run my-prices --params "@params.json"
```

修改插件的任何文件后，`fingerprint` 随之改变，需要重新验证、更新 `plugins.toml` 并再次确认。

## 查询取回的数据 {#ask-your-sources}

```powershell
alphalattice data ask "SELECT source, symbol, day, close, currency, prices_are FROM source_price ORDER BY symbol, day"
```

行情在 `source_price`，时间序列在 `source_value`。用同样的语句运行 `data take` 可以导出。因子、模型和策略研究仍只使用工作区准备好的市场数据，不读取这些表。

不再需要某个来源时，运行 `alphalattice source forget my-prices`。它先列出该来源带来的文件数和涉及的备份，你同意后，工作区和各份备份中的数据一并删除。插件的声明和代码会保留。

## 核对插件写入的内容 {#staging-commit-and-effects}

`plugin.json` 中的 `effect_mode` 说明插件能做什么：

| 取值 | 含义 |
| --- | --- |
| `READ_ONLY` | 只返回结果。因子插件使用这一项 |
| `STAGING_WRITE` | 先写入暂存区，Host 核对后提交 |
| `LEDGER_COMMIT` | 写入账本，`plugin run` 会拒绝执行 |

在 macOS 上，对插件的限制只能防止误操作，不能防范恶意代码。请只运行来源可信的插件。

## 数据来源条款 {#terms-for-files-and-endpoints}

- **网页接口**：`plugin.json` 中 `source.terms.page` 指向的条款。自有接口以接口所有者的条款为准。
- **OpenBB**：`source.library.openbb.provider` 所指供应商的条款。
- **CCXT**：插件调用 `candles` 时指定的交易所的条款。
- **AKShare**：按 `source.reach` 声明的网站，查阅 `stock_zh_a_hist_tx` 和 `stock_history_dividend_detail` 所用源站的条款。
- **本地文件**：原始数据供应商的条款。
