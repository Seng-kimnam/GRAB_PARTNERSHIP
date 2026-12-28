"""Compare saved ProposalRead responses offline. See samples/README.md."""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MISSING = object()


def normalize(value):
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, list):
        return sorted(map(normalize, value), key=str)
    return value


def fields(data):
    result = {}
    for key, value in data.items():
        if key == "score_facts" and isinstance(value, dict):
            result.update({f"{key}.{k}": v for k, v in value.items()})
        elif key == "packages" and isinstance(value, list):
            result["packages.count"] = len(value)
            for i, package in enumerate(value):
                if not isinstance(package, dict):
                    raise ValueError("invalid package")
                result.update({f"packages[{i}].{k}": v for k, v in package.items()})
        else:
            result[key] = value
    return result


def compare(row, expected, actual):
    if row["label"] == "say_no":
        keys = ("is_proposal", "is_single_event")
        expected = {k: expected[k] for k in keys}
        actual = {k: actual[k] for k in keys if k in actual}
    left, right = fields(expected), fields(actual)
    for key in sorted(left.keys() | right.keys()):
        want, got = left.get(key, MISSING), right.get(key, MISSING)
        same = normalize(want) == normalize(got) and isinstance(want, bool) == isinstance(got, bool)
        if key == "type" and isinstance(got, str):
            same |= normalize(got) in {normalize(x) for x in row["type_also_ok"].split(";") if x.strip()}
        status = "match" if same else "wrong"
        if not same and key in {"name", "venue", "support_note"} and all(
            isinstance(v, str) and v.strip() for v in (want, got)
        ):
            status = "review"
        yield key, status, want, got


def display(value):
    return "<missing>" if value is MISSING else json.dumps(value, ensure_ascii=False)


def check(row, runs):
    stem = Path(row["file"]).stem
    for folder in reversed(runs):
        path = folder / (stem + ".json")
        failed = folder / (stem + ".failed")
        if path.exists() or failed.exists():
            break
    else:
        return None
    if path.exists() and failed.exists():
        raise ValueError("both JSON and failure marker")
    if row["label"] == "bad_file":
        return [("read_failure", "match" if failed.exists() else "wrong", True, failed.exists())]
    expected = json.loads((ROOT / "expected" / path.name).read_text(encoding="utf8"))
    actual = {} if failed.exists() else json.loads(path.read_text(encoding="utf8"))
    if not isinstance(actual, dict):
        raise ValueError("expected a JSON object")
    return list(compare(row, expected, actual))


def load_reviews(path):
    """Accept decisions only when the file, field and both compared values still match."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig") as source:
        return {(r["file"], r["field"], r["expected"], r["actual"]): r["status"]
                for r in csv.DictReader(source) if r["status"] in {"accepted", "rejected"}}


def summarize(counts, path):
    with path.open("w", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(["field", "checks", "wrong", "review", "matched_percent"])
        for field, c in sorted(counts.items(), key=lambda item: -item[1]["wrong"]):
            total = sum(c.values())
            pct = 100 * (c["match"] + c["accepted"]) / total
            writer.writerow([field, total, c["wrong"], c["review"], f"{pct:.2f}"])
            if c["wrong"] or c["review"]:
                print(f"{field:<32} {c['wrong']:>4} wrong  {c['review']:>4} review  {total:>4} checked")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", help="Subfolders of samples/runs, newest last")
    parser.add_argument("--first", action="store_true", help="Only run_first=yes")
    args = parser.parse_args()
    base = (ROOT / "runs").resolve()
    runs = [(base / name).resolve() for name in args.runs]
    if any(p.parent != base or not p.is_dir() for p in runs):
        parser.error("Use existing folder names under samples/runs")
    with (ROOT / "expected/labels.csv").open(encoding="utf8") as source:
        rows = [r for r in csv.DictReader(source) if not args.first or r["run_first"] == "yes"]
    totals, counts, languages = Counter(), {}, {}
    reviews = load_reviews(runs[-1] / "reviews.csv")
    covered = invalid = 0
    report = runs[-1] / ("comparison-first.csv" if args.first else "comparison.csv")
    with report.open("w", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(["file", "field", "status", "expected", "actual"])
        print("Sample | Field | Status | Expected | Actual")
        for row in rows:
            try:
                result = check(row, runs)
            except (OSError, ValueError) as exc:
                invalid += 1
                print(row["file"], exc)
                writer.writerow([row["file"], "", "invalid", "", ""])
                continue
            if result is None:
                writer.writerow([row["file"], "", "untested", "", ""])
                continue
            covered += 1
            for key, status, want, got in result:
                if status == "review":
                    decision = reviews.get((row["file"], key, display(want), display(got)))
                    if decision:
                        status = "accepted" if decision == "accepted" else "wrong"
                totals[status] += 1
                languages.setdefault(row["language"], Counter())[status] += 1
                group = re.sub(r"packages\[\d+\]", "packages[]", key)
                counts.setdefault(group, Counter())[status] += 1
                writer.writerow([row["file"], key, status, display(want), display(got)])
                if status in {"wrong", "review"}:
                    print(Path(row["file"]).stem, key, status, display(want), display(got), sep=" | ")
    summarize(counts, report.with_name("fields-first.csv" if args.first else "fields.csv"))
    for language, c in sorted(languages.items()):
        matches = c["match"] + c["accepted"]
        print(f"{language}: {matches}/{sum(c.values())} ({matches / sum(c.values()):.2%})")
    print(f"Coverage {covered}/{len(rows)} PDFs, {invalid} invalid. Report {report}")
    total = sum(totals.values())
    correct = totals["match"] + totals["accepted"]
    if total:
        print(f"Matches {correct}/{total} ({correct/total:.2%}), {totals['accepted']} accepted by review, "
              f"{totals['wrong']} wrong, {totals['review']} to review. Target 90%.")
    if invalid or not total:
        return 2
    if covered == len(rows) and not totals["review"]:
        return int(correct / total < .9)
    print("Provisional result. Full coverage and wording review required.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
