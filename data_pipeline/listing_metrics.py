"""Deterministic aggregate evidence; no inference about transactions or trends."""
import hashlib
import json
import math
from urllib.parse import urlparse
from .listings import normalize_row


def _price(row):
    value = row.get("rent_min") if row.get("rent_min") is not None else row.get("rent")
    return value if isinstance(value, (int, float)) and math.isfinite(value) and value > 0 else None


def _quantile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lo, hi = math.floor(position), math.ceil(position)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo), 2)


def build_evidence(rows, scope, budget=None):
    """Summarize one quote granularity/currency; retain sample and source limits."""
    if budget is not None and (not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget < 0):
        raise ValueError("Budget must be a finite nonnegative amount.")
    # Stable deduplication: prefer the latest observed version for an ID.
    normalized = [normalize_row(r) for r in rows]
    normalized.sort(key=lambda r: (str(r.get("scraped_at") or r.get("created") or ""), json.dumps(r, sort_keys=True)))
    unique = {}
    unidentified = 0
    for row in normalized:
        key = row.get("listing_id")
        if not key:
            unidentified += 1
            continue
        unique[key] = row
    data = [unique[key] for key in sorted(unique)]
    for key in ("granularity", "currency", "historical", "rental_scope"):
        if len({r.get(key) for r in data}) > 1:
            raise ValueError(f"Choose a single {key} before calculating market metrics.")
    for key in ("city", "granularity", "currency", "bedrooms"):
        expected = scope.get(key)
        if expected is not None and any(r.get(key) != expected for r in data):
            raise ValueError(f"Rows do not match the selected {key}.")
    currency = scope.get("currency") or (data[0].get("currency") if data else "USD")
    if data and not currency:
        raise ValueError("Currency is required to interpret prices.")
    prices = [p for r in data if (p := _price(r)) is not None]
    props = {str(r["property_id"]) for r in data if r.get("property_id") not in (None, "", "0", 0)}
    metrics = []
    def metric(mid, label, value, unit, n):
        metrics.append({"id": mid, "label": label, "value": value, "unit": unit, "n": n, "source_id": "S1"})
    metric("M1", "Sample records", len(data), "records", len(data))
    metric("M2", "Records with a quoted rent", len(prices), "records", len(data))
    metric("M3", "Median advertised rent lower bound", _quantile(prices, .5), f"{currency}/month", len(prices))
    metric("M4", "25th percentile rent lower bound", _quantile(prices, .25), f"{currency}/month", len(prices))
    metric("M5", "75th percentile rent lower bound", _quantile(prices, .75), f"{currency}/month", len(prices))
    metric("M6", "Distinct identified properties", len(props) if props else None, "properties", sum(bool(r.get("property_id")) for r in data))
    if budget is not None:
        metric("M7", "Quoted lower bounds within budget", sum(p <= budget for p in prices), "records", len(prices))
    distribution = []
    bedrooms = sorted({r["bedrooms"] for r in data if r.get("bedrooms") is not None})
    for bedroom in bedrooms:
        subset = [r for r in data if r["bedrooms"] == bedroom]
        values = [p for r in subset if (p := _price(r)) is not None]
        distribution.append({"Layout": "Studio" if bedroom == 0 else f"{bedroom:g} bedrooms", "Sample records": len(subset),
                             "Quoted records": len(values), "Median lower bound (USD/month)" if currency == "USD" else f"Median lower bound ({currency}/month)": _quantile(values, .5)})
    dates = sorted({str(r.get("scraped_at") or r.get("created")) for r in data if r.get("scraped_at") or r.get("created")})
    labels = sorted({r["source_label"] for r in data})
    source_links = []
    urls = sorted({r["source_url"] for r in data if isinstance(r.get("source_url"), str) and urlparse(r["source_url"]).scheme in ("http", "https")})
    for url in urls[:100]:
        source_links.append({"source_id": "S1", "url": url})
    limitations = [
        "This is a collected advertising sample, not a representative census of the market.",
        "Advertised rent lower bounds use rent_min when available and rent otherwise; starting prices and unverified quotes are not signed rents or total monthly costs.",
        "Floor plans, units and building summaries are separate observation types; sample record counts are not available-unit inventory.",
        "There are no comparable time-series snapshots, transaction prices, signed leases or verified listing-duration data here; no price trend, sales volume or days-on-market claim is supported.",
        "Observed price differences may reflect location, size, amenities and sample composition; they do not establish causes or future changes.",
        "Availability and additional fees have not been independently verified.",
        "Rental scope is kept separate when known. Unknown-scope quotes do not establish a whole-apartment rent; never infer that a larger layout is cheaper without verifying the rental scope.",
    ]
    if not data:
        limitations.append("No records match this scope. Missing price statistics are null, not zero.")
    if any(r["historical"] for r in data):
        limitations.append("This is historical advertising data. Record dates describe the historical sample, not current availability.")
    if scope.get("bedrooms") is None:
        limitations.append("All layouts are pooled in the headline figures. Use the layout breakdown or select one layout for a more comparable sample.")
    if len(prices) < len(data):
        limitations.append(f"{len(data) - len(prices)} records have no valid positive quote and are excluded from price statistics.")
    if len(props) == 0 and data:
        limitations.append("Reliable property identifiers are unavailable; a distinct property count cannot be established.")
    if len(normalized) != len(data):
        limitations.append(f"Removed {len(normalized) - len(data)} duplicate-ID or unidentified records; latest observed ID versions are retained.")
    if any(not (r.get("scraped_at") or r.get("created")) for r in data):
        limitations.append("Some observation dates are missing; freshness cannot be established for all records.")
    payload = {"scope": scope, "budget": budget, "rows": data}
    snapshot_id = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]
    return {"snapshot_id": snapshot_id, "scope": dict(scope), "budget": budget, "metrics": metrics,
            "sources": [{"id": "S1", "label": "; ".join(labels) or "No matching records", "as_of": dates[-1] if dates else None,
                         "observation_start": dates[0] if dates else None, "observation_end": dates[-1] if dates else None,
                         "record_count": len(data), "source_link_count": len(urls)}],
            "source_links": source_links, "limitations": limitations, "distribution": distribution}
