"""Check the actual batch outcomes and write a short reviewable results table."""

from pathlib import Path

EXPECTED = [
    ("Invalid keypad input", ["retry", "unclear"]),
    ("Unanswered call", ["no_answer"]),
    ("Confirmation withdrawn", ["collect", "clarify", "incomplete"]),
    ("Vague afternoon preference", ["collect", "clarify", "incomplete"]),
    ("Full window, then an alternative accepted", ["collect", "full", "move"]),
    ("Burning smell", ["collect", "urgent"]),
    ("Unknown repair total", ["collect", "unknown"]),
    ("Stop calling", ["opt_out"]),
]


def write_results(path, report):
    lines = [
        "# Recorded acceptance results",
        "",
        f"Campaign `{report['campaign']}`. Each row uses a saved call from this run.",
        "",
        "| Case | Outcome | Recorded actions | Customer-facing evidence |",
        "|---|---|---|---|",
    ]
    errors = []
    runs = {r["visit"]: r["history"] for r in report["runs"]}
    for i, (label, expected) in enumerate(EXPECTED, 1):
        actual = [e["action"] for e in runs[i]]
        passed = actual == expected
        if not passed:
            errors.append(label)
        evidence = runs[i][1 if i in (3, 4, 5) else -1]["reply"]
        lines.append(
            f"| {i}. {label} | {'Pass' if passed else 'Fail'} | {' → '.join(actual)} | {evidence} |"
        )
    schedule = report["schedule"]
    by_visit = {r["visit"]: r for r in schedule}
    unique_slots = {(r["technician"], r["time_window"]) for r in schedule}
    checks = {
        "All twelve technician windows have distinct active assignments": len(schedule)
        == len(unique_slots)
        == len(by_visit)
        == 12,
        "The Hindi confirmation retained its requested window": runs[9][-1]["action"]
        == "confirm"
        and by_visit[9]["time_window"] == "09:00–11:00",
        "Visit 5 accepted the alternative afternoon slot": by_visit[5]["time_window"]
        == "14:00–16:00",
        "No-answer visit 2 retained its unconfirmed reservation": by_visit[2]["status"]
        == "unconfirmed",
        "Visit 10 released the 11:00 slot to waitlisted visit 11": 10 not in by_visit
        and by_visit[11]["time_window"] == "11:00–13:00",
    }
    lines.extend(["", "## Schedule checks", ""])
    for label, passed in checks.items():
        lines.append(f"- {'Pass' if passed else 'Fail'} — {label}.")
        if not passed:
            errors.append(label)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf8")
    if errors:
        raise AssertionError("Evidence checks failed: " + ", ".join(errors))


if __name__ == "__main__":
    import json

    from .store import ROOT

    directory = ROOT / "evidence"
    write_results(
        directory / "results.md",
        json.loads((directory / "demo.json").read_text(encoding="utf8")),
    )
