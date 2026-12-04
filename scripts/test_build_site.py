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
ORIGIN = "https://fedtrade-directory.vercel.app"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


class BuildSiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "data").mkdir()
        (self.root / "scripts" / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
        bids = [
            {"state": "PA", "city": "Lancaster", "title": "Domestic notice"},
            {"state": "PA-8", "city": "Panama", "title": "Overseas notice"},
            {"state": "DC", "city": "Washington", "title": "D.C. notice"},
            {"state": "", "title": "Unspecified notice"},
        ]
        for index, bid in enumerate(bids, start=1):
            bid.update(naicsCode="238220", samUrl=f"https://sam.gov/example/{index}")
        (self.root / "data/bids.json").write_text(json.dumps({"bids": bids}))
        (self.root / "data/featured_vendors.json").write_text('{"vendors":[]}')

    def build(self, url, check=True):
        return subprocess.run(
            [sys.executable, str(self.root / "scripts" / SCRIPT.name)],
            env={**os.environ, "SITE_URL": url},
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

    def test_overseas_notices_are_filterable_but_not_us_state_hubs(self):
        self.build("")
        public = self.root / "public"
        index = (public / "index.html").read_text()
        trade = (public / "trades/238220/index.html").read_text()
        pa = (public / "states/pa/index.html").read_text()
        self.assertIn('<optgroup label="Other locations"><option value="PA-8">PA-8', index)
        self.assertIn('data-state="PA-8"', index)
        for page in (index, trade):
            self.assertIn("Overseas notice", page)
            self.assertIn("https://sam.gov/example/2", page)
            self.assertIn("Unspecified notice", page)
        self.assertIn("Domestic notice", pa)
        self.assertNotIn("Overseas notice", pa)
        self.assertFalse((public / "states/pa-8").exists())
        self.assertNotIn("/states/pa-8", (public / "sitemap.xml").read_text())

    def test_custom_origin_and_invalid_value(self):
        self.build(" https://bids.example.com/ ")
        self.assertIn("https://bids.example.com/", (self.root / "public/sitemap.xml").read_text())
        self.assertNotEqual(self.build("/relative", check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
