# Data sources and terms

## Where do the data come from?

Price data come from Yahoo Finance, with Market History as the fallback for US shares. SEC EDGAR supplies public filings, and Wikipedia supplies index membership. A plugin you add uses the credentials and terms of its own providers. The access shown here needs no key. We checked the linked terms on 29 December 2026.

<a id="yahoo-finance"></a>
<a id="market-history"></a>
<a id="wikipedia-membership"></a>
<a id="sec-edgar-filings"></a>

| Source | What it gives, and its terms |
| --- | --- |
| Yahoo Finance | Daily prices, corporate actions, sector labels and exchange rates. Yahoo's terms restrict automated collection and commercial reuse. Read the [Yahoo terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) before use. For business, [connect a source you are authorized to use](https://alphalattice.dev/docs/extend/data-source/). |
| Market History | US daily closes when Yahoo Finance is temporarily unavailable. Internal research and operations are allowed. Sharing derived results is allowed if recipients cannot reconstruct the raw data in bulk. Raw data may not be redistributed under the standard license. [Market History terms](https://getmarkethistory.com/docs/terms) |
| Wikipedia | Current index membership. Reuse of article text follows the applicable license, generally CC BY-SA 4.0 and, where available, GFDL. Attribution is required under those licenses. [Wikimedia terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use) |
| SEC EDGAR | Public filings, filing lists and reported figures. The SEC permits access to and reuse of public EDGAR filings and SEC-created content. Automated requests follow SEC fair-access rules. [Reuse policy](https://www.sec.gov/about/webmaster-frequently-asked-questions) and [EDGAR access rules](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) |
| Federal Reserve H.10 | Exchange rates used to check Yahoo currency rates. The Board's public information may be copied and distributed unless otherwise indicated. The Board asks to be cited. [Federal Reserve terms](https://www.federalreserve.gov/disclaimer.htm) |
| Hong Kong Exchanges and Clearing | Download the [Securities List workbook](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx) in your browser to supply board-lot sizes and stamp-duty flags. If you leave it out, the list still works. AlphaLattice sizes orders in single shares and reports the fallback. |
| Hugging Face | Two model packs used for local filing retrieval. The packs carry their own MIT and Apache-2.0 licenses. [Model details](../../reference/data-source-details.md#local-retrieval-models) and [NOTICE](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE) |

<a id="network-and-installation"></a>
<a id="local-retrieval-models"></a>
<a id="cost-and-scope"></a>

## Do I pay for SEC filings or a monthly subscription?

Public SEC filings and reported figures are free to access. AlphaLattice and its built-in data and retrieval have no monthly fee. Your agent app may charge separately.

See the [data source reference](../../reference/data-source-details.md) for addresses, request limits, model versions and local storage. [Privacy](privacy.md) explains what each request sends and how to turn access off.

<a id="commercial-use"></a>

## May a business use it?

Yes. The Apache License, Version 2.0 permits commercial use of AlphaLattice under its terms. Data access, reuse and redistribution depend on each source's terms. Check that the relevant provider permits your intended use. For queries and exports, [connect a licensed source](https://alphalattice.dev/docs/extend/data-source/) to use in place of Yahoo Finance.

## Software license

AlphaLattice uses the [Apache License, Version 2.0](https://github.com/xinglin-li/alphalattice/blob/main/LICENSE). The license governs changes and redistribution, including the notices that must stay with redistributed copies. [NOTICE](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE) lists included third-party material and the licenses for separately installed models.
