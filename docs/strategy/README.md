# From an author's work to a company forecast

The research starts with a decision. What observation would lead us to change a future cash flow, by how much, and why might a competing explanation fit the same data? The [valuation workflow](../memo-delivery.md) retains its evidence, accounting and review rules. The analysts below are sources of questions. The issuer and its counterparties must supply the facts.

## Three independent studies

| Study | Coverage and scope | An example of a useful disagreement |
|---|---|---|
| [Michael Porter](Porter.md) | 32 works from 1979 to 2021. Industry structure, connected activities, corporate scope, location, technology, health care, measurement and persistence. | A rival can copy a feature. Can it copy the economics without giving up its profitable customers? |
| [Ben Thompson](Thompson.md) | 35 public pieces from 2010 to 2026. Consumer brands, platforms, aggregation, integration, media, regulation, AI and capital constraints. | Can an intermediary replace a supplier, or can scarce suppliers capture most of the surplus? |
| [Hamilton Helmer](Helmer.md) | 12 works from 2003 to 2025, including interviews, early abstracts and public book material. Invention, sequence, competitive response, seven sources of Power, and investment. | Does demand establish an advantage? What would a challenger actually spend and lose trying to catch up? |

Each guide describes access limitations. The 79 records are a curated reading list. Some use excerpts or abstracts. Subscriber-only archives, entire books and private material are outside the claim. Later writing can narrow earlier claims. The aggregation test uses Thompson's 2022 revision. The question about a second business is distinct from Helmer and Shi's later discussion of designing a defensible product at inception.

## How the pipeline uses these studies

1. During the existing research calls, gather the other party's economics, observed competitive response, management promises and results, ownership, pay, insider transactions and comparable expectations. If evidence is missing, identify what remains uncertain.
2. The synthesis selects a leading explanation, a rival, a forecast driver and an observation that would favor the rival. It may select one or two of 19 narrower tests from the [catalog](../../investmentideas/strategy_library.json). The menu describes the conditions that make each test useful. The reading index includes material that has yet to become a test.
3. Check the selection against known IDs and actual primary-source IDs. Invalid selections fall back to the evidence. Pass the selected questions and reasons to reject them into the plan and writing stages. Ask the model to price the alternative using existing calculation fields. The engine never adds a brand premium or adjusts a discount rate merely because a method was selected.
4. When available, pass short excerpts from archived filings and clearly labeled outside leads to the report author and the independent reviewer. The reviewer sees the evidence and the manuscript, without the author's private method selection. M8 and RM14 challenge an unsupported mechanism, missing rival or arbitrary return duration. They depend on a reviewer exercising judgment.
5. The historical examples exercise rendering and calculation. They cannot test the quality of a fresh paid research call. An analyst should compare the text to the original filings, record adverse evidence, and run the existing review process before publication.

A proposed method is advisory. The synthesis may omit it and a writer may reject it. No new provider call is required for this selection. Prompt length and model costs can change. The [sell-side record](../street-record.md) separately validates a dated snapshot supplied by an analyst. It keeps the valuation-only reports free of rating labels. Automatic acquisition of a complete trade ledger, broker models or analyst histories is not part of the program.

## Reproduce the reading trail

Run the following commands from a source checkout or installed wheel. They do not contact a provider.

```sh
python3 -m investmentideas.strategy_library --author Thompson
python3 -m investmentideas.strategy_library --lens bargaining
python3 -m investmentideas.strategy_library --method profit_split
python3 -m investmentideas.strategy_library --method premium
python3 -m investmentideas.strategy_library --method aggregation
```

### An application to Coca-Cola

A larger pack could raise volume and lower profit per liter, or a denser route could raise both volume and profit. The useful pair of tests is who keeps the profit when contracts reset and whether buyers pay more for the same benefit at equivalent distribution. Compare the bottler's contribution per case before and after unrelated insurance gains, test another territory, and check the brand owner's funding. A truck carrying more cases can also help a challenger sharing the route. A digital order alone supplies little evidence of an aggregation advantage.

A marketplace might call for the opposite choice. Compare matching time and repeat usage across local markets before increasing the take rate. If the next supplier improves availability very little and incumbents can list elsewhere, charging more may reduce usage. A factory may instead need a study of exit economics. Accounting losses alone do not close plants.

## Adding the next investor or strategist

- Inventory primary writings, dated letters, books, interviews, talks and worked cases. Record the period searched, coverage gaps, coauthors, access level and corrections. Keep a separate account of later revisions and the strongest contrary case. Preserve earlier positions with their dates.
- Add a guide in this directory. Include one worked application and a contrasting case where the idea fails. Distinguish what the author said from the analyst's extension.
- Append each reviewed work to the catalog with its author, title, year, HTTPS URL, idea, limit and applicable lens IDs. A URL identifies one record. Use a supported ID in [strategy.py](../../investmentideas/strategy.py) or deliberately extend the menu and tests.
- Promote a finding into a method only when it changes a forecast or distinguishes explanations. Supply a short applicability condition, an observable test, a rejection condition and the exact source URLs already in the catalog. Keep method IDs stable. The catalog is part of the workflow fingerprint.
- Test a positive example, a superficially similar negative example, a missing-source case and a contradictory observation. Run the full offline suite, the release replay and the installed-wheel delivery check in [memo delivery](../memo-delivery.md). Require a fresh reviewer before treating the result as a research improvement. Record material mistakes and how the check changed.
- Update the coverage counts and links above. Expanding the catalog is a reviewed editorial change. No background crawler, automatic learning, paid rerun or publishing job is implied.
