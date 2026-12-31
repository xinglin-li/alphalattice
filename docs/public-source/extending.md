# Add to your workspace

You can add a data source, a factor, a strategy, or a model to your own workspace. Open a workspace that is already set up and run the examples from its folder. Use an unused name if you already made one of these examples.

## How do I add a data source?

“Add the prices.csv file from my computer as a data source.”

You can query or export the prices after the source is set up. These commands create and check a sample source.

```powershell
alphalattice --workspace . plugin new ex-p --kind data
alphalattice --workspace . plugin verify ex-p
```

The check shows `PASSED` after replaying the saved sample response.

For your own provider, follow [Add a data source](https://alphalattice.dev/docs/extend/data-source/) to connect, review and enable it.

## How do I add a factor?

“Build a factor that divides the last month's traded value by the last year's. See whether it predicts next month's returns.”

These commands write down the steps, then make the measure and test it against later returns, on any list.

```powershell
$rows = 'SELECT symbol, day, sector, close, volume FROM price'
$ask = '[{"do":"sort","by":"ts_sum(close*volume, 21) / ts_sum(close*volume, 252)","outcome":"after_21"}]'
Set-Content steps.json $ask
alphalattice --workspace . analyze table $rows --steps '@steps.json'
```

The answer says whether the measure ranked stocks as their next month did, whether chance would explain that, and what limits the result.

If the daily update should work the factor out, add it to your workspace. These commands create and check a sample factor.

```powershell
alphalattice --workspace . plugin new ex-f --kind factor
alphalattice --workspace . plugin verify ex-f
```

The check shows `PASSED` after testing the sample factor.

See [Add a factor](https://alphalattice.dev/docs/extend/factor/) to test whether your measure helps predict returns.

## A strategy of your own

“Write a strategy that gives every stock on my list the same weight.”

You get a strategy file for your list. Create and check it with these commands.

```powershell
alphalattice --workspace . strategy new ex-strategy
alphalattice --workspace . strategy check ex-strategy
```

The check shows `PASSED` and summarizes the holdings on 12 sample days.

See [Add a strategy](https://alphalattice.dev/docs/extend/strategy/) to change the trading rules, then [test the strategy](https://alphalattice.dev/docs/research/strategy/). See [Compare strategy versions](https://alphalattice.dev/docs/research/versions/) to test several versions together.

## A model of your own

“Train a model on these factors to predict next month's returns.”

You get a model that scores stocks from factors. These commands create and check a sample model.

```powershell
alphalattice --workspace . model new ex-model
alphalattice --workspace . model check ex-model
```

The check shows `PASSED` and reports how many stocks the model scored on the sample days.

See [Add a model](https://alphalattice.dev/docs/extend/model/) to change the scoring rule and test it against later returns.

## What terms apply to my data source?

Check that your provider allows the access, use and exports you intend. Review which sites the source will contact before enabling it. If it needs a key, enter the key on your own computer. See [Sources and terms](third-party-and-data.md) for the sources AlphaLattice includes.

To test scores you already have, use [a score file](https://alphalattice.dev/docs/extend/data-source/#scores).

<a id="source-owners-and-expected-changes"></a>
<a id="start-from-a-tables-column"></a>
<a id="let-it-learn-from-past-days"></a>
<a id="research-its-days-with-your-own-tools"></a>
<a id="judge-it-on-another-list"></a>
<a id="hong-kong-names"></a>
<a id="judge-it-beside-its-own-list"></a>
<a id="judge-several-versions-at-once"></a>
<a id="put-it-to-work"></a>
<a id="workspace-limits-on-paper-trades"></a>
<a id="add-a-tool"></a>
<a id="a-record-of-a-method"></a>
<a id="formula-extension"></a>
<a id="alpha-model-extension"></a>

## Where is the full reference?

See the [workspace extension reference](verification/extending-workspace.md) for file formats, strategy and model interfaces, list selection, limits, and built-in extensions. Use historical data in a backtest or model test to evaluate performance.
