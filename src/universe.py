from __future__ import annotations

import logging
from typing import Any

import yfinance as yf

LOG = logging.getLogger(__name__)


def yahoo_nse_universe(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Query Yahoo Finance's India/NSE equity screener for market cap >= threshold.
    Yahoo screener caps page size at 250; paginate until exhausted or max_pages.
    Returns (eligible quotes, audit rows).
    """
    ucfg = cfg["universe"]
    floor = int(ucfg["min_market_cap_inr"])
    page_size = min(250, int(ucfg.get("page_size", 250)))
    max_pages = int(ucfg.get("max_pages", 20))

    query = yf.EquityQuery(
        "and",
        [
            yf.EquityQuery("eq", ["region", ucfg.get("region", "in")]),
            yf.EquityQuery("eq", ["exchange", ucfg.get("exchange", "NSI")]),
            yf.EquityQuery("gte", ["intradaymarketcap", floor]),
        ],
    )

    eligible: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    seen: set[str] = set()

    for page in range(max_pages):
        offset = page * page_size
        response = yf.screen(
            query,
            offset=offset,
            size=page_size,
            sortField="intradaymarketcap",
            sortAsc=False,
        )
        quotes = response.get("quotes") or []
        if not quotes:
            break

        for quote in quotes:
            symbol = str(quote.get("symbol") or "").strip().upper()
            quote_type = str(quote.get("quoteType") or "").upper()
            if not symbol or symbol in seen:
                continue
            seen.add(symbol)

            cap = quote.get("marketCap")
            if cap is None:
                cap = quote.get("intradayMarketCap")
            try:
                cap_value = int(float(cap)) if cap is not None else None
            except (TypeError, ValueError, OverflowError):
                cap_value = None

            currency = str(quote.get("currency") or "").upper()
            name = quote.get("shortName") or quote.get("longName") or ""
            row = {
                "symbol": symbol,
                "quote_type": quote_type,
                "name": name,
                "market_cap_inr": cap_value,
                "currency": currency,
                "exchange": quote.get("exchange") or ucfg.get("exchange", "NSI"),
                "source": "Yahoo Finance screener",
                "sector": quote.get("sectorDisp") or quote.get("sector") or quote.get("sectorName"),
                "industry": quote.get("industryDisp") or quote.get("industry") or quote.get("industryName"),
            }

            if not symbol.endswith(".NS"):
                row["exclusion_reason"] = "Not an NSE .NS ticker"
                audit.append(row)
            elif quote_type and quote_type != "EQUITY":
                row["exclusion_reason"] = f"Not an equity quote: {quote_type}"
                audit.append(row)
            elif currency != "INR":
                row["exclusion_reason"] = f"Currency missing or not INR: {currency or 'unknown'}"
                audit.append(row)
            elif cap_value is None:
                row["exclusion_reason"] = "Market cap not present in Yahoo screener response"
                audit.append(row)
            elif cap_value < floor:
                row["exclusion_reason"] = "Market cap below configured threshold"
                audit.append(row)
            else:
                eligible.append(row)
                audit.append({**row, "exclusion_reason": ""})

        total = response.get("total")
        LOG.info(
            "Yahoo screener page %s: %s quotes (offset=%s; reported total=%s)",
            page + 1, len(quotes), offset, total,
        )
        if len(quotes) < page_size:
            break
        if isinstance(total, int) and offset + len(quotes) >= total:
            break
        if page == max_pages - 1 and len(quotes) == page_size:
            raise RuntimeError(
                f"Yahoo screener pagination ceiling ({max_pages * page_size} quotes) reached; "
                "universe may be truncated. Increase universe.max_pages before using this run."
            )

    if not eligible:
        raise RuntimeError(
            "Yahoo Finance returned no eligible NSE stocks. Check screener coverage, "
            "market-cap field mapping, network access and yfinance compatibility."
        )

    eligible.sort(key=lambda x: x["market_cap_inr"], reverse=True)
    LOG.info("Universe complete: %s eligible symbols, %s audit rows", len(eligible), len(audit))
    return eligible, audit
