"""Decide which stored SAM.gov notices count as active U.S. results.

Nothing here deletes or rewrites a record: each notice is given a bucket and the
reasons for it, and callers choose what to show.

Buckets
  active           a Solicitation or Combined Synopsis/Solicitation (a notice
                   accepting offers) with a confirmed open deadline and a
                   confirmed U.S. place of performance
  expired          the response deadline has passed in every possible time zone
  overseas         the place of performance is confirmed to be outside the U.S.
  presolicitation  advance notice of a future solicitation; not accepting bids
  not_a_bid        SAM.gov's current type is an award, special notice, sources
                   sought or other non-bid notice, or the notice is cancelled
  sam_inactive     SAM.gov reports active = "No" (archived)
  needs_review     type, deadline or location is missing or ambiguous, or the
                   pull returned conflicting copies of the notice; this notice
                   is neither called active nor called closed

Field meanings follow GSA's Get Opportunities Public API documentation
(https://open.gsa.gov/api/get-opportunities-public-api/): "type" is the
notice's current type and "baseType" its original type; active "Yes"/"No"
(No = archived); placeOfPerformance.country.code is alpha-3 (e.g. "USA").
The API "only provides the latest active version of the opportunity", so
notices are never merged or replaced on the strength of a shared
solicitation number and a newer posted date.
"""

import datetime as dt
import re

US_STATES = frozenset("""
AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN
MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT
VA WA WV WI WY DC
""".split())
US_TERRITORIES = frozenset("PR GU VI AS MP UM".split())
# Alpha-3 (documented) and alpha-2 codes for the U.S. and its territories.
US_COUNTRY_CODES = frozenset({"USA", "US", "PRI", "GUM", "VIR", "ASM", "MNP", "UMI"})

# UTC offsets in use range from -12:00 (Baker Island) to +14:00 (Line Islands).
# A deadline whose time or zone is unknown could close anywhere in that span.
MAX_AHEAD_OF_UTC = dt.timedelta(hours=14)
MAX_BEHIND_UTC = dt.timedelta(hours=12)

# ISO 3166-2 subdivision codes as SAM.gov uses them for foreign places of
# performance, e.g. ES-MD (Madrid), PA-8 (Panama), CO-BOL (Bolivar, Colombia).
# The letters before the hyphen are a country, not a U.S. state.
ISO_SUBDIVISION = re.compile(r"^([A-Z]{2})-[A-Z0-9]{1,3}$")

_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DATETIME = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?"
    r"\s*(Z|[+-]\d{2}(?::?\d{2})?)?$"
)

# Notice types (GSA ptype list) that accept offers.
BID_TYPES = frozenset({"solicitation", "combined synopsis/solicitation"})
PRESOLICITATION_TYPES = frozenset({"presolicitation"})
NON_BID_TYPES = frozenset({
    "award notice", "special notice", "sources sought", "justification",
    "justification (j&a)", "sale of surplus property",
    "intent to bundle requirements (dod-funded)", "intent to bundle requirements",
    "foreign government standard", "fair opportunity / limited sources",
})


def _offset(text):
    if text == "Z":
        return dt.timezone.utc
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    hours, minutes = int(digits[:2]), int(digits[2:4] or 0)
    if hours > 14 or minutes > 59:
        raise ValueError("offset out of range")
    return dt.timezone(sign * dt.timedelta(hours=hours, minutes=minutes))


def parse_deadline(value):
    """Return (kind, earliest_close_utc, latest_close_utc).

    kind is one of: exact, local_time, date_only, missing, invalid.
    """
    text = str(value or "").strip()
    if not text:
        return "missing", None, None
    try:
        m = _DATE.match(text)
        if m:
            day = dt.datetime(*map(int, m.groups()), tzinfo=dt.timezone.utc)
            # Closes at an unknown time on that calendar day, in an unknown zone.
            return ("date_only",
                    day - MAX_AHEAD_OF_UTC,
                    day + dt.timedelta(days=1) + MAX_BEHIND_UTC)
        m = _DATETIME.match(text)
        if m:
            y, mo, d, h, mi, s, off = m.groups()
            naive = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
            if off:
                instant = naive.replace(tzinfo=_offset(off)).astimezone(dt.timezone.utc)
                return "exact", instant, instant
            local = naive.replace(tzinfo=dt.timezone.utc)
            return "local_time", local - MAX_AHEAD_OF_UTC, local + MAX_BEHIND_UTC
    except ValueError:
        pass
    return "invalid", None, None


def deadline_value(record):
    raw = record.get("responseDeadlineRaw")
    if raw is None:  # records written before the raw value was kept
        raw = record.get("responseDeadline")
    return raw


def deadline_status(record, now):
    """Return (status, reason) with status open, closed or uncertain."""
    raw = deadline_value(record)
    kind, earliest, latest = parse_deadline(raw)
    if kind == "missing":
        return "uncertain", "no response deadline on the notice"
    if kind == "invalid":
        return "uncertain", f"unreadable response deadline {raw!r}"
    if now >= latest:
        return "closed", f"deadline {raw} has passed"
    if now < earliest:
        return "open", f"deadline {raw} is still ahead"
    if kind == "exact":  # unreachable: earliest == latest
        return "closed", f"deadline {raw} has passed"
    return "uncertain", f"deadline {raw} may or may not have passed: closing time or time zone unknown"


def location_status(record):
    """Return (status, reason) with status us, overseas or uncertain.

    Uses only the notice's place of performance (state and country codes).
    The contracting office's address is never used.
    """
    state = str(record.get("state") or "").strip().upper()
    country = str(record.get("countryCode") or "").strip().upper()
    sub = ISO_SUBDIVISION.match(state)
    sub_country = sub.group(1) if sub else None
    us_code = state in US_STATES or state in US_TERRITORIES

    if country:
        if country in US_COUNTRY_CODES:
            if sub_country and sub_country != "US":
                return "uncertain", f"country {country} conflicts with foreign subdivision {state}"
            return "us", f"place-of-performance country {country}"
        if us_code:
            return "uncertain", f"country {country} conflicts with U.S. state code {state}"
        return "overseas", f"place-of-performance country {country}"
    if sub_country:
        if sub_country == "US":
            return "us", f"U.S. subdivision code {state}"
        return "overseas", f"non-U.S. ISO 3166-2 subdivision {state}"
    if us_code:
        return "us", f"U.S. state or territory code {state}"
    if not state:
        return "uncertain", "no place-of-performance state or country"
    return "uncertain", f"unrecognized place-of-performance code {state!r}"


def type_status(record):
    """Return (status, reason): bid, presolicitation, not_a_bid or uncertain."""
    current = str(record.get("noticeType") or "").strip()
    key = current.lower()
    archive_type = str(record.get("archiveType") or "").strip().lower()
    if "cancel" in key or "cancel" in archive_type:
        return "not_a_bid", "notice is cancelled"
    if key in BID_TYPES:
        return "bid", f"type {current}"
    if key in PRESOLICITATION_TYPES:
        return "presolicitation", "presolicitation: advance notice, not yet accepting bids"
    if key in NON_BID_TYPES:
        return "not_a_bid", f"current type is {current}, which does not accept bids"
    if not current:
        return "uncertain", "no notice type"
    return "uncertain", f"unrecognized notice type {current!r}"


def classify(records, now):
    """Return a list of dicts: record, bucket, deadline, location, type, reasons."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    out = []
    for r in records:
        d_status, d_reason = deadline_status(r, now)
        l_status, l_reason = location_status(r)
        t_status, t_reason = type_status(r)
        sam_active = str(r.get("samActive") or "").strip().lower()

        if r.get("versionConflict"):
            bucket, reasons = "needs_review", ["the pull returned conflicting copies of this notice"]
        elif sam_active == "no":
            bucket, reasons = "sam_inactive", ['SAM.gov reports active = "No" (archived)']
        elif t_status in ("not_a_bid", "presolicitation"):
            bucket, reasons = t_status, [t_reason]
        elif t_status == "uncertain":
            bucket, reasons = "needs_review", [t_reason]
        elif d_status == "closed":
            bucket, reasons = "expired", [d_reason]
        elif l_status == "overseas":
            bucket, reasons = "overseas", [l_reason]
        elif d_status == "uncertain" or l_status == "uncertain":
            bucket = "needs_review"
            reasons = [x for s, x in ((d_status, d_reason), (l_status, l_reason)) if s == "uncertain"]
        else:
            bucket, reasons = "active", []
        out.append({
            "record": r,
            "bucket": bucket,
            "deadline": d_status,
            "location": l_status,
            "type": t_status,
            "reasons": reasons,
        })
    return out


BUCKETS = ("active", "expired", "overseas", "presolicitation", "not_a_bid", "sam_inactive", "needs_review")


def active_us(records, now):
    return [c["record"] for c in classify(records, now) if c["bucket"] == "active"]


def bucket_counts(classified):
    counts = {b: 0 for b in BUCKETS}
    for c in classified:
        counts[c["bucket"]] += 1
    return counts


def parse_now(text):
    """Parse an ISO 8601 instant with an explicit offset (used for a fixed clock)."""
    kind, instant, _ = parse_deadline(text)
    if kind != "exact":
        raise ValueError("clock override must be a full timestamp with a UTC offset, e.g. 2026-12-18T15:00:00Z")
    return instant


def site_sections(classified):
    """Split classified notices into the three lists the site shows.

    open_bids      bucket "active" only (strict).
    upcoming       presolicitations with a confirmed U.S. location whose
                   deadline (if any) has not definitely passed. Archived,
                   cancelled and conflicting notices are already in other
                   buckets, so they cannot reach this list.
    check_deadline solicitations with a confirmed U.S. location held *only*
                   because the deadline has no closing time or time zone and
                   may or may not have passed. Missing or unreadable
                   deadlines, unknown locations and conflicts are excluded.

    The lists come from different buckets and never overlap.
    """
    open_bids, upcoming, check_deadline = [], [], []
    for c in classified:
        r = c["record"]
        if c["bucket"] == "active":
            open_bids.append(r)
        elif c["bucket"] == "presolicitation" and c["location"] == "us" and c["deadline"] != "closed":
            upcoming.append(r)
        elif (c["bucket"] == "needs_review" and c["type"] == "bid" and c["location"] == "us"
              and c["deadline"] == "uncertain" and len(c["reasons"]) == 1
              and not r.get("versionConflict")
              and parse_deadline(deadline_value(r))[0] in ("date_only", "local_time")):
            check_deadline.append(r)
    ids = [id(r) for r in open_bids + upcoming + check_deadline]
    assert len(ids) == len(set(ids)), "site sections overlap"
    return open_bids, upcoming, check_deadline
