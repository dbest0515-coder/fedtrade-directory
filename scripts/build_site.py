#!/usr/bin/env python3
"""
Static Site Generator for FedTrade Directory (Zero third-party dependencies).
Reads data/bids.json and data/featured_vendors.json and generates:
  - public/index.html (searchable master directory)
  - public/trades/<naics>/index.html (SEO hub per NAICS trade)
  - public/states/<state>/index.html (SEO hub per state with active bids)
  - public/sitemap.xml & public/robots.txt

Only notices that bid_status.py confirms as active U.S. results are listed.
Expired, overseas, superseded and uncertain notices stay in data/bids.json but
are left out of every page, with a count of what was held back.
"""

import datetime
import html
import json
import os
import re
import shutil
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bid_status import US_STATES, bucket_counts, classify, parse_deadline, parse_now, site_sections  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(ROOT, "data")
PUBLIC_DIR = os.path.join(ROOT, "public")

SITE_NAME = os.environ.get("SITE_NAME", "FedTrade Bids")
DEFAULT_SITE_URL = "https://fedtrade-directory.vercel.app"


def site_origin():
    # GitHub Actions passes an empty string when the repository variable is unset.
    origin = (os.environ.get("SITE_URL", "").strip() or DEFAULT_SITE_URL).rstrip("/")
    url = urlsplit(origin)
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username
            or url.password or url.path or url.query or url.fragment
            or any(char.isspace() for char in origin)):
        raise ValueError("SITE_URL must be an absolute HTTP(S) origin")
    return origin


SITE_URL = site_origin()
US_STATE_CODES = US_STATES

# State hub URLs that were live at commit e75abaa (2026-12-17). These pages
# are always built, even with no notices, so published links never return
# 404. States published later are kept through the existing public/ folders.
PUBLISHED_STATE_HUBS = frozenset("""
AK AR AZ CA CO DC FL IA ID IL IN KS KY MD ME MO NC NE NH NJ NM NY OR PA RI
SC SD TN TX VA VT WA WI WV WY
""".split())


def build_clock():
    # FEDTRADE_NOW pins the clock for tests and reproducible local builds.
    override = os.environ.get("FEDTRADE_NOW", "").strip()
    return parse_now(override) if override else datetime.datetime.now(datetime.timezone.utc)
STRIPE_CHECKOUT_URL = os.environ.get("STRIPE_CHECKOUT_URL", "#get-featured")

NAICS_META = {
    "238220": {
        "name": "Plumbing, Heating & HVAC",
        "desc": "Active federal plumbing, boiler, chiller, and commercial HVAC solicitations from SAM.gov.",
    },
    "238210": {
        "name": "Electrical & Wiring",
        "desc": "Active federal electrical, switchgear, lighting, and backup generator solicitations from SAM.gov.",
    },
    "561720": {
        "name": "Janitorial Services",
        "desc": "Active federal custodial, VA hospital cleaning, and commercial janitorial bids from SAM.gov.",
    },
    "561210": {
        "name": "Facilities Support Services",
        "desc": "Active federal base operations, building maintenance, and integrated facilities support bids.",
    },
}

CSS = """
:root {
  --bg: #ffffff;
  --surface: #f7f9fb;
  --ink: #0f172a;
  --muted: #475569;
  --line: #e2e8f0;
  --accent: #0d7377;
  --accent-dark: #084c4e;
  --badge-bg: #e6f4f4;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.55;
}
a { color: var(--accent-dark); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 1120px; margin: 0 auto; padding: 0 20px; }
header {
  border-bottom: 1px solid var(--line);
  padding: 16px 0;
  background: #fff;
}
.nav { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }
.brand { font-weight: 800; font-size: 20px; color: var(--ink); letter-spacing: -0.02em; }
.nav-links { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; font-size: 14px; }
.btn {
  display: inline-block;
  background: var(--accent);
  color: #fff !important;
  padding: 9px 16px;
  border-radius: 6px;
  font-weight: 600;
  font-size: 14px;
  text-decoration: none !important;
}
.btn:hover { background: var(--accent-dark); }
.hero { padding: 40px 0 28px; border-bottom: 1px solid var(--line); }
.hero h1 { font-size: clamp(28px, 4vw, 40px); line-height: 1.15; margin: 0 0 12px; letter-spacing: -0.02em; }
.hero p { color: var(--muted); max-width: 68ch; margin: 0 0 16px; font-size: 16px; }
.meta-bar { font-size: 13px; color: var(--muted); display: flex; gap: 16px; flex-wrap: wrap; }
.banner {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #92400e;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: 13px;
  margin-top: 16px;
}
.section { padding: 28px 0; }
.section h2 { font-size: 20px; margin: 0 0 14px; }
.grid-trades { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; }
.card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 16px;
  background: var(--surface);
}
.card h3 { margin: 0 0 6px; font-size: 16px; }
.card p { margin: 0; font-size: 13px; color: var(--muted); }
.vendor-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
.vendor-card {
  border: 1px solid var(--accent);
  background: #f0fdfa;
  border-radius: 8px;
  padding: 16px;
}
.badge {
  display: inline-block;
  font-size: 12px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--badge-bg);
  color: var(--accent-dark);
}
.controls {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.controls input, .controls select {
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: 6px;
  font-size: 14px;
  background: #fff;
}
.controls input { flex: 1 1 240px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th {
  text-align: left;
  font-size: 12px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
  padding: 10px 10px 10px 0;
  border-bottom: 2px solid var(--ink);
}
td {
  padding: 12px 10px 12px 0;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
}
.bid-title { font-weight: 600; color: var(--ink); display: block; margin-bottom: 4px; }
.bid-summary { font-size: 13px; color: var(--muted); }
.section-note { font-size: 14px; color: var(--muted); max-width: 75ch; margin: 0 0 12px; }
.badge-wait { background: #eef2ff; color: #3730a3; }
.badge-check { background: #fffbeb; color: #92400e; }
table.secondary { font-size: 13px; }
.nowrap { white-space: nowrap; }
.state-pills { display: flex; flex-wrap: wrap; gap: 8px; }
.state-pill {
  padding: 5px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  font-size: 13px;
  background: #fff;
}
footer {
  border-top: 1px solid var(--line);
  padding: 28px 0 44px;
  margin-top: 32px;
  font-size: 13px;
  color: var(--muted);
}
@media (max-width: 720px) {
  th.hide-sm, td.hide-sm { display: none; }
}
"""

FILTER_JS = """
<script>
(function() {
  const q = document.getElementById('q');
  const trade = document.getElementById('f-trade');
  const state = document.getElementById('f-state');
  const sa = document.getElementById('f-sa');
  const rows = Array.from(document.querySelectorAll('tbody tr[data-search]'));
  const countEl = document.getElementById('visible-count');
  function apply() {
    const qv = (q ? q.value : '').toLowerCase().trim();
    const tv = trade ? trade.value : '';
    const sv = state ? state.value : '';
    const sav = sa ? sa.value : '';
    let shown = 0;
    rows.forEach(r => {
      const ok =
        (!qv || r.dataset.search.includes(qv)) &&
        (!tv || r.dataset.naics === tv) &&
        (!sv || r.dataset.state === sv) &&
        (!sav || r.dataset.setaside === sav);
      r.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    if (countEl) countEl.textContent = shown + ' active solicitations shown';
  }
  [q, trade, state, sa].forEach(el => el && el.addEventListener('input', apply));
})();
</script>
"""


def esc(val) -> str:
    return html.escape(str(val or ""))


def render_layout(title: str, description: str, canonical: str, body_html: str, include_filter_js: bool = False) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)} | {esc(SITE_NAME)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
<style>{CSS}</style>
</head>
<body>
<header>
  <div class="wrap nav">
    <a class="brand" href="/">{esc(SITE_NAME)}</a>
    <nav class="nav-links">
      <a href="/trades/238220">HVAC &amp; Plumbing</a>
      <a href="/trades/238210">Electrical</a>
      <a href="/trades/561720">Janitorial</a>
      <a href="/trades/561210">Facilities</a>
      <a class="btn" href="{esc(STRIPE_CHECKOUT_URL)}">Get Featured ($149/mo)</a>
    </nav>
  </div>
</header>
<main class="wrap">
{body_html}
</main>
<footer>
  <div class="wrap">
    Data synced daily from the official <a href="https://open.gsa.gov/api/get-opportunities-public-api/" target="_blank" rel="noopener noreferrer">SAM.gov Opportunities Public API</a>. Verify all deadlines and solicitation attachments directly on SAM.gov before bidding.
  </div>
</footer>
{FILTER_JS if include_filter_js else ""}
</body>
</html>
"""


def render_vendors(vendors: list) -> str:
    active = [v for v in vendors if v.get("status") == "active"]
    if not active:
        return f"""
        <section class="section" id="get-featured">
          <h2>Featured Contractors &amp; Bonding Partners</h2>
          <div class="vendor-card">
            <span class="badge">Sponsored Slot Open</span>
            <h3 style="margin:8px 0 4px;">Put your firm in front of active federal bidders</h3>
            <p style="margin:0 0 12px;font-size:14px;color:var(--muted);">Featured listings appear at the top of matching NAICS and state bid hubs. Self-serve via Stripe Checkout.</p>
            <a class="btn" href="{esc(STRIPE_CHECKOUT_URL)}">Claim Featured Slot ($149/mo)</a>
          </div>
        </section>
        """
    cards = []
    for v in active:
        cards.append(f"""
        <div class="vendor-card">
          <span class="badge">Featured Partner · NAICS {esc(v.get("naicsCode", ""))}</span>
          <h3 style="margin:8px 0 4px;"><a href="{esc(v.get("websiteUrl", "#"))}" target="_blank" rel="noopener noreferrer">{esc(v.get("companyName", ""))}</a></h3>
          <p style="margin:0;font-size:13px;color:var(--muted);">{esc(v.get("tagline", "Verified commercial trade & GovCon partner."))}</p>
        </div>
        """)
    return f"""
    <section class="section" id="get-featured">
      <h2>Featured Contractors &amp; Partners</h2>
      <div class="vendor-grid">{"".join(cards)}</div>
    </section>
    """


SNAPSHOT_SCOPE = (
    "This snapshot covers notices posted on SAM.gov in the last 30 days under NAICS "
    "238220, 238210, 561720 and 561210, refreshed once a day. Other open opportunities "
    "may exist; search SAM.gov directly before deciding."
)


def render_empty(where: str = "") -> str:
    return (f'<div class="empty-state"><p><strong>No confirmed open bids{esc(where)} in this snapshot.</strong></p>'
            f'<p style="font-size:13px;color:var(--muted);">{esc(SNAPSHOT_SCOPE)}</p></div>')


def render_bids_table(bids: list, where: str = "") -> str:
    if not bids:
        return render_empty(where)
    rows = []
    for b in bids:
        search_blob = f"{b.get('title','')} {b.get('agency','')} {b.get('city','')} {b.get('state','')} {b.get('naicsCode','')} {b.get('setAside','')}".lower()
        loc = ", ".join(p for p in [b.get("city"), b.get("state")] if p) or "US"
        sa_badge = f'<span class="badge">{esc(b.get("setAside"))}</span>' if b.get("setAside") else "Open"
        rows.append(f"""
        <tr data-search="{esc(search_blob)}" data-naics="{esc(b.get('naicsCode'))}" data-state="{esc(b.get('state'))}" data-setaside="{esc(b.get('setAside') or 'OPEN')}">
          <td>
            <a class="bid-title" href="{esc(b.get('samUrl'))}" target="_blank" rel="noopener noreferrer">{esc(b.get('title'))}</a>
            <div class="bid-summary">{esc(b.get('aiSummary'))}</div>
          </td>
          <td class="nowrap"><a href="/trades/{esc(b.get('naicsCode'))}">{esc(b.get('naicsCode'))}</a></td>
          <td class="nowrap">{esc(loc)}</td>
          <td class="hide-sm nowrap">{sa_badge}</td>
          <td class="nowrap">{esc(display_deadline(b))}</td>
        </tr>
        """)
    return f"""
    <table>
      <thead>
        <tr>
          <th>Solicitation &amp; Scope</th>
          <th>NAICS</th>
          <th>Location</th>
          <th class="hide-sm">Set-Aside</th>
          <th>Deadline</th>
        </tr>
      </thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
    """


def _location(b) -> str:
    return ", ".join(p for p in [b.get("city"), b.get("state")] if p) or "U.S. (state not listed)"


def _sam_link(b) -> str:
    return (f'<a class="bid-title" href="{esc(b.get("samUrl"))}" target="_blank" '
            f'rel="noopener noreferrer">{esc(b.get("title"))}</a>')


def render_upcoming(items: list) -> str:
    """Presolicitations: shown apart from open bids, never counted as open."""
    if not items:
        return ""
    rows = "".join(f"""
        <tr>
          <td>{_sam_link(b)}<div class="bid-summary"><span class="badge badge-wait">Not accepting bids yet</span> <a href="{esc(b.get('samUrl'))}" target="_blank" rel="noopener noreferrer">View on SAM.gov</a></div></td>
          <td class="nowrap"><a href="/trades/{esc(b.get('naicsCode'))}">{esc(b.get('naicsCode'))}</a></td>
          <td class="nowrap">{esc(_location(b))}</td>
          <td class="nowrap">{esc(b.get('responseDeadline') or 'Not listed')}</td>
        </tr>""" for b in items)
    return f"""
    <section class="section" id="upcoming">
      <h2>Upcoming: Not Accepting Bids Yet ({len(items)})</h2>
      <p class="section-note">Presolicitations announce work an agency plans to put out for bid. They are not accepting bids yet and are not counted as open bids. Follow them on SAM.gov for the solicitation.</p>
      <table class="secondary">
        <thead><tr><th>Presolicitation</th><th>NAICS</th><th>Location</th><th>Response date on SAM.gov</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </section>
    """


def render_check_deadline(items: list) -> str:
    """Solicitations whose date lacks a closing time or time zone."""
    if not items:
        return ""
    rows = "".join(f"""
        <tr>
          <td>{_sam_link(b)}<div class="bid-summary"><span class="badge badge-check">Check deadline on SAM.gov</span> <a href="{esc(b.get('samUrl'))}" target="_blank" rel="noopener noreferrer">View on SAM.gov</a></div></td>
          <td class="nowrap"><a href="/trades/{esc(b.get('naicsCode'))}">{esc(b.get('naicsCode'))}</a></td>
          <td class="nowrap">{esc(_location(b))}</td>
          <td>{esc(b.get('responseDeadline'))}<div class="bid-summary">Closing time and time zone not given</div></td>
        </tr>""" for b in items)
    return f"""
    <section class="section" id="check-deadline">
      <h2>Check Deadline on SAM.gov ({len(items)})</h2>
      <p class="section-note">These solicitations report a response date without a closing time or time zone, so they may or may not still be accepting responses. They are not counted as open bids. Confirm the exact deadline on SAM.gov before relying on them.</p>
      <table class="secondary">
        <thead><tr><th>Solicitation</th><th>NAICS</th><th>Location</th><th>Reported response date</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </section>
    """


def display_deadline(b) -> str:
    raw = b.get("responseDeadlineRaw") or ""
    kind, _, _ = parse_deadline(raw)
    if kind == "exact":
        # Show the agency's own local time and offset, as SAM.gov sent it.
        m = re.search(r"(Z|[+-]\d{2}(?::?\d{2})?)$", raw.strip())
        zone = "UTC" if m.group(1) == "Z" else f"UTC{m.group(1)}"
        return f"{raw[:10]} {raw[11:16]} {zone}"
    return b.get("responseDeadline") or "See SAM"


def render_held_back(counts: dict) -> str:
    parts = []
    labels = [
        ("expired", "past their response deadline"),
        ("overseas", "performed outside the U.S."),
        ("presolicitation", "presolicitations (not yet accepting bids)"),
        ("not_a_bid", "award, cancelled or other non-bid notices"),
        ("sam_inactive", "archived on SAM.gov"),
        ("needs_review", "missing or ambiguous type, deadline or location (check SAM.gov)"),
    ]
    for key, label in labels:
        if counts.get(key):
            parts.append(f"{counts[key]} {label}")
    if not parts:
        return ""
    return ('<p class="held-back" style="font-size:13px;color:var(--muted);margin:0 0 10px;">'
            f"Not in the open-bid list: {esc('; '.join(parts))}.</p>")


def write_file(rel_path: str, content: str):
    full = os.path.join(PUBLIC_DIR, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


def main():
    with open(os.path.join(DATA_DIR, "bids.json"), encoding="utf-8") as f:
        bids_payload = json.load(f)
    with open(os.path.join(DATA_DIR, "featured_vendors.json"), encoding="utf-8") as f:
        vendors_payload = json.load(f)

    all_bids = bids_payload.get("bids", [])
    classified = classify(all_bids, build_clock())
    counts = bucket_counts(classified)
    # Every page below lists confirmed-active U.S. notices only.
    bids, upcoming, check_deadline = site_sections(classified)
    vendors = vendors_payload.get("vendors", [])
    updated_at = bids_payload.get("updatedAt", "")
    is_sample = bids_payload.get("isSampleData", False)

    # Keep every state hub URL that already exists, even when it has no
    # confirmed open bids today, so published links do not start returning 404.
    existing_hubs = set()
    states_dir = os.path.join(PUBLIC_DIR, "states")
    if os.path.isdir(states_dir):
        existing_hubs = {d.upper() for d in os.listdir(states_dir)
                         if d.upper() in US_STATE_CODES
                         and os.path.isfile(os.path.join(states_dir, d, "index.html"))}

    if os.path.exists(PUBLIC_DIR):
        shutil.rmtree(PUBLIC_DIR)
    os.makedirs(PUBLIC_DIR, exist_ok=True)

    location_codes = {b["state"] for b in bids if b.get("state")}
    states = sorted(location_codes & US_STATE_CODES)
    # Active notices can also be in U.S. territories (or have a U.S. country
    # code but no state); they are listed but get no state hub.
    other_locations = sorted(location_codes - US_STATE_CODES)
    set_asides = sorted({b["setAside"] for b in bids if b.get("setAside")})

    sample_banner = (
        '<div class="banner"><strong>Sample preview data:</strong> Add your <code>SAM_API_KEY</code> in GitHub Secrets and run the Daily SAM.gov Bid Sync workflow to populate live federal solicitations.</div>'
        if is_sample else ""
    )

    # 1. Home page
    trade_cards = []
    for code, meta in NAICS_META.items():
        cnt = sum(1 for b in bids if b.get("naicsCode") == code)
        trade_cards.append(f"""
        <a class="card" href="/trades/{code}">
          <span class="badge">NAICS {code} · {cnt} active</span>
          <h3 style="margin-top:8px;">{esc(meta['name'])}</h3>
          <p>{esc(meta['desc'])}</p>
        </a>
        """)

    def location_options(label, codes):
        if not codes:
            return ""
        options = "".join(f'<option value="{esc(code)}">{esc(code)}</option>' for code in codes)
        return f'<optgroup label="{esc(label)}">{options}</optgroup>'

    state_options = location_options("U.S. states and D.C.", states)
    state_options += location_options("Other U.S. locations", other_locations)
    sa_options = '<option value="OPEN">Open / Unrestricted</option>' + "".join(
        f'<option value="{esc(s)}">{esc(s)}</option>' for s in set_asides
    )
    trade_options = "".join(
        f'<option value="{code}">{code} — {esc(meta["name"])}</option>' for code, meta in NAICS_META.items()
    )
    # Every published hub stays linked, including states with no open bids today.
    hub_states = sorted(set(states) | existing_hubs | PUBLISHED_STATE_HUBS)
    state_pills = "".join(
        f'<a class="state-pill" href="/states/{s.lower()}">{esc(s)} ({sum(1 for b in bids if b.get("state") == s)})</a>'
        for s in hub_states
    )

    home_body = f"""
    <section class="hero">
      <h1>Live Federal Building Trades &amp; Facilities Solicitations</h1>
      <p>Daily-synced SAM.gov opportunities for commercial HVAC, plumbing, electrical, janitorial, and facilities maintenance contractors—filtered by NAICS, location, and small-business set-aside.</p>
      <div class="meta-bar">
        <span><strong>{len(bids)}</strong> active solicitations</span>
        <span>{len(upcoming)} upcoming · {len(check_deadline)} to check on SAM.gov (listed separately, not counted as open)</span>
        <span>Updated: {esc(updated_at)}</span>
        <span>Source: Official SAM.gov v2 API</span>
      </div>
      {sample_banner}
    </section>

    <section class="section">
      <h2>Browse by Trade (NAICS)</h2>
      <div class="grid-trades">{"".join(trade_cards)}</div>
    </section>

    {render_vendors(vendors)}

    <section class="section" id="open-bids">
      <h2>Filter Active Solicitations</h2>
      <div class="controls">
        <input id="q" type="search" placeholder="Search keyword, city, or agency (e.g. VA Hospital, HVAC)...">
        <select id="f-trade"><option value="">All Trades</option>{trade_options}</select>
        <select id="f-state" aria-label="Location"><option value="">All Locations</option>{state_options}</select>
        <select id="f-sa"><option value="">All Set-Asides</option>{sa_options}</select>
      </div>
      <p id="visible-count" style="font-size:13px;color:var(--muted);margin:0 0 10px;">{len(bids)} active solicitations shown</p>
      {render_held_back(counts)}
      {render_bids_table(bids)}
    </section>

    {render_upcoming(upcoming)}
    {render_check_deadline(check_deadline)}

    <section class="section" id="state-links">
      <h2>Browse by U.S. State or D.C.</h2>
      <div class="state-pills">{state_pills}</div>
    </section>
    """
    write_file(
        "index.html",
        render_layout(
            "Federal Building Trades & Facilities Bids",
            "Live SAM.gov federal contract solicitations for HVAC, plumbing, electrical, janitorial, and facilities support contractors.",
            f"{SITE_URL}/",
            home_body,
            include_filter_js=True,
        ),
    )

    sitemap_urls = [f"{SITE_URL}/"]

    # 2. Trade pages
    for code, meta in NAICS_META.items():
        tbids = [b for b in bids if b.get("naicsCode") == code]
        tvendors = [v for v in vendors if v.get("naicsCode") in (code, "ALL")]
        body = f"""
        <section class="hero">
          <span class="badge">NAICS {code}</span>
          <h1 style="margin-top:8px;">Federal {esc(meta['name'])} Solicitations</h1>
          <p>{esc(meta['desc'])}</p>
          <div class="meta-bar"><span><strong>{len(tbids)}</strong> active bids</span><span>Updated: {esc(updated_at)}</span></div>
        </section>
        {render_vendors(tvendors)}
        <section class="section" id="open-bids">
          <h2>Active NAICS {code} Opportunities</h2>
          {render_bids_table(tbids, f" for NAICS {code}")}
        </section>
        {render_upcoming([b for b in upcoming if b.get("naicsCode") == code])}
        {render_check_deadline([b for b in check_deadline if b.get("naicsCode") == code])}
        """
        write_file(
            f"trades/{code}/index.html",
            render_layout(
                f"NAICS {code} Federal {meta['name']} Bids",
                meta["desc"],
                f"{SITE_URL}/trades/{code}",
                body,
            ),
        )
        sitemap_urls.append(f"{SITE_URL}/trades/{code}")

    # 3. State pages: states with confirmed open bids, plus every hub that was
    # already published (new hubs are only created for states with open bids).
    for st in hub_states:
        sbids = [b for b in bids if b.get("state") == st]
        state_counts = bucket_counts([c for c in classified if c["record"].get("state") == st])
        body = f"""
        <section class="hero">
          <span class="badge">State Hub · {esc(st)}</span>
          <h1 style="margin-top:8px;">Federal Trade &amp; Facilities Bids in {esc(st)}</h1>
          <p>Active SAM.gov solicitations in {esc(st)} across HVAC/Plumbing (238220), Electrical (238210), Janitorial (561720), and Facilities Support (561210).</p>
          <div class="meta-bar"><span><strong>{len(sbids)}</strong> active bids</span><span>Updated: {esc(updated_at)}</span></div>
        </section>
        {render_vendors(vendors)}
        <section class="section" id="open-bids">
          <h2>Active Solicitations in {esc(st)}</h2>
          {render_held_back(state_counts)}
          {render_bids_table(sbids, f" for {st}")}
        </section>
        {render_upcoming([b for b in upcoming if b.get("state") == st])}
        {render_check_deadline([b for b in check_deadline if b.get("state") == st])}
        """
        write_file(
            f"states/{st.lower()}/index.html",
            render_layout(
                f"Federal Trade & Facilities Bids in {st}",
                f"Active federal HVAC, electrical, janitorial, and facilities solicitations in {st} synced daily from SAM.gov.",
                f"{SITE_URL}/states/{st.lower()}",
                body,
            ),
        )
        sitemap_urls.append(f"{SITE_URL}/states/{st.lower()}")

    # 4. Sitemap & robots.txt
    url_tags = "\n".join(f"  <url><loc>{esc(u)}</loc></url>" for u in sitemap_urls)
    write_file(
        "sitemap.xml",
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{url_tags}\n</urlset>\n',
    )
    write_file("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n")
    print(f"Built static site in {PUBLIC_DIR} with {len(sitemap_urls)} pages.")
    print(f"Sections: open={len(bids)} upcoming={len(upcoming)} check_deadline={len(check_deadline)}")
    print("Listed {} of {} notices: ".format(len(bids), len(all_bids))
          + ", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
