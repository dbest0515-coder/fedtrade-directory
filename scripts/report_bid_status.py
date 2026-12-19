#!/usr/bin/env python3
"""Print how each stored notice is classified. Read-only; no network access.

Usage: python3 scripts/report_bid_status.py [--now 2026-12-18T15:00:00Z] [--all]
"""
import argparse
import collections
import datetime as dt
import json
import os

from bid_status import bucket_counts, classify, parse_now

DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "bids.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", help="fixed clock, ISO 8601 with offset (default: current UTC time)")
    ap.add_argument("--data", default=DATA_PATH)
    ap.add_argument("--all", action="store_true", help="also list active notices")
    args = ap.parse_args()
    now = parse_now(args.now) if args.now else dt.datetime.now(dt.timezone.utc)

    with open(args.data, encoding="utf-8") as f:
        payload = json.load(f)
    classified = classify(payload.get("bids", []), now)

    print(f"Clock: {now.isoformat()}   snapshot updatedAt: {payload.get('updatedAt')}")
    print(f"Records in snapshot: {len(classified)}")
    for bucket, n in bucket_counts(classified).items():
        print(f"  {bucket:<16} {n}")

    print("\nDeadline x location (all records, any notice type):")
    grid = collections.Counter((c["deadline"], c["location"]) for c in classified)
    locs = ("us", "overseas", "uncertain")
    print(f"  {'':<10}" + "".join(f"{l:>11}" for l in locs))
    for d in ("open", "closed", "uncertain"):
        print(f"  {d:<10}" + "".join(f"{grid[(d, l)]:>11}" for l in locs))

    print("\nWhy notices are not active:")
    reasons = collections.Counter()
    for c in classified:
        if c["bucket"] != "active":
            for r in c["reasons"]:
                reasons[(c["bucket"], _generalize(r))] += 1
    for (bucket, reason), n in sorted(reasons.items()):
        print(f"  {n:>4}  {bucket:<13} {reason}")

    print("\nNon-active notices:")
    for c in sorted(classified, key=lambda c: (c["bucket"], c["record"].get("responseDeadline") or "")):
        if c["bucket"] == "active" and not args.all:
            continue
        r = c["record"]
        print(f"  {c['bucket']:<13} {str(r.get('noticeId'))[:8]}  {r.get('responseDeadline') or '-':<10}"
              f"  {r.get('state') or '-':<7} {(r.get('city') or '-')[:14]:<14} {str(r.get('title'))[:48]}")
        for reason in c["reasons"]:
            print(f"  {'':<13} -> {reason}")


def _generalize(reason):
    import re
    reason = re.sub(r"\d{4}-\d{2}-\d{2}\S*", "<date>", reason)
    reason = re.sub(r"subdivision \S+", "subdivision <code>", reason)
    reason = re.sub(r"for \S+ (posted|give)", r"for <sol> \1", reason)
    reason = re.sub(r"another \S+ notice", "another <sol> notice", reason)
    return reason


if __name__ == "__main__":
    main()
