"""Regression checks for the generated directory; no network or account access."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

SCRIPT = Path(__file__).with_name("build_site.py")
HELPER = Path(__file__).with_name("bid_status.py")
FIXED_NOW = "2026-12-18T15:00:00Z"
ORIGIN = "https://fedtrade-directory.vercel.app"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def section(html, sid):
    """Text of the <section id=sid> block, or "" if the page has none."""
    start = html.find(f'id="{sid}"')
    return "" if start < 0 else html[start:html.find("</section>", start)]


class BuildSiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "data").mkdir()
        for source in (SCRIPT, HELPER):
            (self.root / "scripts" / source.name).write_bytes(source.read_bytes())
        open_deadline = {"responseDeadline": "2027-01-15", "responseDeadlineRaw": "2027-01-15T14:00:00-05:00"}
        bids = [
            {"state": "PA", "city": "Lancaster", "title": "Domestic notice", **open_deadline},
            {"state": "PA-8", "city": "Panama", "title": "Overseas notice", **open_deadline},
            {"state": "DC", "city": "Washington", "title": "D.C. notice", **open_deadline},
            {"state": "", "title": "Unspecified notice", **open_deadline},
            {"state": "TX", "city": "Waco", "title": "Expired notice",
             "responseDeadline": "2026-12-17", "responseDeadlineRaw": "2026-12-17T16:00:00-06:00"},
            {"state": "VA", "city": "Hampton", "title": "Closes today notice",
             "responseDeadline": "2026-12-18", "responseDeadlineRaw": "2026-12-18"},
            {"state": "", "countryCode": "USA", "title": "U.S. no-state notice", **open_deadline},
            {"state": "PA", "city": "Erie", "title": "Presolicitation notice", "noticeType": "Presolicitation",
             **open_deadline},
        ]
        for index, bid in enumerate(bids, start=1):
            bid.setdefault("noticeType", "Solicitation")
            bid.update(noticeId=f"n{index}", naicsCode="238220", samUrl=f"https://sam.gov/example/{index}")
        (self.root / "data/bids.json").write_text(json.dumps({"bids": bids}))
        (self.root / "data/featured_vendors.json").write_text('{"vendors":[]}')

    def build(self, url, check=True):
        return subprocess.run(
            [sys.executable, str(self.root / "scripts" / SCRIPT.name)],
            env={**os.environ, "SITE_URL": url, "FEDTRADE_NOW": FIXED_NOW},
            check=check, capture_output=True, text=True,
        )

    def test_empty_actions_url_produces_absolute_crawl_metadata(self):
        self.build("  ")
        public = self.root / "public"
        urls = [e.text for e in ET.parse(public / "sitemap.xml").findall(".//sm:loc", NS)]
        self.assertIn(f"{ORIGIN}/states/pa", urls)
        self.assertIn(f"{ORIGIN}/states/dc", urls)
        self.assertEqual(len(urls), len(set(urls)))
        for url in urls:
            self.assertTrue(url.startswith(ORIGIN + "/"))
            target = public / urlsplit(url).path.lstrip("/") / "index.html"
            self.assertIn(f'rel="canonical" href="{url}"', target.read_text())
        self.assertIn(f"Sitemap: {ORIGIN}/sitemap.xml", (public / "robots.txt").read_text())

    def test_only_confirmed_active_us_notices_are_listed(self):
        result = self.build("")
        public = self.root / "public"
        index = (public / "index.html").read_text()
        trade = (public / "trades/238220/index.html").read_text()
        pa = (public / "states/pa/index.html").read_text()
        for page in (index, trade):
            open_bids, upcoming, check = (section(page, i) for i in ("open-bids", "upcoming", "check-deadline"))
            for title in ("Domestic notice", "D.C. notice", "U.S. no-state notice"):
                self.assertIn(title, open_bids)
                self.assertNotIn(title, upcoming + check)
            self.assertIn("Presolicitation notice", upcoming)
            self.assertIn("Not accepting bids yet", upcoming)
            self.assertIn("Closes today notice", check)
            self.assertIn("Check deadline on SAM.gov", check)
            self.assertNotIn("Presolicitation notice", open_bids + check)
            self.assertNotIn("Closes today notice", open_bids + upcoming)
            for title in ("Overseas notice", "Unspecified notice", "Expired notice"):
                self.assertNotIn(title, page)
        check = section(index, "check-deadline")
        self.assertIn("2026-12-18<div", check)
        self.assertIn("Closing time and time zone not given", check)
        self.assertNotIn("00:00", check)
        self.assertNotIn("midnight", check.lower())
        self.assertIn("https://sam.gov/example/6", check)
        self.assertIn("https://sam.gov/example/8", section(index, "upcoming"))
        self.assertIn("<strong>3</strong> active solicitations", index)
        self.assertIn("1 upcoming · 1 to check on SAM.gov (listed separately, not counted as open)", index)
        self.assertIn('id="visible-count" style="font-size:13px;color:var(--muted);margin:0 0 10px;">3 active', index)
        self.assertIn("Not in the open-bid list: 1 past their response deadline; "
                      "1 performed outside the U.S.; 1 presolicitations (not yet accepting bids); "
                      "2 missing or ambiguous type, deadline or location", index)
        self.assertNotIn("PA-8", index)
        self.assertIn("2027-01-15 14:00 UTC-05:00", index)
        self.assertIn("Domestic notice", pa)
        self.assertFalse((public / "states/pa-8").exists())
        # TX's only notice has expired, but TX is a published hub, so its page stays.
        self.assertIn("No confirmed open bids for TX in this snapshot.",
                      (public / "states/tx/index.html").read_text())
        self.assertNotIn("/states/pa-8", (public / "sitemap.xml").read_text())
        self.assertIn("Listed 3 of 8 notices", result.stdout)
        # Source records are untouched.
        self.assertEqual(len(json.loads((self.root / "data/bids.json").read_text())["bids"]), 8)

    def test_published_state_hubs_are_kept_with_an_honest_empty_state(self):
        for d in ("me", "va", "tx", "pa-8", "zz"):
            hub = self.root / "public/states" / d
            hub.mkdir(parents=True)
            (hub / "index.html").write_text("old")
        self.build("")
        public = self.root / "public"
        sitemap = (public / "sitemap.xml").read_text()
        for st in ("me", "va", "tx", "pa", "dc"):
            self.assertTrue((public / f"states/{st}/index.html").exists(), st)
            self.assertIn(f"{ORIGIN}/states/{st}<", sitemap)
        for junk in ("pa-8", "zz"):
            self.assertFalse((public / f"states/{junk}").exists())
        tx = (public / "states/tx/index.html").read_text()
        self.assertIn("No confirmed open bids for TX in this snapshot.", tx)
        self.assertIn("Other open opportunities may exist", tx)
        self.assertIn("1 past their response deadline", tx)
        self.assertNotIn("No active solicitations", tx)
        me = (public / "states/me/index.html").read_text()
        self.assertIn("No confirmed open bids for ME in this snapshot.", me)
        va = (public / "states/va/index.html").read_text()
        self.assertIn("No confirmed open bids for VA in this snapshot.", va)
        self.assertIn("Closes today notice", section(va, "check-deadline"))
        self.assertIn("Not in the open-bid list: 1 missing or ambiguous", va)
        self.assertEqual(section(tx, "upcoming") + section(tx, "check-deadline"), "")
        pills = section((public / "index.html").read_text(), "state-links")
        for st in ("ME", "VA", "TX", "PA", "DC"):
            self.assertIn(f'href="/states/{st.lower()}">{st} (', pills)
        self.assertIn(">ME (0)<", pills)
        self.assertNotIn("PA-8", pills)

    def test_records_in_the_current_sync_format(self):
        # main's sync_sam.py stores date-only deadlines and no country,
        # active flag or raw deadline. The build must still work with them.
        bids = [
            {"noticeId": "a", "noticeType": "Solicitation", "state": "PA", "responseDeadline": "2027-01-15",
             "title": "Open PA solicitation"},
            {"noticeId": "b", "noticeType": "Combined Synopsis/Solicitation", "state": "NC",
             "responseDeadline": "2026-12-20", "title": "Closes in two days"},
            # With no time or zone, a next-day deadline may already have passed
            # somewhere (UTC+14) by 10:00 UTC, so it is held for review.
            {"noticeId": "g", "noticeType": "Solicitation", "state": "NC",
             "responseDeadline": "2026-12-19", "title": "Closes tomorrow"},
            {"noticeId": "c", "noticeType": "Solicitation", "state": "VA", "responseDeadline": "2026-12-18",
             "title": "Closes today"},
            {"noticeId": "d", "noticeType": "Presolicitation", "state": "PA", "responseDeadline": "2027-01-15",
             "title": "PA presolicitation"},
            {"noticeId": "e", "noticeType": "Solicitation", "state": "", "responseDeadline": "2027-01-15",
             "title": "No location"},
            {"noticeId": "f", "noticeType": "Solicitation", "state": "ES-MD", "responseDeadline": "2027-01-15",
             "title": "Madrid"},
        ]
        for b in bids:
            b.update(naicsCode="561720", samUrl="https://sam.gov/x")
        (self.root / "data/bids.json").write_text(json.dumps({"updatedAt": "2026-12-18T10:00:00Z", "bids": bids}))
        result = self.build("")
        index = (self.root / "public/index.html").read_text()
        open_bids, upcoming, check = (section(index, i) for i in ("open-bids", "upcoming", "check-deadline"))
        for title in ("Open PA solicitation", "Closes in two days"):
            self.assertIn(title, open_bids)
        for title in ("Closes tomorrow", "Closes today"):
            self.assertIn(title, check)
            self.assertNotIn(title, open_bids)
        self.assertIn("PA presolicitation", upcoming)
        self.assertNotIn("PA presolicitation", open_bids)
        for title in ("No location", "Madrid"):
            self.assertNotIn(title, index)
        self.assertIn("Sections: open=2 upcoming=1 check_deadline=2", result.stdout)
        self.assertIn(">2027-01-15<", index)  # date-only deadline shown as stored
        self.assertIn("Listed 2 of 7 notices", result.stdout)

    def write_bids(self, bids):
        for b in bids:
            b.setdefault("noticeType", "Solicitation")
            b.setdefault("naicsCode", "238220")
            b.setdefault("samUrl", "https://sam.gov/x")
            b.setdefault("responseDeadline", "2027-01-15")
        (self.root / "data/bids.json").write_text(json.dumps({"bids": bids}))

    def test_missing_pa_page_is_restored_from_the_published_baseline(self):
        # Regression: a sync with no PA notices deleted public/states/pa on main.
        self.write_bids([{"noticeId": "v", "state": "VA", "title": "Virginia notice"}])
        self.assertFalse((self.root / "public/states/pa").exists())
        self.build("")
        public = self.root / "public"
        pa = (public / "states/pa/index.html").read_text()
        self.assertIn("No confirmed open bids for PA in this snapshot.", pa)
        self.assertIn("Other open opportunities may exist; search SAM.gov directly before deciding.", pa)
        self.assertIn(f'rel="canonical" href="{ORIGIN}/states/pa"', pa)
        pills = section((public / "index.html").read_text(), "state-links")
        self.assertIn('<a class="state-pill" href="/states/pa">PA (0)</a>', pills)
        urls = [e.text for e in ET.parse(public / "sitemap.xml").findall(".//sm:loc", NS)]
        self.assertIn(f"{ORIGIN}/states/pa", urls)
        # All 35 published hubs, and nothing else, with only VA having notices.
        hubs = sorted(p.name for p in (public / "states").iterdir())
        self.assertEqual(len(hubs), 35)
        self.assertEqual(sum(1 for u in urls if "/states/" in u), 35)
        self.assertEqual(pills.count('class="state-pill"'), 35)

    def test_new_state_page_stays_reachable_after_its_last_bid_disappears(self):
        self.write_bids([{"noticeId": "m", "state": "MT", "title": "Montana notice"}])
        self.build("")
        self.assertIn("Montana notice", (self.root / "public/states/mt/index.html").read_text())
        self.write_bids([{"noticeId": "v", "state": "VA", "title": "Virginia notice"}])
        self.build("")
        public = self.root / "public"
        self.assertIn("No confirmed open bids for MT in this snapshot.",
                      (public / "states/mt/index.html").read_text())
        self.assertIn(f"{ORIGIN}/states/mt<", (public / "sitemap.xml").read_text())
        self.assertIn('href="/states/mt">MT (0)', (public / "index.html").read_text())
        self.assertEqual(len(list((public / "states").iterdir())), 36)

    def test_invalid_clock_override_fails(self):
        result = subprocess.run(
            [sys.executable, str(self.root / "scripts" / SCRIPT.name)],
            env={**os.environ, "FEDTRADE_NOW": "2026-12-18"}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)

    def test_custom_origin_and_invalid_value(self):
        self.build(" https://bids.example.com/ ")
        self.assertIn("https://bids.example.com/", (self.root / "public/sitemap.xml").read_text())
        self.assertNotEqual(self.build("/relative", check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
