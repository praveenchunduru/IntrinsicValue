# Finding competitors in adjacent markets

Start with the buyer's decision. A customer can keep the same supplier on paper while moving the profitable step to its own team, a distributor or a platform. For each candidate, identify who chooses the product, controls the next order and can change the terms.

## Screen public text offline

Make a JSON list of 1–20 documents. Each file must be plain UTF-8 text in the same directory as the list. Use the publication date and the original public HTTPS link. This example uses a fictional publisher.

```json
[
  {
    "actor": "Example Platform",
    "date": "2025-10-03",
    "title": "Product release notes",
    "url": "https://platform.example/releases",
    "file": "release.txt"
  }
]
```

```sh
python -m investmentideas.competition_scout --as-of 2025-12-01 --manifest disclosures.json > leads.json
```

This reads local files only. Include release notes, contract terms, customer accounts of a migration and announcements from private entrants. The scout skips documents dated after the cutoff. Local dates and attribution still need verification.

## Optionally search named SEC filers

Only `--sec` enables network access. Set `SEC_CONTACT_EMAIL` privately before using it. Repeat the flag for up to four tickers. A manifest can accompany the same request.

```sh
python -m investmentideas.competition_scout --as-of 2025-12-01 --sec MSFT --sec AMZN > filing-leads.json
```

The scout compares each symbol and CIK with SEC submissions and screens recent filings through the cutoff. It retrieves the latest eligible 10-K and up to four subsequent 10-Qs. Without an annual anchor it looks back one year for 10-Qs. It lists gaps such as stale periods and amendments. Foreign annual reports, exhibits and older archives need separate review. Neither mode makes model requests.

## Check what each lead proves

Read `gaps` and `unmatched_topics` first. Status `unverified_leads` applies to all results, including SEC excerpts. A successful exit means at least one keyword matched. Exit code 2 with a JSON report means there were no matches. Invalid inputs produce a diagnostic on standard error.

For each document the scout returns up to sixteen passages of at most 360 characters. Character offsets use a zero-based start and exclusive end in the UTF-8 decoded text after newline normalization for local files, or the runner’s cleaned filing text for SEC. The SHA-256 digest covers that text encoded as UTF-8. The screen looks for AI, adjacent products, bargaining terms, concentration, entry, substitution, usable capacity and regulatory decisions. It keeps a separate candidate with contrary language where available. Cues rank nearby words and may refer to a different actor. A missing match leaves an open question.

1. Read the original around each passage. Identify the actor, publication date and scope. Distinguish a preview, a general launch, actual customer use and a withdrawal.
2. Look for evidence against the thesis. Determine which customer budget moves, what switching costs remain and whether the new tool also drives demand for the incumbent.
3. Check the denominator before using percentages. Dependence on one buyer measures exposure. Market concentration requires shares of comparable participants in the same market and period.
4. For verified passages, create a separate list with only `actor`, `date`, `title`, `url`, `quote` and `stage` for each record. Choose `signal`, `announced`, `pilot`, `shipped`, `observed` or `withdrawn` from the source. Reserve `authority` for a dated record from a regulator, legislature or court. State legal status separately. Use a short, exact quote. Verify pricing, adoption and financial consequences separately.

```sh
python -m investmentideas.competition_sources moves.json --as-of 2025-12-01 > sources.json
```

The scout output itself is never a source pack. Keep the original reports for audit and review the quoted passages before using the separate source pack.
