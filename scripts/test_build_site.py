import datetime as dt
import json
import tempfile
import unittest
import xml.dom.minidom
from pathlib import Path

import build_site as b

TODAY = dt.date(2026, 6, 10)

RES = dict(affiliate_query="", reader_code="", groups=[dict(heading="Daily", books=[
    dict(title="A Book", author="An Author", note="Good.", url="https://shop.test/a")])])


def raw(date, **kw):
    d = dict(date=date, title=f"Title {date}", scriptureRef="John 3:16", scriptureText="VERSETEXT",
             reflection="First paragraph.\r\n\r\nSecond *one*.", prayerPrompt="Amen.",
             readyToPublish=True, author="", audio={"status": "completed", "url": "https://x.test/a.mp3"})
    d.update(kw)
    return d


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "devotion").mkdir()
        (self.root / "devotion/index.html").write_text("KEEP")
        (self.root / "index.html").write_text(
            "<!-- build:latest --><!-- /build:latest --><!-- build:samples --><!-- /build:samples -->")

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, raws, samples=()):
        return b.build(raws, TODAY, self.root, samples, RES)

    def test_writers_names_never_published(self):
        self.build([raw("2026-06-01", author="Some Writer"), raw("2026-06-09", author="Some Writer")],
                   [dict(date="2026-06-01", theme="Prayer", home=True, start="First", end="paragraph.")])
        text = "".join(p.read_text() for p in self.root.rglob("*") if p.is_file())
        self.assertIn("First paragraph.", text)
        self.assertNotIn("Some Writer", text)

    def test_visible_wording_avoids_reformed(self):
        self.build([raw("2026-06-09")])
        for f in list(self.root.rglob("*.html")) + [self.root / "feed.xml"]:
            self.assertNotIn("reformed", f.read_text().lower(), f)

    def test_affiliate_links_are_always_disclosed(self):
        plain = b.resources_page(RES)
        self.assertNotIn("commission", plain)
        paid = b.resources_page(dict(RES, affiliate_query="ref=ha"))
        self.assertIn('href="https://shop.test/a?ref=ha" rel="sponsored noopener"', paid)
        self.assertIn("may earn a commission", paid)

    def test_giving_line_only_on_full_devotionals(self):
        self.build([raw("2026-05-01"), raw("2026-06-09")])
        page = lambda day: (self.root / f"devotion/{day}/index.html").read_text()
        self.assertIn("give-line", page("2026-06-09"))
        self.assertNotIn("give-line", page("2026-05-01"))

    def test_free_links_never_carry_the_affiliate_query(self):
        book = dict(title="A", author="B", note="C", url="https://shop.test/a", free=dict(text="Read free", url="https://free.test/a"))
        text = b.resources_page(dict(RES, affiliate_query="ref=ha", groups=[dict(heading="H", books=[book])]))
        self.assertIn('href="https://free.test/a" rel="noopener"', text)

    def test_non_shop_entries_never_carry_the_affiliate_query(self):
        book = dict(title="A", author="B", note="C", url="https://free.test/plans", shop=False)
        text = b.resources_page(dict(RES, affiliate_query="ref=ha", groups=[dict(heading="H", books=[book])]))
        self.assertIn('href="https://free.test/plans" rel="noopener"', text)

    def test_drafts_and_future_never_published(self):
        self.build([raw("2026-06-08"), raw("2026-06-09", readyToPublish=False, title="SECRETDRAFT"),
                    raw("2026-06-11", title="SECRETFUTURE")])
        text = "".join(p.read_text() for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn("SECRET", text)
        self.assertTrue((self.root / "devotion/2026-06-08/index.html").exists())
        self.assertEqual((self.root / "devotion/index.html").read_text(), "KEEP")

    def test_content_is_escaped(self):
        self.build([raw("2026-06-08", title="</script><script>alert(1)</script>",
                        reflection="<img src=x onerror=1>",
                        additionalLinks=[{"title": "bad", "url": "javascript:alert(1)"}])])
        page = (self.root / "devotion/2026-06-08/index.html").read_text()
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("javascript:", page)

    def test_only_last_seven_days_are_full(self):
        long = "Opening words here. " * 10 + "\n\n" + "Middle. " * 100 + "\n\nTHEENDING"
        r = self.build([raw(f"2026-06-{i:02}", reflection=long + str(i)) for i in range(1, 11)])
        self.assertEqual((r["full"], r["previews"]), (7, 3))
        for i in range(1, 11):
            page = (self.root / f"devotion/2026-06-{i:02}/index.html").read_text()
            for private in ("THEENDING", "VERSETEXT", "a.mp3", "Amen."):
                (self.assertIn if i >= 4 else self.assertNotIn)(private, page, i)
            self.assertIn("Opening words", page)

    def test_samples_are_exact_and_skipped_if_changed(self):
        sample = dict(date="2026-06-01", theme="Prayer", home=True, start="Second", end="*.")
        r = self.build([raw("2026-06-01")], [sample, dict(sample, start="No such words")])
        self.assertEqual(r["samples"], 1)
        for f in ("samples/index.html", "index.html"):
            self.assertIn("<p>Second <em>one</em>.</p>", (self.root / f).read_text())

    def test_refuses_mass_deletion(self):
        self.build([raw(f"2026-05-{i:02}") for i in range(1, 21)])
        with self.assertRaises(RuntimeError):
            self.build([raw("2026-05-01")])
        self.assertTrue((self.root / "devotion/2026-05-20/index.html").exists())

    def test_feeds_are_valid_xml(self):
        self.build([raw("2026-06-08", title="Q & A <1689>")])
        for f in ("feed.xml", "sitemap.xml"):
            xml.dom.minidom.parse(str(self.root / f))

    def test_repeat_points_to_latest(self):
        self.build([raw("2026-06-01", reflection="Same"), raw("2026-06-08", reflection="Same")])
        self.assertIn('rel="canonical" href="https://heartafla.me/devotion/2026-06-08/"',
                      (self.root / "devotion/2026-06-01/index.html").read_text())
        self.assertNotIn("2026-06-01", (self.root / "sitemap.xml").read_text())


class HelperTest(unittest.TestCase):
    def test_refs(self):
        self.assertEqual(b.clean_ref("\u202d\u202dPsalm\u202c \u202d8\u202c:\u202d1\u202c, \u202d9\u202c"), "Psalm 8:1, 9")
        self.assertEqual(b.clean_ref("John 8:12 ESV"), "John 8:12")
        self.assertEqual(b.clean_ref("Joshua 6: 15-17; 20"), "Joshua 6:15-17; 20")

    def test_inline(self):
        self.assertEqual(b.inline("the *good stuff*."), "the <em>good stuff</em>.")
        self.assertEqual(b.inline("2 * 3 * 4"), "2 * 3 * 4")

    def test_opening_ends_on_a_sentence(self):
        self.assertEqual(b.opening("One two three. Four five six seven.", 5), "One two three.")
        self.assertEqual(b.opening("one two three four five six", 3), "one two three…")

    def test_samples_config(self):
        s = json.loads((Path(__file__).parent / "samples.json").read_text())
        self.assertEqual(len({x["date"] for x in s}), len(s))


if __name__ == "__main__":
    unittest.main()
