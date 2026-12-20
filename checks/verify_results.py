"""Check the published aggregate results using only the Python standard library."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "evaluation"


def rows(name):
    with (ROOT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def counts(row):
    total, answered, reviews = (int(row[k]) for k in ("n_pairs", "n_answered", "reviews"))
    if answered + reviews != total:
        raise ValueError("Inconsistent review count for " + row["scenario"])
    errors = []
    for field in ("base_matched_error_pct", "selective_error_pct"):
        value = float(row[field]) * answered / 100 if answered else 0
        if abs(value - round(value)) > 1e-5:
            raise ValueError("Invalid error count in " + field)
        errors.append(round(value))
    return total, answered, reviews, *errors


def check():
    periods = rows("by_period.csv")
    for row in rows("scorecard.csv"):
        if row["period"] != "all":
            continue
        old, new = float(row["v4_mae"]), float(row["v5_mae"])
        gain = 100 * (old - new) / old
        if abs(gain - float(row["gain_pct"])) > 1e-5:
            raise ValueError("MAE gain mismatch")
        print(f"{row['profile']}: {row['n']} rows, MAE {old:.2f} to {new:.2f}, reduction {gain:.2f}%")
    for row in rows("scenario_summary.csv"):
        name = row["scenario"]
        if name not in {"normal", "local_gap", "distant_stale"}:
            continue
        blocks = [r for r in periods if r["scenario"] == name]
        combined = tuple(map(sum, zip(*(counts(r) for r in blocks))))
        if combined != counts(row):
            raise ValueError("Period totals disagree for " + name)
        total, n, reviews, old, new = combined
        result = f"V5 vs V5.1 errors {old} vs {new}" if n else "no matched comparison"
        print(f"{name}: {n}/{total} answered, {reviews} reviews, {result}")
        if name == "local_gap":
            for block in blocks:
                _, k, _, a, b = counts(block)
                print(f"  {block['period']}: {a} vs {b} errors on {k} answers")


if __name__ == "__main__":
    check()
