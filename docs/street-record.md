# Record analyst ratings and price targets

Use this optional command to keep dated analyst evidence alongside a completed report. It reads one local JSON file and writes Markdown to standard output. It makes no network or model calls, changes no valuation inputs and issues no recommendation. Save the appendix separately from reviewed files.

```sh
python3 -m investmentideas.street_record source.json > Street.md
```

Use a new output name each time. The shell truncates an existing file before validation starts. Invalid input produces an error on standard error and exits with status 2.

## Prepare the evidence

Copy the structure below into `source.json`. These figures and links are fictional.

```json
{
  "ticker": "DEMO",
  "as_of": "2026-03-10",
  "observed_on": "2026-03-11",
  "source": "Example survey",
  "url": "https://example.org/survey",
  "ratings": {"Strong Buy": 1, "Buy": 2, "Hold": 1, "Sell": 1, "Strong Sell": 0},
  "total": 5,
  "targets": {"months": 12, "low": 15, "mean": 22, "median": 22, "high": 29},
  "actions": [
    {
      "date": "2026-03-09",
      "firm": "Example Securities",
      "analyst": "Sam Lee",
      "prior_rating": "Buy",
      "rating": "Buy",
      "prior_target": 24,
      "target": 26,
      "source": "Example research bulletin",
      "url": "https://example.org/bulletin"
    }
  ],
  "unknowns": "The survey omits individual target dates. The bulletin gives no earnings assumptions."
}
```

- Use the source’s update date for `as_of` and the day you checked all links for `observed_on`. Each action needs its own date on or before the cutoff, analyst, firm, source name and HTTPS link. Use plain text for names and notes.
- Copy all five rating counts, including reported zeros, and the published total. Use one survey and one horizon in whole months for the aggregate targets. Enter positive numbers in USD per share to at most two decimal places. Check that the mean and median fall within the reported range.
- Include only actions with documented prior and current ratings. Repeat the rating for a maintenance or reiteration. Keep each firm’s wording. If only the new target appears, set `prior_target` to `null`. A higher target alone does not establish a rating upgrade.
- Explain gaps in `unknowns`, including coverage dates or differences between survey and individual horizons. The named actions are a selection and can include several dates for one analyst. The command never adds those rows to the survey counts.

Verify the facts and links before sharing. The command checks the structure, dates and arithmetic. It cannot verify what a publisher said or preserve a changing web page. Keep the input with the appendix.
