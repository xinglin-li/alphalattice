# Data source and installation reference
AlphaLattice is Apache-2.0. Software, models and data retain their terms; [NOTICE](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE) lists included material and separately installed model licenses.

## Commercial use

Yes. The Apache-2.0 license lets anyone use AlphaLattice for commercial work, change it and pass it on, free of
charge, as long as the license and its notices stay with it. It gives no right to the data. Yahoo Finance and
every other source have their own terms, which may not allow commercial use, so read them first.

## Network and installation

The [agent guide](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md) owns first-use authority and [your choices](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides). Acquisition starts closed, except that a [question that names its companies](../guide/handbook/privacy.md#a-question-that-names-its-companies) reads their public data for that question alone; `ALPHALATTICE_NETWORK_DISABLED=1` forces it offline; calculations stay offline. Installation's `--network` consent is separate from workspace authority, and the override still holds the download offline. Local import accepts held pinned files.

Each outbound request has a timeout and a source-specific list of HTTPS hosts. When a request follows a redirect, it checks the new destination before connecting. The list covers Yahoo Finance, Market History, Wikipedia, SEC EDGAR, Federal Reserve H.10 rates and Hugging Face sources, including the Hub's file-delivery hosts. The product's local Host remains reachable while outbound networking is disabled.

## Local retrieval models

Evidence retrieval runs on the Host's retrieval store, which uses two packs: a static encoder and an English reranker. Setup (`--install retrieval-store`) fetches their pinned files from `https://huggingface.co/<repository>/resolve/<revision>/<file>` and verifies their hashes. Setup installs only the retrieval store; it refuses the earlier recipes' names.

| Repository | Pinned revision | Estimated bytes | License |
| --- | --- | ---: | --- |
| `hotchpotch/bekko-static-embedding-v1` | `c18167b8f244c1bc6de21ce9b710bac8a29c4615` | 108,305,839 | MIT |
| `cross-encoder/ettin-reranker-17m-v1` | `9e4aa35321a6dd1a43ca313f500c4b4f7cfb5cc6` | 20,976,635 | Apache-2.0 |

Verified packs are reused, and interrupted installations resume their staged files. On Windows, `%LOCALAPPDATA%/AlphaLattice/models` is the default store. `ALPHALATTICE_MODEL_STORE` or `--store` changes its location, and a store packs were installed into is remembered in the data root's `model-store.json`, which any session the Host serves may write, so later runs find it without the variable. A pointer an earlier version wrote in the user's home (`~/.alphalattice/model-store.json`), and the older platform-store pointer, are still read when the data root holds none. Workspaces share linked pack files. Locked Python packages install during setup and keep their own licenses.

## Yahoo Finance

The US profile uses `yfinance`, USD, the `XNYS_XNAS` calendar and split-adjusted daily prices for current-universe research, kept with their corporate actions.

| Acquired | Provider call | Timing |
| --- | --- | --- |
| Daily OHLCV, adjusted-close observations and corporate actions are acquired for admitted listings. The same provider serves requests for other US-listed symbols when it has data for them. | `yfinance.Ticker(...).history(...)` supplies observations and adjustment history. | The Host fetches during preparation and maintenance, or when asked for a symbol whose prices are missing. Preparation and maintenance need the workspace's network; a question that names the symbol is enough for its own prices, unless you have turned the network off. |
| SPY prices and adjustment history provide the market reference. | The market-reference maintainer uses the same provider. | Acquisition occurs in maintenance, when the SPY reference is refreshed. |
| Current Sector labels use `sector` and `sectorKey`. | `yfinance.Ticker(...).get_info()` supplies the labels. | Acquisition occurs when the Sector reference is absent or its refresh is due. |

Yahoo's [terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) cover automated collection and commercial reuse. For business, [connect an authorized source](https://alphalattice.dev/docs/extend/data-source/). Observations are stored in your workspace. Sector labels are current observations rather than historical GICS. Current membership and historical backfill do not establish a survivorship-free point-in-time universe.

On a half day in Hong Kong, the eve of Christmas, New Year or the lunar New Year, Yahoo's close comes from before the closing auction and can differ from the exchange's. We could check eleven closes on two such days: nine differed, by up to 0.7%. A hundred closes on ten ordinary days all agreed. An answer that reads such a day names it.

## Market History

When Yahoo Finance temporarily fails on a price question about US shares, the Host sends the requested symbol, and nothing else, to `getmarkethistory.com`. A question that names the share is enough for this, as it is for Yahoo; with the network off, nothing is sent.

This keyless request retrieves up to 100 recent daily bars. The Host keeps their closes separately. A close is the last regular-session trade, can differ from the official close by a few tenths of a percent, and arrives the following morning. [Market History's data terms](https://getmarkethistory.com/docs/can-i/) allow storage and private research. Raw data may not be redistributed.

## Wikipedia membership

Preparation and due maintenance capture the union of three current tables with `httpx`; readiness reads fetch nothing:

| Index | Source |
| --- | --- |
| S&P 500 | [List of S&P 500 companies](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) |
| NASDAQ-100 | [List of NASDAQ-100 companies](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) |
| DJIA | [List of Dow Jones Industrial Average companies](https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies) |

The five-minute trial fetches no membership. Its list ships with the release: the whole Nasdaq-100, every common-equity holding in the [Invesco QQQ Trust's Form NPORT-P for 2026-09-30](https://www.sec.gov/Archives/edgar/data/1067839/000106783926000035/0001067839-26-000035-index.html), public from 2026-11-30. The filing names securities without tickers, so a ticker is often worked out from the issuer's name.

Records keep the URL, retrieval time, response hash and membership evidence. Wikipedia text is under CC BY-SA 4.0 and GFDL. Reuse credits authors with a source link. Captured membership and its URLs remain local without redistribution.

## SEC EDGAR filings

Admitted live Evidence uses `httpx` to read `https://www.sec.gov/files/company_tickers.json`, `https://data.sec.gov/submissions/CIK<10-digit-CIK>.json` and selected bodies under `https://www.sec.gov/Archives/edgar/data/`. A later review first asks the SEC's own full-text search, by company number and date, which of its companies filed since their lists were last read, and reads the lists of those companies only. A search of filings (`evidence search`) reads the same full-text search at `https://efts.sec.gov/LATEST/search-index`, with the phrases, dates and company numbers of your question in the address, and each found filing's header; `evidence quote` reads at most 25 of those filings. Asked of one company by name, the same command reads the text of up to three of its filings, or of up to five annual reports for the years named, and no header. Explicit XBRL requests use `https://data.sec.gov/api/xbrl/companyfacts/CIK<10-digit-CIK>.json`.

A company that moves under a new parent or to another state files under a new number, and its earlier years stay under the old one. The [list of such moves](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/evidence/alternative_evidence/sources/issuer-successions.json) ships with the release, each with its day and the SEC's notice, and the company's figures, reports and filing searches follow it: ExxonMobil's years before July 2026 are its own. The list draws on the 1,500 largest companies in the SEC's ticker file; a move it lacks leaves that company's earlier years out. The review of a day's filings reads each number the company used in its 30 days.

Requests use the [project's declared SEC contact](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/evidence/alternative_evidence/sources/sec-contact.json). An operator who needs a different contact can set `SEC_USER_AGENT` to a contact containing `@`. Requests to the SEC start at most five per second, with at least 0.2 seconds between starts; the limit applies per host across all clients in one process. Response and attempt caps, delayed retries for 429 and server errors, and allowed-path checks apply.

Live admission requires source consent and workspace network authority. The SEC's list of a company's filings and its file of reported figures are read when a question names the company and asks what it has reported or filed; so is the text of the few filings quoted when it asks what they say, for that answer alone. Otherwise Evidence uses its recorded package offline. Reused filings require no fresh acquisition. A review takes the filings the SEC had accepted by its reading cutoff. AlphaLattice grants no license to user-supplied official documents.

## Cost and scope

Built-in acquisition and retrieval use no paid data feed or hosted model service. Product paths have no billing step. Access to Claude Code or Codex is separate. [Data and care](../guide/handbook/data-and-care.md) covers storage and recovery.

## Federal Reserve H.10

The product compares Yahoo currency marks with the Board of Governors' [daily H.10 exchange rates](https://www.federalreserve.gov/releases/h10/). It requests the public CSV from [the Board's Data Download Program](https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H10) with no key. The [Board's copyright policy](https://www.federalreserve.gov/disclaimer.htm) asks that users cite the Board and distinguishes materials credited to other sources.

## Hong Kong Exchanges and Clearing

AlphaLattice reads Hong Kong board-lot sizes and stock stamp-duty flags from a workbook you provide. Open the [Securities List workbook](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx) in your browser and save it as `data/ListOfSecurities.xlsx` in the workspace. AlphaLattice reads the local file for that workspace during Daily and standalone data updates. Where the recorded terms for the fill date do not give a board lot, the result reports that orders are sized in single shares and stock stamp duty applies. If an update cannot open the workbook, close it in Excel and retry. Replace a workbook the update reports as invalid.
