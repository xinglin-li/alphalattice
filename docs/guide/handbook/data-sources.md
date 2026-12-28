# Data sources

What AlphaLattice reads, how to start, and what the last check found.


| Source and coverage | Access and first command | Last check |
| --- | --- | --- |
| <strong id="source-yahoo-finance">Yahoo Finance</strong><br>Daily prices, splits and dividends of US stocks.<br>Markets: US equities and ETFs<br>History: Varies by symbol | Key: No API key<br>Cost: The adapter uses an endpoint without a subscription<br>[Data terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html)<br>Start with: `alphalattice data take --names AAPL --fields close`<br>Approve workspace network access when prompted. | 2026-12-27 · Passed |
| <strong id="source-sec-edgar">SEC EDGAR</strong><br>Company filings and their full-text search.<br>Markets: US SEC registrants, including foreign filers<br>History: Varies by issuer and filing type. XBRL requirements began in 2009. | Key: No API key<br>Cost: No charge for public filings<br>[Data terms](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)<br>Start with: `alphalattice evidence search --file "question.yaml"`<br>Prepare a filing question and approve live access when prompted. | 2026-12-27 · Passed |
| <strong id="source-openbb">OpenBB</strong><br>Prices, splits, dividends and series from the selected provider.<br>Markets: Depends on the provider and model<br>History: Varies by provider and series | Key: Depends on the provider<br>Cost: Depends on the provider and plan<br>[Data terms](https://alphalattice.dev/docs/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>Start with: `alphalattice plugin new my-prices --kind data`<br>Declare the OpenBB provider, model and required packages in the plugin. | Not checked |
| <strong id="source-akshare">AKShare</strong><br>Daily prices, splits and dividends of Shanghai, Shenzhen and Beijing equities.<br>Markets: Mainland China equities<br>History: Varies by security and upstream feed | Key: No key in the shipped adapter<br>Cost: No subscription configured by the adapter. Upstream terms apply.<br>[Data terms](https://alphalattice.dev/docs/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>Start with: `alphalattice plugin new my-prices --kind data`<br>Declare AKShare in the source plugin. | Not checked |
| <strong id="source-ccxt">CCXT</strong><br>Daily open, high, low, close and volume from a selected exchange.<br>Markets: Crypto pairs on the selected exchange<br>History: Varies by exchange and pair | Key: No key for the public candles used here<br>Cost: Depends on the exchange's data terms<br>[Data terms](https://alphalattice.dev/docs/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>Start with: `alphalattice plugin new my-prices --kind data`<br>Declare CCXT and select the exchange in the plugin. | Not checked |
| <strong id="source-local-file">Local file</strong><br>Recorded daily bars, splits, distributions and adjusted closes if supplied.<br>Markets: The prepared workspace's market profile<br>History: Earliest session in each file | Key: None<br>Cost: No fee for reading a local file<br>[Data terms](https://alphalattice.dev/docs/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>Start with: `alphalattice serve --no-browser --detach`<br>Put one file per symbol in market-bars/ before starting the workspace Host. | Not checked |
| <strong id="source-own-endpoint">Your own endpoint</strong><br>Prices, corporate actions or a time series, as declared in the plugin.<br>Markets: As declared by the provider<br>History: As declared by the provider | Key: As required by the declared host<br>Cost: Depends on the provider<br>[Data terms](https://alphalattice.dev/docs/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>Start with: `alphalattice plugin new my-prices --kind data`<br>Declare the endpoint and response format in the plugin. | Not checked |


A check is a small sample of the source. Coverage and access depend on the provider. Follow the provider's terms.

## Add a source

Use the [data source plugin template](plugins.md#add-a-source-of-data) to declare coverage and access, provide a sample, and verify the plugin.

## Sources wanted

- Official index archives for dated constituent changes.
- Economic release archives for the values known on the original release date.
- Official filings outside the US for company reports and filing dates.
