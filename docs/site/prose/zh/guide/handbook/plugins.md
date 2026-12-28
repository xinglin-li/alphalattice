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

## 编写因子插件 {#scaffold-and-verify}

公式写不出的因子，可以用 Python 编写：

```powershell
alphalattice plugin new my-factor
alphalattice plugin verify my-factor
```

在生成的 `my_factor.py` 中修改 `run(params, context)`。它收到日期、收盘价和成交量，按相同的日期和股票顺序返回数值，缺失处返回 `None`。验证会运行两遍核对结果是否一致，并去掉最后三个交易日再算一遍，以确认没有用到未来的数据。验证全程断网。

未通过时，看回答中的 `failed.what` 和 `failed.change`：前者是问题，后者是修改方法。改好后重新验证。能用公式表达的因子，见[公式因子](formula-factors.md)。

## 启用和授权 {#enable-and-approve}

把验证返回的 `fingerprint` 写入工作区的 `plugins.toml`：

```toml
[enabled]
"my-prices" = "<verify 返回的 fingerprint>"
```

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
