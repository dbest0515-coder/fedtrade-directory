#!/usr/bin/env python3
"""
Daily SAM.gov Opportunities API Sync Script (Zero third-party dependencies).
Fetches active federal solicitations for 4 Commercial Trades & Facilities NAICS codes:
  - 238220: Plumbing, Heating, and Air-Conditioning Contractors
  - 238210: Electrical Contractors and Other Wiring Installation Contractors
  - 561720: Janitorial Services
  - 561210: Facilities Support Services

Makes 4 requests/day total (1 per NAICS code, limit=1000) to stay well within
SAM.gov's 10 requests/day personal API key limit.
"""

import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NAICS_CONFIG = {
    "238220": "Plumbing, Heating & HVAC",
    "238210": "Electrical & Wiring",
    "561720": "Janitorial Services",
    "561210": "Facilities Support Services",
}

SAM_ENDPOINT = "https://api.sam.gov/opportunities/v2/search"
DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "bids.json")


def fetch_naics_notices(api_key: str, naics: str, days_back: int = 30) -> list:
    today = datetime.date.today()
    start = today - datetime.timedelta(days=days_back)
    params = {
        "api_key": api_key,
        "ncode": naics,
        "ptype": "o,k,p",  # Solicitations, Combined Synopsis/Solicitations, Presolicitations
        "postedFrom": start.strftime("%m/%d/%Y"),
        "postedTo": today.strftime("%m/%d/%Y"),
        "limit": "1000",
        "offset": "0",
    }
    url = f"{SAM_ENDPOINT}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "FedTradeDirectory/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return payload.get("opportunitiesData", [])
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:300]
        print(f"[WARN] SAM.gov HTTP {e.code} for NAICS {naics}: {body}", file=sys.stderr)
        return []
    except Exception as e:
        print(f"[WARN] Request failed for NAICS {naics}: {e}", file=sys.stderr)
        return []


def summarize_with_gemini(gemini_key: str, record: dict) -> str:
    """Optional 2-sentence plain-English summary via Gemini Flash REST API."""
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(gemini_key)}"
    )
    prompt = (
        "Summarize this federal contract solicitation in 1 concise, plain-English sentence "
        "(max 28 words) for a commercial trade contractor. State the work type, location, "
        "and set-aside if any. No fluff.\n"
        f"Title: {record['title']}\n"
        f"Trade: {record['tradeLabel']}\n"
        f"Agency: {record['agency']}\n"
        f"Location: {record['city']}, {record['state']}\n"
        f"Set-Aside: {record['setAside'] or 'Open / Unrestricted'}"
    )
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 80},
    }).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            return " ".join(text.split())
    except Exception:
        return build_fallback_summary(record)


def build_fallback_summary(record: dict) -> str:
    loc = ", ".join(p for p in [record.get("city"), record.get("state")] if p) or "US Federal Facility"
    sa = record.get("setAside") or "Open competition"
    return f"{record['tradeLabel']} solicitation from {record['agency']} in {loc} ({sa})."


def normalize_notice(raw: dict, naics: str) -> dict:
    pop = raw.get("placeOfPerformance") or {}
    state_obj = pop.get("state") or {}
    city_obj = pop.get("city") or {}
    state_code = (state_obj.get("code") or "").strip().upper()
    city_name = (city_obj.get("name") or "").strip().title()
    notice_id = str(raw.get("noticeId") or "").strip()
    deadline_raw = str(raw.get("responseDeadLine") or "").strip()
    deadline = deadline_raw[:10] if len(deadline_raw) >= 10 else ""
    posted_raw = str(raw.get("postedDate") or "").strip()
    posted = posted_raw[:10] if len(posted_raw) >= 10 else ""

    record = {
        "noticeId": notice_id,
        "solicitationNumber": str(raw.get("solicitationNumber") or "").strip(),
        "title": str(raw.get("title") or "Untitled Solicitation").strip(),
        "naicsCode": naics,
        "tradeLabel": NAICS_CONFIG[naics],
        "noticeType": str(raw.get("type") or "Solicitation").strip(),
        "setAside": str(raw.get("typeOfSetAside") or "").strip(),
        "setAsideDesc": str(raw.get("typeOfSetAsideDescription") or "").strip(),
        "state": state_code,
        "city": city_name,
        "agency": str(raw.get("fullParentPathName") or raw.get("department") or "Federal Agency").split(".")[0].strip(),
        "postedDate": posted,
        "responseDeadline": deadline,
        "samUrl": str(raw.get("uiLink") or f"https://sam.gov/opp/{notice_id}/view"),
        "aiSummary": "",
    }
    return record


def load_existing() -> dict:
    if not os.path.exists(DATA_PATH):
        return {}
    try:
        with open(DATA_PATH, encoding="utf-8") as f:
            payload = json.load(f)
            return {b["noticeId"]: b for b in payload.get("bids", []) if b.get("noticeId")}
    except Exception:
        return {}


def main():
    api_key = os.environ.get("SAM_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if not api_key:
        print("[ERROR] SAM_API_KEY environment variable is not set.", file=sys.stderr)
        sys.exit(1)

    existing_map = load_existing()
    today_str = datetime.date.today().isoformat()
    collected = {}
    llm_calls = 0
    max_llm_calls_per_run = 40  # Keeps daily LLM spend under a few cents

    for naics in NAICS_CONFIG:
        raw_list = fetch_naics_notices(api_key, naics)
        print(f"Fetched {len(raw_list)} notices for NAICS {naics}")
        for raw in raw_list:
            rec = normalize_notice(raw, naics)
            nid = rec["noticeId"]
            if not nid:
                continue
            # Skip already-expired solicitations
            if rec["responseDeadline"] and rec["responseDeadline"] < today_str:
                continue
            # Reuse existing AI summary if we already summarized this notice
            prev = existing_map.get(nid)
            if prev and prev.get("aiSummary"):
                rec["aiSummary"] = prev["aiSummary"]
            elif gemini_key and llm_calls < max_llm_calls_per_run:
                rec["aiSummary"] = summarize_with_gemini(gemini_key, rec)
                llm_calls += 1
            else:
                rec["aiSummary"] = build_fallback_summary(rec)
            collected[nid] = rec
        time.sleep(1.1)  # Respect SAM.gov 1 req/sec guideline

    bids = sorted(
        collected.values(),
        key=lambda x: (x["responseDeadline"] or "9999-12-31", x["postedDate"]),
    )

    output = {
        "updatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "isSampleData": False,
        "totalActive": len(bids),
        "bids": bids,
    }

    os.makedirs(os.path.dirname(DATA_PATH), exist_ok=True)
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"Saved {len(bids)} active bids to {DATA_PATH} (new LLM summaries: {llm_calls})")


if __name__ == "__main__":
    main()
