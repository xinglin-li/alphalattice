# Privacy

## Is my data sent anywhere?

AlphaLattice sends nothing to its makers. Your workspace, prices, research and backups stay on your computer. The app you use to talk to your agent has its own connection to its model. Data sources receive the details needed to fetch public data.

AlphaLattice sends nothing to a data source when the answer has current local data, while it computes a study, or while its network is off.

While the local Host serves this folder, the AlphaLattice plugin in Claude Code asks before a shell command would end programs by name or pattern. That command can stop the local service, its running work, and other programs of yours. The prompt is Claude Code’s own. The hook reads the command locally and leaves commands aimed at a process ID to the app’s usual permissions. If the hook fails, the app’s permissions continue to apply. In this release only Claude Code offers this confirmation.

<a id="workspace-network-and-consent"></a>
<a id="a-question-that-names-its-companies"></a>
<a id="what-it-still-asks"></a>
<a id="what-changed-in-0331"></a>
<a id="optional-trace-export"></a>

## What leaves my computer, and when?

- **Questions and context.** Your app sends them to its model with each chat. Use the app’s settings to stop it.
- **Public data requests.** [Data sources](third-party-and-data.md) receive them when your query names the data or you give consent. Turn off the workspace network to stop them.
- **Program files.** AlphaLattice downloads them from the [install sources](#connection-host-names) during installation or an upgrade. Stop the installation or upgrade to cancel the download.
- **Model files.** AlphaLattice downloads them from Hugging Face at first use after consent. Turn off the workspace network before the download starts.
- **Traces and metrics.** If you configure export, your receiver gets them. Clear the endpoints and restart the workspace service to stop sending them.

<a id="connection-host-names"></a>

<details>
<summary>Host names</summary>

- Data sources. Yahoo Finance uses finance.yahoo.com, query1.finance.yahoo.com, query2.finance.yahoo.com, fc.yahoo.com, guce.yahoo.com and consent.yahoo.com. Market History uses getmarkethistory.com. Wikipedia uses en.wikipedia.org. SEC EDGAR uses www.sec.gov, data.sec.gov and efts.sec.gov. Federal Reserve H.10 exchange rates use www.federalreserve.gov.
- Program files. alphalattice.dev serves the installer. GitHub (github.com) and PyPI (pypi.org) serve the release and packages. The installer uses astral.sh to fetch uv when it is absent and points to docs.astral.sh for help.
- Model files. Hugging Face uses huggingface.co and file delivery under hf.co.

</details>

A plugin you add uses the sources you authorize for it. Turning the workspace network off before the model download starts blocks the workspace download. A standalone model install requires its own network permission.

Public-data requests include symbols, company names, dates and search terms. Since 0.3.3.1, naming a company, fund or index permits AlphaLattice to fetch its public data for that answer. A prior refusal or a network setting you turned off still applies. If more than 20 named companies lack local prices, none are fetched. The answer and activity record show what was fetched and why. The permission expires with the answer.

Prices come from Yahoo Finance. During a Yahoo outage, only a US share's symbol is sent to Market History to obtain the daily close.

A question that names a company can fetch its SEC figures and filing list, and read the text of up to five of its filings to quote what they say. That text is not kept. Any other reading of filings, such as a review or a search across a list, requires separate consent.

AlphaLattice also asks before first use and daily updates, preparing a whole list, downloading a model outside first use, using your own or keyed sources, and exporting or sharing your material. See the [exact consent and trial rules](verification/telemetry-configuration.md#workspace-network-and-consent).

<a id="native-export-and-readings"></a>

<a id="what-does-my-agent-app-see"></a>

## Who can see my portfolio and research data?

Your portfolio is visible to anyone with access to the workspace files. Your agent app can send the questions you ask, tool outputs and any research data it reads, including your portfolio, to its model. The app's privacy terms govern that transfer. The app may also search the web on its own. AlphaLattice's workspace switch governs AlphaLattice's data access. Use the app's own controls to manage what it sends.

<a id="what-is-kept-of-your-agents-usage"></a>
<a id="separate-launch-counter"></a>

<a id="what-stays-here-and-for-how-long"></a>

## Does AlphaLattice record what I ask or what I use?

AlphaLattice's native session-usage reading never reads or stores session prompts or tool text. It keeps numerical usage, times and attribution in the workspace. Earlier readings and activity records remain when you turn reading off. See [usage and the separate launch counter](verification/telemetry-configuration.md#native-export-and-readings) for the fields and controls.

The local command history keeps permitted typed inputs. A script's saved file and output stay as long as their associated research, or seven days by default if they have no associated research. The copies are bounded and credentials are removed. See [local history and export details](verification/telemetry-configuration.md#optional-trace-export) and [local data and backups](data-and-care.md).

<a id="turn-the-network-off"></a>
<a id="privacy-controls"></a>

## How do I turn it off?

1. **Data requests and daily updates.** In **Settings**, turn off the workspace network, or say “Turn AlphaLattice's network off.” This stops SEC acquisition before its next request and turns off daily updates enabled at first use. An update already fetching data completes its current stage unless you cancel the task. AlphaLattice can continue from local data.
2. **Session-usage reading.** In **Settings**, turn off **Usage reading** for the workspace. It starts enabled. To turn it off only for this session, use the [session controls](verification/telemetry-configuration.md#privacy-controls). The app's own session storage is controlled by the app.
3. **Trace export.** If you configured export, remove the endpoints and restart the workspace service. The [export reference](verification/telemetry-configuration.md#optional-trace-export) lists the endpoint settings. The agent app's model and web connections have their own controls.
