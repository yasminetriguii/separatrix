"""Write docs/report/numbers.tex so that the report quotes stored results only."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
bench = json.loads((ROOT / "results" / "benchmarks.json").read_text())
runs = [row["assessment"] for row in
        json.loads((ROOT / "results" / "azure_campaign.json").read_text())]
plain = [run for run in runs if not run["protected"]]
guarded = [run for run in runs if run["protected"]]
errors = [abs(row["relative_error"]) * 100 for row in bench["accuracy"]]
scales = [round(d / bench["accuracy"][0]["predicted"], 2)
          for d in bench["accuracy"][0]["durations"]]


def rates(scale: float) -> list[float]:
    return [100 * row["collapse_rates"][scales.index(scale)] for row in bench["accuracy"]]


def simulated(name: str) -> str:
    row = next(r for r in bench["safeguards"] if r["safeguard"].startswith(name))
    return f"{100 * row['goodput_ratio']:.0f}\\%"


def label(run: dict) -> tuple[str, str]:
    guard = run["safeguards"]
    if guard["retry_budget"] is not None:
        return "Retry budget 0.2", "Retry budget"
    if guard["queue_limit"] is not None:
        return f"Queue limit {guard['queue_limit']}", "Queue limit"
    if guard["max_wait"] is not None:
        return f"Discard after {guard['max_wait']:.1f} s in queue", f"Max wait {guard['max_wait']:.1f}"
    return "None", "None"


rows = []
for run in sorted((r for r in runs if r["surge_duration"] == 10), key=lambda r: r["id"]):
    text, key = label(run)
    rows.append(f"{text} & {100 * run['tail_goodput_ratio']:.0f}\\% & {simulated(key)}\\\\")

values = {
    "maxerr": f"{max(errors):.1f}", "meanerr": f"{sum(errors) / len(errors):.1f}",
    "nplain": len(plain), "agreeplain": sum(run["agrees"] for run in plain),
    "nguard": len(guarded), "agreeguard": sum(run["agrees"] for run in guarded),
    "tolmin": f"{min(run['predicted_tolerance'] for run in plain):.1f}",
    "tolmax": f"{max(run['predicted_tolerance'] for run in plain):.1f}",
    "mingood": f"{min(100 * r['tail_goodput_ratio'] for r in plain if not r['observed_collapse']):.0f}",
    "maxbad": f"{max(100 * r['tail_goodput_ratio'] for r in plain if r['observed_collapse']):.0f}",
    "lowlo": f"{min(rates(0.8)):.0f}", "lowhi": f"{max(rates(0.8)):.0f}",
    "highlo": f"{min(rates(1.25)):.0f}", "highhi": f"{max(rates(1.25)):.0f}",
    "safeguardrows": "\n".join(rows),
}
text = "".join(f"\\newcommand{{\\{name}}}{{{value}}}\n" for name, value in values.items())
(ROOT / "docs" / "report" / "numbers.tex").write_text(text)
print(text)
