"""How the public demo is used, from the nginx access log.

    docker logs persona-demo-edge 2>&1 | python3 -m demo.deploy.stats [--from 2026-12-16]

Per day: visitors who loaded the examples, how many of them reached each step (review, mask, restore)
and how many clicked each download. A visitor is a distinct client address, counted in memory and never
printed. Answers refused by the rate limit (429) are ignored. Requests from scanners that never reach
/api/examples are not visitors.
--from drops the days before it (to leave out your own tests). Needs the nginx default "combined" log format, which the stock image uses.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from datetime import datetime

LINE = re.compile(r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] "(?P<method>[A-Z]+) (?P<path>\S+)[^"]*" (?P<status>\d{3}) ')
STEPS = {
    ("GET", "/api/examples", "200"): "visite",
    ("POST", "/api/review", "200"): "analisi",
    ("POST", "/api/mask", "200"): "maschera",
    ("POST", "/api/restore", "200"): "ripristina",
    ("GET", "/dl/windows", "302"): "download Windows",
    ("GET", "/dl/linux", "302"): "download Linux",
}
ORDER = list(STEPS.values())


def parse(lines):
    """{day: {step: set of client addresses}} for the lines that matter."""

    days: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for raw in lines:
        match = LINE.match(raw)
        if not match:
            continue
        step = STEPS.get((match["method"], match["path"].split("?", 1)[0], match["status"]))
        if step is None:
            continue
        day = datetime.strptime(match["time"], "%d/%b/%Y:%H:%M:%S %z").strftime("%Y-%m-%d")
        days[day][step].add(match["ip"])
    return days


def report(days) -> str:
    header = f"{'giorno':<11}" + "".join(f"{name:>18}" for name in ORDER)
    rows = [header]
    total: dict[str, set[str]] = defaultdict(set)
    for day in sorted(days):
        rows.append(f"{day:<11}" + "".join(f"{len(days[day].get(name, ())):>18}" for name in ORDER))
        for name in ORDER:
            total[name] |= days[day].get(name, set())
    rows.append(f"{'totale':<11}" + "".join(f"{len(total.get(name, ())):>18}" for name in ORDER))
    seen = total.get("visite", set())
    if seen:
        rows.append("")
        rows.append("sui visitatori che hanno aperto la pagina: " + ", ".join(
            f"{name} {100 * len(total.get(name, set()) & seen) / len(seen):.0f}%" for name in ORDER[1:]))
    return "\n".join(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="first_day", metavar="YYYY-MM-DD", help="ignore earlier days")
    args = parser.parse_args()
    days = parse(sys.stdin)
    if args.first_day:
        days = {day: steps for day, steps in days.items() if day >= args.first_day}
    print(report(days))


if __name__ == "__main__":
    main()
