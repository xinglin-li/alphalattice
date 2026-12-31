# Privacy

## Is my data sent anywhere?

By default your workspace, prices, research and backups stay on your computer, and AlphaLattice sends no analytics to its makers. This is what can leave:

| What is sent | To whom | When | Asked first | To stop it |
| --- | --- | --- | --- | --- |
| Your questions and what the agent reads, which can include your portfolio | Your agent app's model provider, not us | As the app works | The app decides | The app's settings, where it has them |
| Ticker symbols, with dates to Yahoo | Yahoo Finance, or Market History for a US ticker after some Yahoo failures | You name a company, fund or index whose prices are missing here or old, or you test or start a strategy file that names one | Naming it is the yes, for that answer. For a strategy file, the workspace network must already be on | Network off |
| Company IDs, dates and search words | The SEC | You ask about filings or reported figures, or for a review | Naming a company is the yes, for that answer. A review or a search over a list needs a yes given before, such as the daily one | Network off |
| A whole list's symbols, and a request for the public page that names an index's members | The symbols go to Yahoo Finance, the page request to Wikipedia | You prepare a list | Yes | Network off |
| Requests for prices, index pages and filings, for your lists and holdings | Yahoo Finance, Wikipedia, the SEC | First use, then daily. A short trial, for up to 24 hours | Once. Asking for the trial is its yes | Network off |
| A request for model files | Hugging Face | First use, or installing a model pack for a workspace | Yes | Network off before it starts |
| A request for program files | Our site, GitHub, PyPI, astral.sh | You install or upgrade, the plugin starts where its release is missing, or a data source's library is planned | You start it. The library's plan uses the workspace network, and its install asks | Stop the installer, or close the app. For a library, network off |
| Trace details and metrics, and content if you turn that on | A receiver you choose | After you set up trace export | You set it up | Clear its endpoints and restart the workspace service |
| A request for a page | The site a link leads to | You open the link | You open it | Leave it closed |

Network off is the workspace switch in **Settings**. It stops the workspace's new data requests. One already sent is not called back.

<a id="workspace-network-and-consent"></a>
<a id="a-question-that-names-its-companies"></a>
<a id="what-it-still-asks"></a>
<a id="what-changed-in-0331"></a>
<a id="optional-trace-export"></a>

## What leaves my computer, and when?

Ask about prices that are already here and up to date, and nothing goes to a data source. Ask about a company's filings or figures, and the SEC may be checked for newer ones. Once you have agreed to filings, fetching a company's prices checks its filings too.

A source learns which companies are asked about, including ones you hold, and sees your network address. How much you hold is not sent. The SEC also gets a contact address, by default ours.

Beside the companies you name, AlphaLattice may fetch SPY to compare with, the SEC's list of companies, and exchange rates from Yahoo and the Federal Reserve. If more than 20 named companies lack current prices here, it fetches none of them.

The yes that naming a company gives ends with the answer and is not saved. An earlier no, or a network you turned off, stands above it. The answer names what was fetched and on whose word. A request that failed may still have been sent.

To quote a company, AlphaLattice opens up to three of its filings, or one annual report for each of up to five years you name. The answer carries the quotes, and that search does not keep the filings.

A study's calculations send nothing.

A data source you add shows its sites before you enable it, and receives its own key if it needs one. A database you connect gets its login and the query. A model install you run by yourself needs its own network permission. The switch covers neither that nor programs outside AlphaLattice.

See the [words of each consent](verification/telemetry-configuration.md#workspace-network-and-consent) and the [sources' terms](third-party-and-data.md).

<a id="connection-host-names"></a>

<details>
<summary>Host names</summary>

- Data sources. Yahoo Finance uses finance.yahoo.com, query1.finance.yahoo.com, query2.finance.yahoo.com, fc.yahoo.com, guce.yahoo.com and consent.yahoo.com. Market History uses getmarkethistory.com. Wikipedia uses en.wikipedia.org. The SEC uses www.sec.gov, data.sec.gov and efts.sec.gov. The Federal Reserve uses www.federalreserve.gov.
- Program files. alphalattice.dev serves the installer. GitHub (github.com) and PyPI (pypi.org) serve the release and its packages, and may pass a download to their own file servers. The installer gets uv from astral.sh when it is absent and points to docs.astral.sh for help.
- Model files. Hugging Face uses huggingface.co, hf.co and their subdomains.

</details>

<a id="native-export-and-readings"></a>

<a id="what-does-my-agent-app-see"></a>

## Who can see my portfolio and research data?

Anyone who can open your workspace, data or backup files can read your portfolio in them. Your agent app can send what it reads to its model provider, under that app's terms, and may search the web on its own. AlphaLattice's switch governs neither.

<a id="what-is-kept-of-your-agents-usage"></a>
<a id="separate-launch-counter"></a>

<a id="what-stays-here-and-for-how-long"></a>

## Does AlphaLattice record what I ask or what I use?

Yes, on your computer. Trace export sends some of it on, if you set it up.

- **Usage.** If your app reports its usage, AlphaLattice keeps the counts, the times and the session they belong to, and discards prompts and tool text before storing anything. See [its fields and the launch counter](verification/telemetry-configuration.md#native-export-and-readings).
- **Commands.** The local history keeps the inputs of AlphaLattice commands, which can include words you typed.
- **Scripts.** The start and end of a script and its output stay as long as their research. Without one, they can be cleared after seven days by default. Credentials it recognizes are removed.
- **Shell commands.** In Claude Code, while AlphaLattice serves this folder, its plugin asks before a command it recognizes ends programs by name or pattern. It reads the command here and does not keep it.

More: [local history and export](verification/telemetry-configuration.md#optional-trace-export), [local data and backups](data-and-care.md).

<a id="turn-the-network-off"></a>
<a id="privacy-controls"></a>

## How do I turn it off?

1. **Data requests and daily updates.** In **Settings**, turn off the workspace network, or say “Turn AlphaLattice's network off.” New requests stop, the SEC's included, and so do daily updates enabled at first use. To end a running update, cancel its task. Data already here stays usable.
2. **Session-usage reading.** In **Settings**, turn off **Usage reading** for the workspace. It starts enabled, and earlier readings stay. For one session, use the [session controls](verification/telemetry-configuration.md#privacy-controls).
3. **Trace export.** Remove the [endpoints](verification/telemetry-configuration.md#optional-trace-export) and restart the workspace service.
