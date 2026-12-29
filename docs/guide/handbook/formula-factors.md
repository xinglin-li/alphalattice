# Write and test a formula factor

Turn a price or volume idea into a factor and check what it adds to a research result. Start with [Add a factor](https://alphalattice.dev/docs/extend/factor/) for a question you can give your agent.

<a id="formula-and-preprocessing"></a>

## What can a formula use?

A formula can combine prices and share volume for each listing. Its full lookback, including any lag and the current row, fits within 276 rows of that listing.

- With split-adjusted inputs, the formula must keep its value when the share basis changes. Ratios and returns can satisfy this requirement. A raw price level cannot.
- With inputs reconstructed on the share basis of each session, a formula can use a price level. Read [the price basis](temporal-statements.md#sector-and-price-history) when interpreting the result.
- A missing input or undefined calculation, such as division by zero, gives a missing value.

You can standardize the result after calculating the formula. Choose whether to remove differences between sectors, keep them, or compare each listing with its own recent history. The latter two choices are for research.

<a id="trial-and-review"></a>

## How do I interpret a trial?

Compare the factor against a completed model study built from reviewed factor results, or against a portfolio based on that study. Start from the same research input so the comparison can speak to the effect of the new formula.

Check the calculation, the number of observations available and whether the comparison reached a conclusion.

<a id="daily-use"></a>

## When is a formula included in the daily update?

The formula is eligible once its calculation checks pass, a trial completes, and its inputs and preprocessing are accepted for daily use. Among the options above, the sector-neutral treatment can qualify. Eligibility and a measured improvement are separate findings.

Review the result in **Features** and decide whether to enable the formula. A completed trial by itself leaves the daily calculation unchanged.
