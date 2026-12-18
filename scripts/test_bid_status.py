"""Deadline, location and version rules for active U.S. results. Fixed clock, no network."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bid_status as bs  # noqa: E402

UTC = dt.timezone.utc


def at(text):
    return bs.parse_now(text)


def rec(**kw):
    base = {"noticeId": "n1", "solicitationNumber": "", "state": "VA", "countryCode": "USA",
            "postedDate": "2026-12-01", "noticeType": "Solicitation",
            "responseDeadline": "2027-01-15", "responseDeadlineRaw": "2027-01-15T14:00:00-05:00"}
    base.update(kw)
    return base


class DeadlineParsing(unittest.TestCase):
    def test_formats(self):
        cases = {
            "2026-12-18T16:00:00-05:00": ("exact", "2026-12-18T21:00:00+00:00"),
            "2026-12-18T16:00:00-0500": ("exact", "2026-12-18T21:00:00+00:00"),
            "2026-12-18T21:00:00Z": ("exact", "2026-12-18T21:00:00+00:00"),
            "2026-12-18T16:00:00.000-05:00": ("exact", "2026-12-18T21:00:00+00:00"),
            "2026-12-18 16:00-05": ("exact", "2026-12-18T21:00:00+00:00"),
        }
        for raw, (kind, iso) in cases.items():
            with self.subTest(raw=raw):
                k, earliest, latest = bs.parse_deadline(raw)
                self.assertEqual(k, kind)
                self.assertEqual(earliest.isoformat(), iso)
                self.assertEqual(earliest, latest)

    def test_missing_and_invalid(self):
        for raw in (None, "", "   "):
            self.assertEqual(bs.parse_deadline(raw)[0], "missing")
        for raw in ("TBD", "12/18/2026", "2026-02-30", "2026-12-18T25:00:00Z", "2026-12-18T10:00:00+15:00"):
            with self.subTest(raw=raw):
                self.assertEqual(bs.parse_deadline(raw)[0], "invalid")


class DeadlineStatus(unittest.TestCase):
    def status(self, raw, now):
        return bs.deadline_status({"responseDeadlineRaw": raw}, at(now))[0]

    def test_exact_deadline_closes_at_the_instant(self):
        raw = "2026-12-18T16:00:00-05:00"  # 21:00 UTC
        self.assertEqual(self.status(raw, "2026-12-18T20:59:59Z"), "open")
        self.assertEqual(self.status(raw, "2026-12-18T21:00:00Z"), "closed")

    def test_exact_deadline_in_other_time_zones(self):
        # Guam (UTC+10) 10:00 on Dec 19 is 00:00 UTC Dec 19.
        self.assertEqual(self.status("2026-12-19T10:00:00+10:00", "2026-12-18T23:59:00Z"), "open")
        self.assertEqual(self.status("2026-12-19T10:00:00+10:00", "2026-12-19T00:00:00Z"), "closed")
        # Hawaii (UTC-10) 16:00 on Dec 18 is 02:00 UTC Dec 19: still open at midnight UTC.
        self.assertEqual(self.status("2026-12-18T16:00:00-10:00", "2026-12-19T00:30:00Z"), "open")

    def test_date_only_deadline_is_not_assumed_to_close_at_midnight(self):
        raw = "2026-12-18"
        # Before the day can have started anywhere (UTC+14): certainly open.
        self.assertEqual(self.status(raw, "2026-12-17T09:59:59Z"), "open")
        # Midnight at either end of the day, in UTC or locally, is not treated as the close.
        for now in ("2026-12-17T10:00:00Z", "2026-12-18T00:00:00Z", "2026-12-18T15:00:00Z",
                    "2026-12-19T00:00:00Z", "2026-12-19T05:00:00Z", "2026-12-19T11:59:59Z"):
            with self.subTest(now=now):
                self.assertEqual(self.status(raw, now), "uncertain")
        # After the day has ended everywhere (UTC-12): certainly closed.
        self.assertEqual(self.status(raw, "2026-12-19T12:00:00Z"), "closed")

    def test_time_without_offset_is_uncertain_near_the_deadline(self):
        raw = "2026-12-18T10:00:00"
        self.assertEqual(self.status(raw, "2026-12-17T19:59:59Z"), "open")
        self.assertEqual(self.status(raw, "2026-12-18T10:00:00Z"), "uncertain")
        self.assertEqual(self.status(raw, "2026-12-18T22:00:00Z"), "closed")

    def test_missing_or_unreadable_deadline_is_uncertain(self):
        self.assertEqual(self.status(None, "2026-12-18T15:00:00Z"), "uncertain")
        self.assertEqual(self.status("TBD", "2026-12-18T15:00:00Z"), "uncertain")

    def test_old_records_fall_back_to_date_only_field(self):
        r = {"responseDeadline": "2026-12-18"}  # snapshot written before raw values were kept
        self.assertEqual(bs.deadline_status(r, at("2026-12-18T15:00:00Z"))[0], "uncertain")
        self.assertEqual(bs.deadline_status(r, at("2026-12-19T12:00:00Z"))[0], "closed")

    def test_clock_must_be_timezone_aware(self):
        with self.assertRaises(ValueError):
            bs.classify([rec()], dt.datetime(2026, 12, 18, 15))
        with self.assertRaises(ValueError):
            bs.parse_now("2026-12-18T15:00:00")


class LocationStatus(unittest.TestCase):
    def loc(self, state="", country=""):
        return bs.location_status({"state": state, "countryCode": country})[0]

    def test_us_places_of_performance(self):
        self.assertEqual(self.loc("VA", "USA"), "us")
        self.assertEqual(self.loc("DC"), "us")
        self.assertEqual(self.loc("PR", "USA"), "us")
        self.assertEqual(self.loc("GU"), "us")
        self.assertEqual(self.loc("", "USA"), "us")  # U.S. confirmed, state unknown

    def test_overseas_places_of_performance(self):
        self.assertEqual(self.loc("ES-MD", "ESP"), "overseas")
        self.assertEqual(self.loc("", "DEU"), "overseas")
        # Subdivision prefixes that collide with U.S. state codes are still foreign.
        for code in ("PA-8", "CO-BOL", "DE-BY", "IN-DL", "GR-I"):
            with self.subTest(code=code):
                self.assertEqual(self.loc(code), "overseas")

    def test_missing_or_conflicting_location_is_uncertain(self):
        self.assertEqual(self.loc(""), "uncertain")
        self.assertEqual(self.loc("ZZ"), "uncertain")
        self.assertEqual(self.loc("ES-MD", "USA"), "uncertain")
        self.assertEqual(self.loc("TX", "MEX"), "uncertain")

    def test_city_and_office_address_are_not_used(self):
        r = {"state": "", "city": "Fayetteville", "countryCode": "",
             "officeAddress": {"state": "NC", "countryCode": "USA"}, "agency": "VETERANS AFFAIRS"}
        self.assertEqual(bs.location_status(r)[0], "uncertain")


class Classification(unittest.TestCase):
    NOW = "2026-12-18T15:00:00Z"

    def buckets(self, records):
        return {c["record"]["noticeId"]: c["bucket"] for c in bs.classify(records, at(self.NOW))}

    def test_buckets(self):
        records = [
            rec(noticeId="active"),
            rec(noticeId="expired", responseDeadlineRaw="2026-12-17T16:00:00-05:00"),
            rec(noticeId="overseas", state="ES-MD", countryCode="ESP"),
            rec(noticeId="expired-overseas", state="ES-MD", countryCode="ESP",
                responseDeadlineRaw="2026-12-01T12:00:00+01:00"),
            rec(noticeId="today", responseDeadlineRaw="2026-12-18"),
            rec(noticeId="no-location", state="", countryCode=""),
            rec(noticeId="inactive", samActive="No"),
        ]
        self.assertEqual(self.buckets(records), {
            "active": "active", "expired": "expired", "overseas": "overseas",
            "expired-overseas": "expired", "today": "needs_review",
            "no-location": "needs_review", "inactive": "sam_inactive",
        })
        self.assertEqual([r["noticeId"] for r in bs.active_us(records, at(self.NOW))], ["active"])

    def test_uncertain_records_are_neither_active_nor_closed(self):
        c = bs.classify([rec(responseDeadlineRaw="2026-12-18", state="", countryCode="")], at(self.NOW))[0]
        self.assertEqual(c["bucket"], "needs_review")
        self.assertEqual(len(c["reasons"]), 2)

    def test_shared_solicitation_number_never_replaces_an_open_solicitation(self):
        # GSA's API returns only the latest version of each notice, so a newer
        # record with the same solicitation number is a separate notice and is
        # classified on its own fields; the open solicitation stays active.
        open_sol = rec(noticeId="open", solicitationNumber="W912-27-Q-1", postedDate="2026-12-01")
        later = {
            "award": rec(noticeType="Award Notice", responseDeadlineRaw=""),
            "cancel": rec(noticeType="Solicitation", archiveType="cancelled"),
            "special": rec(noticeType="Special Notice"),
            "sources": rec(noticeType="Sources Sought"),
            "expired-sol": rec(responseDeadlineRaw="2026-12-17T16:00:00-05:00"),
            "unrelated": rec(title="Different project", state="TX"),
        }
        expected = {"award": "not_a_bid", "cancel": "not_a_bid", "special": "not_a_bid",
                    "sources": "not_a_bid", "expired-sol": "expired", "unrelated": "active"}
        for name, other in later.items():
            with self.subTest(name=name):
                other.update(noticeId=name, solicitationNumber="w912-27-q-1", postedDate="2026-12-15")
                self.assertEqual(self.buckets([open_sol, other]), {"open": "active", name: expected[name]})

    def test_current_type_decides_bid_status(self):
        cases = {
            "Solicitation": "active",
            "Combined Synopsis/Solicitation": "active",
            "Presolicitation": "presolicitation",
            "Award Notice": "not_a_bid",
            "Justification": "not_a_bid",
            "Intent to Bundle Requirements (DoD-Funded)": "not_a_bid",
            "": "needs_review",
            "Totally New Type": "needs_review",
        }
        for notice_type, bucket in cases.items():
            with self.subTest(type=notice_type):
                self.assertEqual(self.buckets([rec(noticeType=notice_type)]), {"n1": bucket})

    def test_solicitation_later_converted_to_award_is_not_a_bid(self):
        # GSA example: type "Award Notice", baseType "Combined Synopsis/Solicitation", active "Yes".
        r = rec(noticeType="Award Notice", baseType="Combined Synopsis/Solicitation", samActive="Yes")
        self.assertEqual(self.buckets([r]), {"n1": "not_a_bid"})

    def test_presolicitations_stay_separate_even_when_open_and_in_the_us(self):
        r = rec(noticeType="Presolicitation")
        c = bs.classify([r], at(self.NOW))[0]
        self.assertEqual((c["bucket"], c["deadline"], c["location"]), ("presolicitation", "open", "us"))
        self.assertEqual(bs.active_us([r], at(self.NOW)), [])

    def test_territory_alpha3_country_codes_are_us(self):
        self.assertEqual(self.buckets([rec(state="PR", countryCode="PRI")]), {"n1": "active"})
        self.assertEqual(self.buckets([rec(state="GU", countryCode="GUM")]), {"n1": "active"})

    def test_flagged_duplicate_notice_needs_review(self):
        self.assertEqual(self.buckets([rec(versionConflict=True)]), {"n1": "needs_review"})


class SiteSections(unittest.TestCase):
    NOW = "2026-12-18T15:00:00Z"

    def sections(self, records):
        o, u, c = bs.site_sections(bs.classify(records, at(self.NOW)))
        return ([r["noticeId"] for r in o], [r["noticeId"] for r in u], [r["noticeId"] for r in c])

    def test_upcoming_takes_only_confirmed_us_presolicitations_not_known_closed(self):
        pre = dict(noticeType="Presolicitation")
        records = [
            rec(noticeId="up-open", **pre),
            rec(noticeId="up-no-deadline", responseDeadlineRaw="", responseDeadline="", **pre),
            rec(noticeId="up-date-only-today", responseDeadlineRaw="2026-12-18", **pre),
            rec(noticeId="x-expired", responseDeadlineRaw="2026-12-17T16:00:00-05:00", **pre),
            rec(noticeId="x-archived", samActive="No", **pre),
            rec(noticeId="x-cancelled", archiveType="cancelled", **pre),
            rec(noticeId="x-overseas", state="ES-MD", countryCode="ESP", **pre),
            rec(noticeId="x-no-location", state="", countryCode="", **pre),
            rec(noticeId="x-conflict", versionConflict=True, **pre),
        ]
        self.assertEqual(self.sections(records), ([], ["up-open", "up-no-deadline", "up-date-only-today"], []))

    def test_check_deadline_takes_only_us_solicitations_with_a_date_but_no_closing_time(self):
        records = [
            rec(noticeId="chk-date-only", responseDeadlineRaw="2026-12-18"),
            rec(noticeId="chk-tomorrow", responseDeadlineRaw="2026-12-19", noticeType="Combined Synopsis/Solicitation"),
            rec(noticeId="chk-local-time", responseDeadlineRaw="2026-12-18T14:00:00"),
            rec(noticeId="x-missing", responseDeadlineRaw="", responseDeadline=""),
            rec(noticeId="x-unreadable", responseDeadlineRaw="TBD"),
            rec(noticeId="x-passed", responseDeadlineRaw="2026-12-17"),
            rec(noticeId="x-no-location", responseDeadlineRaw="2026-12-18", state="", countryCode=""),
            rec(noticeId="x-overseas", responseDeadlineRaw="2026-12-18", state="IT-PN", countryCode="ITA"),
            rec(noticeId="x-archived", responseDeadlineRaw="2026-12-18", samActive="No"),
            rec(noticeId="x-conflict", responseDeadlineRaw="2026-12-18", versionConflict=True),
            rec(noticeId="x-presol", responseDeadlineRaw="2026-12-18", noticeType="Presolicitation", state="", countryCode=""),
            rec(noticeId="x-award", responseDeadlineRaw="2026-12-18", noticeType="Award Notice"),
            rec(noticeId="x-unknown-type", responseDeadlineRaw="2026-12-18", noticeType=""),
            rec(noticeId="open-exact"),
        ]
        self.assertEqual(self.sections(records),
                         (["open-exact"], [], ["chk-date-only", "chk-tomorrow", "chk-local-time"]))

    def test_sections_never_overlap(self):
        records = [rec(noticeId=f"n{i}", responseDeadlineRaw=d, noticeType=t, state=st)
                   for i, (d, t, st) in enumerate(
                       (d, t, st) for d in ("2027-01-15T14:00:00-05:00", "2026-12-18", "2026-12-17", "")
                       for t in ("Solicitation", "Presolicitation", "Award Notice")
                       for st in ("VA", "", "ES-MD"))]
        o, u, c = self.sections(records)
        self.assertEqual(len(o + u + c), len(set(o + u + c)))
        self.assertTrue(o and u and c)


if __name__ == "__main__":
    unittest.main()
