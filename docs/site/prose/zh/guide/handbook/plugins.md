# 编写和验证插件

AlphaLattice 支持三类插件：工作区因子插件、工作区数据源，以及已安装的 Evidence 数据源插件。数据提供方的回答若需要你自己的代码才能读取，请见[接入一个数据源](#add-a-source-of-data)。

本页前半部分用已安装的命令行写一个自定义因子：把每个交易日的复权收盘价乘以原始成交量。把 `<dir>` 换成你的工作区目录。

Evidence 数据源使用入口点组 `alphalattice.evidence_sources`。内置的 `evidence.recorded` 数据源通过服务（Host）读取已准入的资料库。下面的因子脚手架和指纹批准只适用于工作区因子。

## 生成插件并验证它 {#scaffold-and-verify}

生成和验证两个命令都需要研究工作区的清单（manifest）。没有清单时，它们分别返回 `plugin_new.workspace_absent` 或 `plugin_verify.workspace_absent`。

新建工作区的步骤：在一个新建或空的文件夹中启动服务，然后在同一个文件夹中生成插件。若本项目已在另一个工作区完成过首次使用，只有当你要另开一项研究时，才给 `serve` 加上 `--new-research`。

```powershell
alphalattice --workspace "<dir>" serve --no-browser --detach
alphalattice --workspace "<dir>" plugin new my-factor
```

`plugin new` 会生成 `plugins/my-factor/`，其中含 `plugin.json`、`my_factor.py`、`sample.json` 和 `test_my_factor.py`。它不会覆盖已有的插件。

名称规则如下：

- 以小写 ASCII 字母开头，之后可用小写 ASCII 字母、数字、连字符、下划线和点。
- 点把名称分成若干非空的段。
- Windows 保留名称会被拒绝。
- 插件名中的连字符和点，在生成的 Python 模块名中变为下划线。

保留生成的清单和样例，用下面的实现替换 `my_factor.py`：

```python
def run(params, context):
    del context
    values = [
        [
            close * volume if close is not None and volume is not None else None
            for close, volume in zip(close_row, volume_row, strict=True)
        ]
        for close_row, volume_row in zip(params["close"], params["volume"], strict=True)
    ]
    return {"dates": list(params["dates"]), "values": values}
```

```powershell
alphalattice --workspace "<dir>" plugin verify my-factor
```

工作区建好后，编写插件时服务可以是停止的。验证直接读取指定的插件，因此在启用或批准之前就能运行。

- **通过**（`PASSED`）：回答含有 `fingerprint`，以及 `passed` 中列出的检查项。
- **未通过**（`FAILED`）：回答在 `failed.check`、`failed.code`、`failed.what` 和 `failed.change` 中给出第一个失败。修改后再次验证。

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

## 自定义因子怎样被研究调用 {#the-custom-factor-slot}

把因子放进文件夹，AlphaLattice 并不会自动使用它。只有写进工作区 `plugins.toml` 的名称才会运行，每个名称都要附上验证时返回的指纹，见[启用插件并批准它](#enable-and-approve)。能写成公式的因子不需要插件，写[公式](formula-factors.md)即可。

研究用 `formula_ref` 设为 `factor.plugin.my-factor` 来引用这个因子。它对一次构建的整个交易日和股票切片只运行一次。清单必须声明 `READ_ONLY`；输入中要求 `dates` 和 `symbols`；输出中要求 `dates` 和 `values`。

| 字段 | 形状 |
| --- | --- |
| `dates` | 输入：按交易日先后升序排列的 ISO 日期数组。 |
| `symbols` | 输入：按切片列顺序排列的股票标识数组。 |
| `close`, `volume` | 输入：行的数组。每行为每只股票含一个数字或 `null`。`close` 是按之后的拆股和分红调整过的收盘价，由存储的价格计算（由 0.2.15.2 或更早版本建立的工作区，保留提供方自己的收盘价）。`volume` 是原始成交量。 |
| 返回的 `dates` | 与输入日期的顺序完全一致。 |
| 返回的 `values` | 每个日期一行，每只股票一列，列顺序与输入相同。返回有限的数字；无定义的格子返回 `None`，它会变成 JSON 的 `null`。 |

槽位只提供你在 `input_schema` 中标为必需的字段。除 `close` 和 `volume` 外，它还按名称识别下列字段：`open_raw`、`high_raw`、`low_raw`、`close_raw`、`volume_raw`、`open_split_adjusted`、`high_split_adjusted`、`low_split_adjusted`、`close_split_adjusted` 和 `provider_adjusted_close`。

要请求其他受支持的字段，就添加它的可为空数字矩阵模式，并把它列入 `required`。即使某个值缺失，输出的两个维度也要保持不变。研究会检查模式。如果回答的日期或矩阵维度与输入切片不一致，研究会在记录任何值之前拒绝该回答。

研究在运行因子前，会先检查它自己的列缓冲区预算，检查范围包括解码切片所用的内存。若研究返回 `feature_research.new_column_buffer_budget_exceeded`，请改用更小的切片，或请求更少的源字段。插件租约管理受保护的子进程。

### 样例切片 {#the-sample-slice}

生成的 `sample.json` 含 12 个工作日和三个样例股票代码。替换样例时，至少用四个日期，且股票数量须与原来不同。保持清单中声明的字段和行的形状。

前缀检查会缩短每个长度与日期数相同的顶层数组。轴长不同的数组保持不变，股票不会被截断。

验证对同一样例运行两次，以检查结果是否确定。它还会取消一次受保护的运行，检查该运行能否在一秒内结束。然后去掉最后三个交易日，把保留下来的值与完整回答中相同日期的值比较。每个值都只能由当天及之前的交易日算出。验证在断网状态下运行，即使清单声明了将来要用的网络。

## 写清单、声明契约与租约 {#manifest-contract-and-lease}

工作区清单是 `plugins/<name>/plugin.json`。把 `entry` 设为 `<module>:<callable>`，并在 `files` 中列出入口模块和插件的全部源文件。路径相对于清单所在的目录，用正斜杠书写。文件须留在该目录之内，且不能是链接。脚手架把 `entry` 设为 `my_factor:run`。这个可调用对象接收 `params` 和 `context`，返回一个可 JSON 化的回答对象。

服务根据清单和已验证的身份生成 `ActionSpec`，字段含义如下：

| `ActionSpec` 字段 | 含义 |
| --- | --- |
| `capability_id`, `plugin_id` | 工作区插件的名称。两个字段取值相同。 |
| `code_role_hash` | 对名称、entry、清单和列出的文件做带标签的 BLAKE3 指纹。 |
| `effect_mode` | 该能力可以改变什么，由插件声明。 |
| `execution_mode` | 工作区插件、已安装的 Evidence 数据源，以及智能体宿主（内置或已安装）使用 `SANDBOX_SUBPROCESS`。其他内置能力使用 `TRUSTED_POOL`。 |
| `lease` | 每次运行声明的资源和网络权限。 |
| `input_schema`, `output_schema` | 输入和回答的 JSON Schema。引用须能在本地解析，不得获取远程资源。 |
| `inputs` | 可选的目录表名，默认为空。 |
| `as_of_param` | 可选的参数名，供需要传入日期的目录调用方使用。工作区自定义因子应保持不设，改用切片的 `dates`。验证和自定义因子槽位都不为注入提供日期。 |
| `schema_version` | 记录的模式版本，默认为 `"1"`。 |

在清单中设置 `effect_mode`、`lease`、`input_schema`、`output_schema`、`entry` 和 `files`。自定义因子示例保留脚手架的默认值。标识、指纹和执行模式由服务设定。

租约须给出正数的 `memory_bytes`、`threads` 和 `timeout_ms`。可选的 `network` 默认为 `false`。脚手架的起始值为 512 MiB、一个线程和 30 秒。受保护的子进程会把线程预算应用到原生库。

`ExecutionContext` 携带调用和目录快照的 ID、只读数据根目录、`staging_dir`、租约、优先级和推测标志。示例只用到 `params`。

## 结果怎样暂存并提交 {#staging-commit-and-effects}

| 效果模式 | 含义 |
| --- | --- |
| `READ_ONLY` | 只计算回答，不发布产物，也不改动账本。自定义因子槽位使用此模式，并由研究负责方记录已批准的值。 |
| `STAGING_WRITE` | 准备输出，由服务检验后提交。 |
| `LEDGER_COMMIT` | 声明一次数据层写入。直接运行 `plugin run` 会拒绝此效果。 |

从 `run` 返回回答。受保护的子进程会暂存返回的 JSON。临时文件只能写在 `context.staging_dir` 之内，并使用直接路径。

对于受支持的暂存写入，服务会检查回答和暂存文件，重新核对声明的输入版本，然后连同回执发布结果。提交由服务负责。验证使用临时暂存，不发布任何工作区结果。工作区自定义因子通过研究运行。直接运行 `plugin run` 目前只执行内置能力。

## 启用插件并批准它 {#enable-and-approve}

把验证返回的指纹写入工作区的 `plugins.toml` 的 `[enabled]` 下。若该表已存在，就把这一项加进表中。把占位符换成验证返回的完整 `blake3:…` 值。

```toml
[enabled]
"my-factor" = "<fingerprint-from-verify>"
```

服务只使用此表中写明的名称和指纹。文件或对应条目缺失时，插件保持停用。保存表后，停止并重新启动服务一次；之后 `plugin list` 会显示该插件。

仅启用不等于批准。你要确认插件名称，以及所请求效果对应的确切指纹：

- 暂存写入或自定义因子的结果，确认 `result`。
- 授予网络的租约，确认 `network`。
- 账本写入，确认 `data_layer`。

不记录结果且网络关闭的只读调用，无需效果批准。有人值守的请求可以请求批准。缺少批准的后台请求会被拒绝。

修改清单或任何列出的源文件，都会改变指纹。此时须重新验证、更新固定的指纹，并由你确认新指纹。之后才能记录结果，或使用其他需要批准的效果。批准只涵盖它所列出的效果。

## 接入一个数据源 {#add-a-source-of-data}

只有当提供方的回答需要你自己的代码才能读取时，才需要写数据源。这不是入门的地方。

数据源只有一份声明和一个函数。声明说明每行是什么，以及要请求哪些地址。函数负责请求，并把数据行交回。服务掌握地址、请求速率、用量上限和你的密钥，因此它们都不取决于函数做什么。

```powershell
alphalattice --workspace "<dir>" plugin new my-prices --kind data
```

这会生成一个数据源，它原样就能通过 `plugin verify`，并在 `recorded.json` 中附一份虚构的回答。改三个文件，然后录制并验证：

1. 在 `plugin.json` 中，按下表填写 `source`。
2. 在模块中编写 `fetch(ask, get)`。
3. 在 `sample.json` 中写明提供方持有的几个名称，以及一段较短的日期区间。若是行情，选一家发生过拆股的公司，并选包含该拆股的日期。

```python
def fetch(ask, get):
    rows = []
    for name in ask.names:
        body = get(
            "https://api.example.com/daily",
            symbol=name.lower(),
            start=ask.first_day,
            end=ask.last_day,
        )
        if body is None:  # the provider does not hold this name
            continue
        for bar in body["bars"]:
            rows.append(
                {
                    "name": name,
                    "day": bar["date"],
                    "open": bar["o"],
                    "high": bar["h"],
                    "low": bar["l"],
                    "close": bar["c"],
                    "volume": bar["v"],
                    "split": bar["split"],
                    "dividend": bar["dividend"],
                }
            )
    return rows
```

`get(url, name=value)` 返回提供方 JSON 的内容；若类型不是 JSON，则返回其文本。声明了 `pages` 时，它会自行读取每一后续页，然后返回所有页的列表。登录页、限流、重定向，以及任何不构成答案的回应，都会让本次运行以具体名称结束，因此函数无需自己判断。数字按提供方的原样返回，不做填充、调整或删除。

```powershell
alphalattice --workspace "<dir>" plugin record my-prices
alphalattice --workspace "<dir>" plugin verify my-prices
```

`plugin record` 是唯一在启用数据源之前请求真实地址的一步。它会先列出这些地址，需要工作区的网络已开启，并把回答写入 `recorded.json`，其中不含密钥。`plugin verify` 从该文件重新运行函数，从不联网。然后按上文用指纹启用它。

把要请求的内容按 `sample.json` 的格式存入 `params.json`：名称、起始日和截止日。`plugin run my-prices --params "@params.json"` 会请你确认 `network` 和 `result` 对应的指纹，并在每个请求发出时重新读取工作区的网络设置。

### 你的密钥 {#the-persons-key}

密钥只属于它所发往的那一个主机，变量名就写明了这一点：`ALPHALATTICE_KEY_` 加上大写的主机名，点换成一个下划线，连字符换成两个下划线。`api.tiingo.com` 的密钥变量是 `ALPHALATTICE_KEY_API_TIINGO_COM`。

密钥由你在启动 AlphaLattice 的环境中设置，由此决定它可以发往哪里。数据源无法指定变量名，因此也无法索取其他机密。提供方自己的密钥变量名，例如 `TIINGO_API_KEY`，不会被读取。服务只把密钥加到该主机的请求上，函数看不到密钥。

### 文件与接口的条款 {#terms-for-files-and-endpoints}

对已配置的数据源，打开 `plugin.json` 中的 `source.terms.page`。

- 使用 `source.library.openbb.provider` 所指 OpenBB 供应商的条款，或插件 CCXT `candles` 调用中指定交易所的条款。
- 对于 AKShare，对照 `source.reach` 中声明的主机，查看上游网站上 `stock_zh_a_hist_tx` 和 `stock_history_dividend_detail` 的条款。
- 对于你自己的接口，使用其所有者的条款。
- 对于文件，查阅原始数据供应商的条款。

### 让库代为取数 {#let-a-library-do-the-asking}

<a id="libraries"></a>

如果已有的库能读取该提供方，数据源就无需取数代码。你只需写明这个库，再由我们的映射把库返回的内容转为数据行。随附三个库：

| 库 | 在本项目中的模块 | 读取的内容 |
| --- | --- | --- |
| [OpenBB](https://docs.openbb.co) | `openbb` | 其所含供应商和公共机构提供的行情、拆股、分红和时间序列 |
| [akshare](https://akshare.akfamily.xyz) | `akshare` | 上海、深圳和北京交易所的日行情、拆股和分红 |
| [ccxt](https://docs.ccxt.com) | `ccxt` | 加密货币交易所的日线 |

在 `plugin.json` 的 `source` 中加入 `library`，并把模块写成这一行：

```python
from alphalattice.protocols.plugin_contract.openbb import fetch
```

OpenBB 的声明写明供应商及其标准模型。所有供应商共用同一张映射表，因此换一个供应商只需改这几行，无需写代码：

```json
"library": {
  "packages": ["openbb-core==2.0.1", "openbb-fred==2.0.0"],
  "sends_by": "python",
  "openbb": {"provider": "fred", "model": "FredSeries"}
},
"key": {"host": "api.stlouisfed.org", "name": "fred_api_key", "location": "library"}
```

akshare 的模块给出同样的 `fetch`，但其 `actions` 要声明为 `apart`。ccxt 的模块则指明交易所：

```python
from alphalattice.protocols.plugin_contract.ccxt import candles


def fetch(ask, get):
    return candles(ask, get, "kraken", at_once=300)
```

交易所没有的交易对，或它没有回答的某一天，都没有对应的数据行。

```powershell
alphalattice --workspace "<dir>" plugin library my-prices
```

这一命令只向 PyPI 查询库的要求，不安装任何东西。它给出一个需要你决定的问题：哪些软件包、体积多大、会访问哪些主机。你同意后，加上 `--confirm PLAN`（即该命令给出的计划）、`--person-said` 和 `--asked` 再运行同一命令，即可按这些确切版本装入一个位于数据根目录下的环境。它绝不会装入 AlphaLattice 自己的环境。声明了相同软件包的数据源共用这个环境。

库在自己的进程中运行。该进程只能访问 `reach` 中的主机。它的连接数、字节数和秒数都经过一道计数网关，并受 `limits` 约束。

密钥只交给这个进程：由 `location` 为 `library` 的 `key.name` 设置传入，并从每条错误和缓存的回答中被删去。接收密钥的库，其 `reach` 中只能有该密钥所属的主机。工作区网络关闭时，不会启动任何库进程。

通过原生代码发送请求的库，若忽略了所给的代理，就能绕过这道网关。请把它声明为 `native`。这样，询问时会先告诉你，然后才会安装任何东西。

### 读取你自己的文件 {#read-a-file-of-your-own}

你自己的 CSV 也是数据源。它不请求任何地址，也不发送任何内容。用文件路径代替地址，并在 `columns` 中写明文件的哪一列对应我们的哪一列（我们的列名在前）：

```json
"source": {
  "serves": "prices",
  "names": "tickers as in the file",
  "file": "C:/Books/Mine/prices.csv",
  "answers": "text/csv",
  "columns": {"name": "Ticker", "day": "Trade Date", "close": "Adj Close", "volume": null},
  "public_on": "close",
  "may_change": "never",
  "market": {"calendar": "XNYS", "currency": "USD"},
  "prices_are": "split_adjusted",
  "volume_is": "shares",
  "actions": "none"
}
```

它的模块只有一行：

```python
from alphalattice.protocols.plugin_contract.csv_file import fetch
```

`columns` 对所有数据源都适用，因此 `fetch` 可以原样交回提供方的数据行。没有列出的列按我们的名称对应。`null` 表示文件没有该列，例如没有成交量。日期写成年在前，如 `2026-08-03`。

文件必须在本机。在 Windows 上，网络共享中的文件不会被读取。在其他系统上，你已挂接的文件夹视为本机。

### 查询数据源带来的内容 {#ask-what-your-sources-brought}

<a id="ask-your-sources"></a>

无论数据从哪里来，行情和时间序列都用同样的列查询：

```powershell
alphalattice --workspace "<dir>" data ask "SELECT source, symbol, day, close, currency, prices_are FROM source_price ORDER BY symbol, day"
```

| 视图 | 一行是 |
| --- | --- |
| `source_price` | 一个来源、一个名称、一个交易日：价格、成交量及其所代表的内容、当日的拆股或分红、货币、`prices_are`，以及它公开的时间。 |
| `source_value` | 一个来源、一个序列、一个交易日和一次发布：数值、单位、公开的时间，以及之后被哪次发布取代的时间。 |
| `source_row` | 任何格式都无法描述的行，以 JSON 保留该来源自己的列。 |

对同一个 SELECT 语句加上 `data take`，即可导出数据行。`data show` 列出各列。因子、模型和策略研究仍然使用工作区已准备好的市场数据。这些视图只用于查看或导出自定义数据源的数据行。

- **来源在这些列之外的内容**放在 `beside` 中，保留其自己的名称。按 `split` 和 `dividend` 放在 `beside_action` 中，与价格区分开。没有的内容留空。
- **两个来源不会在你不知情时被并排比较。** 若你所问的几个来源复权方式不同，或计价货币不同，回答会注明各自是哪一个。
- **来源事后更正的行**只保留一条，使用最新的数值，并附上 `corrected`，以及带来这些数据的那次读取的时间 `read_at`。某天的拆股或分红被更正，或在价格之后才得知，同样只保留一条。若之后的读取覆盖了同一名称和日期，却省略了价格、拆股或分红，则该值为空，`ended_at` 给出那次读取的时间。请依据 `known_day` 来判断。
- **同一名称出现在两个市场**是两件不同的事，`market` 用来区分它们。
- **表单不接受的行**会被排除。本次运行的回答会写明该行的日期、它所含的内容和原因。尚未结束的交易日也在其中。若错误出在数据源自身，`plugin verify` 会失败。
- **一条行情记录（bar）只代表一天。** 更短的记录暂不支持：日期带小时的价格，或 `bar` 不是 `1d` 的价格，会被排除并注明原因。

### 接入自己的数据库 {#read-a-database-of-your-own}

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

#### 数据库读取受拒时 {#database-read-refusals}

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

### 删除一个来源 {#forget-a-source}

```powershell
alphalattice --workspace "<dir>" source forget my-prices
```

该命令会说明这个来源带来了多少个文件（其中包括 `recorded.json` 里的样例），以及有多少份备份保存着它们，并请你确认。这个问题带有它自己的标记，你的同意只对这一个问题有效。

同意后，该来源带来的每一行都会从工作区和每一份备份中删除。每份备份本身仍可还原。为它安装的库也一并删除，除非有其他数据源在用。由这些数据行算出的结果会保留，该来源的声明和代码也保留。

### 数据源声明的字段 {#what-a-source-declares}

| 字段 | 含义 |
| --- | --- |
| `serves` | `prices`（行情）或 `series`（序列）。 |
| `names` | 用一句话说明名称在该来源中怎样写。 |
| `market` | 对行情而言：`calendar` 是 exchange_calendars 包中的代码，如 `XNYS`、`XSHG` 或 `24/7`；`currency` 为货币。 |
| `prices_are` | 对行情而言：`raw`（未调整）、`split_adjusted`（已按拆股调整），或 `adjusted`（拆股和分红都已调整）。 |
| `volume_is` | 对行情而言：`shares`（股）、`lots`（手）、`coins`（币）或 `money`（金额）。 |
| `actions` | 对行情而言：拆股和分红随每个价格给出（`with`），或在另一次调用中给出（`apart`，此时 `ask.part` 为 `actions`），或完全不给（`none`）。取值为 `none` 时，价格只供查看：其中的拆股会被读作下跌，每个回答都会注明这一点。 |
| `public_on` | 数值何时公开：`close`（当日收盘时），或当日之后的若干天。对序列而言，为该行自己的 `public` 日（`field`）。 |
| `may_change` | `never`，或 `versions`（提供方会修订数值）。 |
| `columns` | 来源的哪一列对应我们的哪一列，我们的列名在前。 |
| `file` | 你自己的 CSV，写完整路径。它代替 `reach`、`pace` 和 `terms`。 |
| `unit`, `currency` | 对序列而言：其数值代表什么。若没有名为 `unit` 或 `currency` 的列，就在此声明。`unit` 是 2 到 32 个字符的名称，用小写字母和下划线，如 `count`、`percent` 或 `index_points`；符合这一形式的名称都会被接受。金额类须同时写明货币。未声明单位的序列，保留在它自己的列中。 |
| `zone` | 对序列而言：其 `public` 日期和时间所用的时区，如 `America/New_York`。若不写，则一个日期要在各地都结束后才算公开；没有自身时区的时间会被拒绝。 |
| `reach` | 被请求的确切主机，走 HTTPS。不接受通配模式。 |
| `pace` | 每秒最多请求次数，范围 0.01 到 50。若多个数据源同时请求同一主机，最慢的速率对所有这些数据源生效。 |
| `key` | 你自己的密钥：它发往 `reach` 中的 `host`（只有一个主机时可省略），以及发送时所用的 `name` 和 `location`（`query`、`header` 或 `cookie`）。库的密钥，其 `location` 为 `library`，它的主机则是整个 `reach`。 |
| `library` | 负责请求的库（如有）：其 `packages`（每个都固定为一个确切版本）、所需的 `python`、`sends_by`（`python` 或 `native`）。对 OpenBB 还有 `openbb`，其中含 `provider`、`model`，以及在 `asks` 中另行请求的内容。 |
| `answers` | 每个回答的类型，未声明时为 `application/json`。 |
| `absent` | 表示名称未被持有的状态码，未声明时为 404。绝不可为 401、403、407 或 429，它们表示密钥错误或请求过多。 |
| `no_value` | 提供方在数值缺失处写入的内容，如 `"."`。 |
| `pages` | 如何请求下一页，用 dlt 的说法：`offset`、`page_number`、`cursor`、`json_link`、`header_link` 或 `header_cursor`。 |
| `limits` | 单次运行的用量上限：`requests`、`bytes` 和 `seconds`。 |
| `terms` | 提供方的条款：其 `page`，以及 `may_keep`（其数据行能否保留）。你自己的数据源与其他数据源一样被保留，其条款由你和提供方之间约定。 |

行情的数据行含 `name`、`day`、`open`、`high`、`low`、`close` 和 `volume`；若拆股和分红随价格给出，还含 `split` 和 `dividend`。序列的数据行含 `name`、`day` 和 `value`，以及 `public`（一个日期或一个时间，在 `public_on` 为 `field` 时使用）。两者都可以各自带上 `currency`；序列可带 `unit`，行情可带 `bar`。服务会为每一行加上它公开的时间。

一次运行带回的内容与工作区一起保存，记在该数据源的名称和指纹之下，每种数据行一个文件。回答会显示前几行，以及读取它们的 SELECT 语句。数据源变更或移除后，这些行仍然保留。

`plugin list` 会注明这些数据是否已不再更新，给出该数据源最后带来数据的那一天。若变更有记录，还会给出自哪一天起不再更新。工作区的**数据**页列出每一类数据、它的归属、以及数据保留到的最后一天（`through`）。记录种类之前保存的数据行，保留在 `source_row` 中。没有任何因子、模型或策略读取这些行。

### 数据源被拒绝时 {#when-a-source-is-refused}

| 代码 | 处理方式 |
| --- | --- |
| `task_control.source_request_invalid` | 用一个地址和普通的查询值调用 `get`。 |
| `task_control.source_host_refused` | 只请求 `reach` 中的主机，并使用 HTTPS。 |
| `task_control.source_redirected` | 请求它被重定向到的地址，并把该主机写入 `reach`。 |
| `task_control.source_rate_limited` | 降低 `pace`，稍后再运行。 |
| `task_control.source_status_refused` | 更正请求。表示名称未被持有的状态码，应写入 `absent`。 |
| `task_control.source_type_refused` | 它可能是登录页。更正请求，或更正 `answers`。 |
| `task_control.source_limit_reached` | 少请求一些，或提高 `limits` 中的上限。 |
| `task_control.source_network_closed` | 由你打开工作区的网络。`network show` 会说明由谁决定。 |
| `task_control.source_key_absent` | 在启动 AlphaLattice 的环境中，把它所指的变量设为你给该主机的密钥，密钥至少 8 个字符。 |
| `task_control.source_unreachable` | 再运行一次。系统不会自行重新请求；若再次出现，请检查地址。 |
| `task_control.source_library_absent` | 读取该数据源的库未安装在本机。运行 `plugin library`：它会说明该库从 PyPI 取得什么，并在你同意后安装。 |
| `task_control.source_library_replanned` | 询问之后，安装计划已经改变。请重新运行 `plugin library`，并就它现在给出的计划作答。 |
| `task_control.source_library_unmade` | uv 找不到这些软件包或无法安装，其最后的输出见回答。更正 `library.packages`，或再运行一次。 |
| `task_control.source_library_failed` | 读取该数据源的库会说明出错的原因。更正所请求的内容或密钥，或稍后再运行。 |
| `task_control.source_not_recorded` | 重新运行 `plugin record`，然后验证。若 `recorded.json` 是链接，请先由你自己删除它。 |
| `task_control.source_row_not_asked` | 只返回 `ask` 中的名称和日期。 |
| `task_control.source_rows_invalid` | 每一行都返回它必须有的列，每个名称和日期只出现一次。更正回答中指出的内容，或 `columns` 说明的列对应关系。 |
| `task_control.source_file_unread` | 在 `file` 中写出本机上一个存在的 CSV 的完整路径。 |
| `task_control.source_market_unknown` | 为 `market.calendar` 填写该软件包所有的代码。 |
| `plugin_verify.source_empty` | 在 `sample.json` 中写出提供方所持有的内容，然后重新录制。 |
| `plugin_verify.changed_form_accepted` | 按名称读取必须存在的内容，绝不使用默认值。 |
| `plugin_verify.key_recorded` | 删除 `recorded.json`，然后重新录制。 |
| `plugin_verify.market_closed` | 写明价格所用的市场，并按该市场的算法给出每一天。 |
| `plugin_verify.split_contradicts` | 更正 `prices_are`，或请求它所声明的价格。 |

若录制中没有拆股，验证通过时会在 `unproved` 下列出 `splits`。这表示目前还没有证据证明 `prices_are` 为真。

## 安装 Evidence 数据源插件 {#installed-evidence-sources}

在发行包的 `pyproject.toml` 中，把已安装的数据源登记到 Evidence 入口点组下：

```toml
[project.entry-points."alphalattice.evidence_sources"]
"acme.archive" = "acme_archive.source:read"
```

发行包要附带 `acme_archive/plugin.json` 和所有声明的源文件。入口点指明可调用对象。清单提供模式、离线租约，以及相对于 `acme_archive` 的源文件路径。

`read(params, context)` 接收审查中按顺序排列、带版本的读取记录，以及服务为每个单元准入的材料。它在每个单元的发行方和截止日范围内做选择。它按相同的顺序为每个单元返回一个结果，并附上该单元所提供材料的引用。服务会通过各自的 Evidence 负责方，核验并发布每个单元。已安装的记录数据源即用此契约处理本地的记录文件。

内置的 SEC EDGAR 数据源在受保护的子进程中选择公告，并规范化 Companyfacts。服务执行 SEC 的同意和限制，获取已准入的资源，并提交每份公告。

用户安装的入口需要工作区的指纹固定，以及你对记录结果的批准。Evidence 租约使网络保持关闭。

## 插件能导入什么，运行时受什么约束 {#imports-and-runtime-guards}

插件只能从 Python 标准库、已安装的环境，或清单中声明的插件文件导入。使用运行该插件的环境中已有的依赖。未声明的工作区辅助模块，以及只存在于该环境之外的模块，都在导入边界之外。把所有计算放在 `run` 中，不要启动子进程，也不要 fork。

在 macOS 上，这些防护是尽力而为的。它们使用 Python 审计和导入检查、POSIX 的 CPU 与打开文件数限制、重定向的主目录和临时目录，以及带采样驻留内存的受监管进程组。只运行你信任的代码。这些防护只能拦住无意的违规，对恶意代码不构成安全边界。

## 验证未通过时怎么改 {#verify-failures}

| `failed.code` | `failed.check` | 处理方式 |
| --- | --- | --- |
| `plugin_verify.name_invalid` | `schema` | 选择符合脚手架命名规则的名称。 |
| `plugin_verify.manifest_invalid` | `schema` | 以生成的清单为范本，检查效果、租约、模式、入口和列出的文件，并把文件保留在插件目录之内。 |
| `plugin_verify.sample_unreadable` | `schema` | 在插件文件夹内的 `sample.json` 中写入一个可读的 JSON 对象。使用直接路径。 |
| `plugin_verify.sample_invalid` | `schema` | 让样例的键和值类型与 `input_schema` 一致，或更正声明。 |
| `plugin_verify.output_invalid` | `schema` | 返回与 `output_schema` 相符的 JSON 对象，或更正声明。 |
| `plugin_verify.import_outside_environment` | `schema` | 使用已安装的模块，或把辅助文件列入清单。 |
| `plugin_verify.failed` | `schema` | 修正报告出的异常，或返回可序列化的回答。用已安装的 CLI 运行 `plugin verify <name>`，即可重复生成的测试所做的检查。 |
| `plugin_verify.network` | `network` | 从已验证的计算中去掉网络调用，改用所给的输入。验证始终禁用网络。 |
| `plugin_verify.subprocess` | `network` | 在插件进程中完成工作，不要启动或 fork 子进程。 |
| `plugin_verify.write_outside_staging` | `write_outside_staging` | 返回回答，并把所有文件写入都保留在 `context.staging_dir` 之内，使用直接路径。 |
| `plugin_verify.nondeterministic` | `deterministic` | 按所给输入，以稳定的顺序和类型作答。从结果中去掉时钟、未设种子的随机数和无序迭代。 |
| `plugin_verify.memory_cap` | `memory_cap` | 把运行占用的字节数与租约声明的字节数比较，拒绝信息会写明这两个数。减少内存占用，或在 `plugin.json` 中提高 `lease.memory_bytes`。 |
| `plugin_verify.timeout` | `memory_cap` | 减少运行时间，或为所需的工作量提高 `lease.timeout_ms`。 |
| `plugin_verify.cancel_unproved` | `cancel` | 重新验证。若反复出现，请报告那个无法观察受保护运行的系统。 |
| `plugin_verify.cancel_slow` | `cancel` | 去掉在 `run` 结束后仍在运行的线程、进程或原生工作。 |
| `plugin_verify.look_ahead` | `look_ahead` | 每个值只由该交易日及之前的交易日推导。去掉居中窗口、未来位移和整段切片的归一化。 |
| `plugin_verify.look_ahead_unproved` | `look_ahead` | 样例至少给出四个交易日，并使股票数量与之不同。原样返回所给日期，每个日期输出一行。 |
| `task_control.plugin_guard_unavailable` | `schema` | 在可用标准 CPython 审计钩子的环境中运行。 |
| `task_control.plugin_confinement_failed` | `schema` | 重新运行。若防护仍无法启动，请报告该系统。 |
| `task_control.plugin_staging_unlabelable` | `schema` | 在 Windows 上，以拥有工作区文件夹的账户运行，且该账户有权更改其权限。 |
| `task_control.plugin_staging_label_uncleared` | `schema` | 在 Windows 上，以拥有工作区文件夹的账户运行，且该账户有权读取并更改其权限。 |
| `task_control.plugin_staging_unentered` | `schema` | 把工作区移到更短的路径下，或启用 Windows 长路径。 |
| `task_control.plugin_staging_unproved` | `schema` | 把工作区暂存文件夹中的链接换成文件夹，然后重新运行。 |
| `task_control.plugin_child_unanswered` | `schema` | 重新运行。若子进程仍在没有有效回答的情况下退出，请报告该系统。 |

回答中没有 `failed.check` 时，说明拒绝发生在验证给出回答之前，请使用该命令的拒绝代码。`local_client.plugin_unavailable` 表示 CLI 缺少插件命令的绑定。意外的文件或数值错误，即使出现在 Verify 命令上，也可能带有共享的 `plugin_new.refused` 事件前缀。

列出和运行内置能力，见 [CLI](cli.md#installed-capabilities)；其他扩展方式，见[扩展](extending.md)。
