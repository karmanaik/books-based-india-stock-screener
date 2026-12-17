# Books-Based India Stock Screener

An independent Python stock screener based on technical-analysis methods from John J. Murphy, Alexander Elder, and Martin J. Pring.

## Deployment target

This project is designed to run entirely on GitHub:

- **GitHub Actions** runs the Python screening backend on GitHub-hosted runners.
- **GitHub Pages** serves the generated static dashboard.
- No local machine, VPS, Cloudflare account, external database, or paid hosting service is required.

The repository is public, so source code and generated dashboard/report files published through Pages are public too. GitHub documents standard GitHub-hosted runners (including ubuntu-latest) as free and unlimited for public repositories. Individual jobs and repositories remain subject to GitHub's general timeout, concurrency, service, and acceptable-use rules.

## Screening universe

Yahoo Finance's India/NSE equity screener is used to identify NSE-listed equities with reported market capitalisation of at least INR 5,000 crore. The results are a Yahoo Finance-derived universe, not an exchange-certified complete listing.

## Methodology

The screener computes EMA 20/50/200, weekly EMA 13/26, RSI 14, MACD histogram, Pring-style KST, OBV, ATR 14, ADX/DMI, average traded value, volume expansion, 63-session relative strength versus NIFTY 50, breakout and pullback structures. Candidates receive a rule-based score out of 10 and a descriptive setup label. These are research/watchlist classifications, not investment advice or automatic buy/sell instructions.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python -m src.main --config config.yaml
python -m unittest discover -s tests -v
```

The generated reports are written to `outputs/`. The Pages deployment workflow publishes the static dashboard from the generated output.

## GitHub setup

1. In **Settings → Pages**, choose **GitHub Actions** as the build and deployment source.
2. Enable GitHub Actions if prompted.
3. The workflow runs every 30 minutes during the NSE regular equity session (09:15–15:30 Asia/Kolkata; scheduled slots 09:15, 09:45, …, 15:15), plus an evening refresh at 18:30 on weekdays. You can also trigger it manually.
4. After a successful deployment, the dashboard will be available at `https://karmanaik.github.io/books-based-india-stock-screener/`.

The workflow deploys with the official `actions/upload-pages-artifact` and `actions/deploy-pages` actions. Generated data is rebuilt on every successful screening run.

## Data and operational caveats

- Yahoo Finance data access and completeness are not guaranteed. The workflow fails rather than silently publishing an incomplete universe when its pagination or data-quality safeguards are tripped.
- Each run screens the latest completed market session Yahoo Finance makes available. The dashboard displays the market-data date separately from the run date, and the workflow rejects data older than the configured staleness threshold.
- The dashboard is static and local-browser interactive; search, filtering, sorting, pagination, watchlist, per-stock alert rules and downloads do not require a backend server. Optional browser notifications work while the dashboard is open or refreshed; GitHub Pages does not send background push notifications. The first screen prioritises a top-15 review queue, change detection versus the last published snapshot, and sector-strength summaries when Yahoo supplies sector classifications.
- Stock charts use TradingView Lightweight Charts 5.4.0 (Apache 2.0), bundled into the Pages build. Per-symbol daily OHLCV histories are published as separate JSON files and fetched only when a stock is opened, rather than downloaded for the full universe on initial page load. Charts include 1D/1W/1M candles, 3M/6M/1Y/2Y/ALL history ranges, volume, EMA 20/50/200, Bollinger Bands, rolling VWAP 20, and a selectable RSI, MACD, ADX/DMI, Stochastic, ATR, OBV, MFI or KST panel.
- Weekly and monthly chart candles are aggregated from Yahoo daily bars. These are not native intraday candles; the data feed is not real-time and indicator values depend on the selected aggregated timeframe.
- TradingView Lightweight Charts is not the proprietary Advanced Charts/Trading Platform library. It supplies the fast interactive chart rendering; this project computes and supplies its own indicators and data. The chart includes the required TradingView attribution.
- The current indicator calculations use daily OHLCV bars (plus weekly trend checks). The 30-minute schedule refreshes the latest daily snapshot during market hours; it does not convert indicators into 30-minute intraday indicators. Intraday candles would be a separate methodology and data-history change.
- Outputs on GitHub Pages are public. Do not commit credentials, API keys, personal data, or private account details.

## License and use

This repository is provided for educational and research purposes. Verify data independently and do your own due diligence before making financial decisions.