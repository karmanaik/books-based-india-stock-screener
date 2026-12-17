# Independent Fundamental Screener

This directory preserves the Fundamental Screener supplied for integration. Its scoring and data pipeline are independent of the technical screener in `src/`.

## Run

The GitHub Actions workflow runs this screen once per weekday at 16:00 Asia/Kolkata and on manual dispatch:

```bash
python fundamental/runner.py screener --min-mcap-cr 5000 --workers 6 --output-dir docs/fundamental/data
```

The output files are `screener_results.json`, `screener_results.csv`, and `history.json`. They are stored and deployed separately under `/fundamental/data/`. Its browser app uses its own local storage keys for watchlists, portfolios, checklists, notes, saved screens and weights.

The uploaded implementation is preserved in `payload/` as compressed text parts and expanded at runtime by `runner.py`. The static application is deployed at `/fundamental/`, and its methodology document is deployed next to it.

No technical indicators or technical priority scores are mixed into the fundamental ranking, and the two screening workspaces do not share watchlists or output datasets.
