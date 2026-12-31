# Plan and follow a research study

Choose what to test, review the evidence, and decide what to do with the result.

## Where do I start? {#choose-the-research-question}

Start with the decision you want to inform.

- To check whether a signal predicted later returns, [test the factor](https://alphalattice.dev/docs/research/factors/). To compare complete sets of trading rules, [test strategy versions](https://alphalattice.dev/docs/research/versions/).
- To ask about a company or price without setting up a study, [start with a data question](https://alphalattice.dev/docs/ask/which/). For an analysis you need to write yourself, see [Research with a script](https://alphalattice.dev/docs/research/scripts/).

## How does a signal become a set of positions? {#from-signal-to-positions}

1. Choose the list of companies, evaluation dates and holding period. Factor studies can look 1, 5 or 21 trading sessions ahead.
2. Test the factors. Check which results have enough evidence to carry into model training, and look at how the model performed on days outside its training data.
3. Choose a candidate and allocation rules. If sizing uses a risk estimate, use a risk study based on the same inputs.
4. [Review the positions](https://alphalattice.dev/docs/positions/review/) to check what the companies' filings say and what risks the review found.

<a id="read-an-installed-strategys-book-and-positions"></a>
For daily or historical holdings of an installed strategy, see the [position review commands](commands.md#strategy-book-review).

## Can I change what an agent is told? {#change-what-your-agents-are-told}

Yes. Describe the change in your conversation with the agent.

```text
Have the chief risk officer look harder at customer concentration.
```

Your instructions apply from the next conversation. Upgrades preserve your own instructions. In [Team](https://alphalattice.dev/docs/record/team/), open the specialist to see its instructions, earlier versions and the studies recorded under each.

## How do I follow up on earlier work? {#follow-up}

Use [Lessons and directions](https://alphalattice.dev/docs/record/lessons/) to recall what a study taught or set a standing preference. Use [Evaluation](https://alphalattice.dev/docs/record/evaluation/) to adopt, redo or drop a result. To resume in another conversation, see [Go on in another app](https://alphalattice.dev/docs/record/go-on/).
