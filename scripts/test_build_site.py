import datetime as dt
import json
import tempfile
import unittest
import xml.dom.minidom
from html.parser import HTMLParser
from pathlib import Path

import build_site as b

TODAY = dt.date(2026, 6, 10)

RES = dict(affiliate_query="", reader_code="", groups=[dict(heading="Daily", books=[
    dict(title="A Book", author="An Author", note="Good.", url="https://shop.test/a")])])


PLANS = json.loads((Path(__file__).parent / "reading-plans.json").read_text())


class PlanParser(HTMLParser):
    """Collects what a plan page shows: its weeks, days, print boxes and reading links."""

    def __init__(self):
        super().__init__()
        self.weeks, self.links, self.ids = [], [], set()
        self.boxes = self.inputs = 0
        self.in_readings = False
        self.link = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if a.get("class") == "plan-week":
            self.weeks.append([])
        elif a.get("class") == "box":
            self.boxes += 1
        elif tag == "input":
            self.inputs += 1
        elif a.get("class") == "readings":
            self.in_readings = True
            self.weeks[-1].append([])
        elif tag == "a" and self.in_readings:
            self.link = dict(label="", url=a["href"])
            self.links.append(a)

    def handle_endtag(self, tag):
        if tag == "span" and self.in_readings and self.link is None:
            self.in_readings = False
        elif tag == "a" and self.link:
            self.weeks[-1][-1].append(self.link)
            self.link = None

    def handle_data(self, data):
        if self.link:
            self.link["label"] += data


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

    def build(self, raws, samples=(), plans=PLANS):
        return b.build(raws, TODAY, self.root, samples, RES, plans)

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

    def plan_page(self, key):
        parsed = PlanParser()
        parsed.feed((self.root / f"bible-reading/{key}/index.html").read_text())
        return parsed

    def test_every_reading_once_in_order_with_its_link(self):
        self.build([raw("2026-06-09")])
        for key, plan in PLANS.items():
            page = self.plan_page(key)
            # Same weeks, days, order, labels and urls as the data, and nothing extra.
            self.assertEqual(page.weeks, plan["weeks"], key)
            readings = [r for week in plan["weeks"] for day in week for r in day]
            self.assertEqual(len(page.links), len(readings), key)
            html = (self.root / f"bible-reading/{key}/index.html").read_text()
            self.assertEqual(html.count('href="https://www.esv.org/'), len(readings), key)
            for link in page.links:
                self.assertEqual((link["target"], link["rel"]), ("_blank", "noopener"))

    def test_checkboxes_are_for_paper_only(self):
        self.build([raw("2026-06-09")])
        for key, plan in PLANS.items():
            page = self.plan_page(key)
            self.assertEqual(page.boxes, sum(len(week) for week in plan["weeks"]), key)
            self.assertEqual(page.inputs, 0, key)
            for week in range(1, 53):
                self.assertIn(f"week-{week}", page.ids)
        root = Path(__file__).parent.parent
        screen, paper = (root / "bible-reading.css").read_text().split("@media print")
        self.assertIn(".box { display: none; }", screen)
        self.assertIn(".box { display: block;", paper)
        self.assertNotIn("Storage", (root / "bible-reading.js").read_text())

    def test_every_reading_has_its_date(self):
        self.build([raw("2026-06-09")])
        for key, plan in PLANS.items():
            page = (self.root / f"bible-reading/{key}/index.html").read_text()
            size = len(plan["weeks"][0])
            for n in range(-3, 52 * 7):
                day = dt.date(2027, 1, 4) + dt.timedelta(n)
                shown = int(n < 361 if size == 7 else n >= 0 and day.weekday() < 5)
                spoken = f'<span class="vh">{day:%A}, {day:%B} {day.day}:</span>'
                self.assertEqual(page.count(f'<li id="{day}">'), shown, (key, day))
                self.assertEqual(page.count(spoken), shown, (key, day))
            self.assertIn("January 4 to December 31, 2027" if size == 5 else "January 1 to December 30, 2027", page)
            columns = "Fri Sat Sun Mon Tue Wed Thu" if size == 7 else "Mon Tue Wed Thu Fri"
            self.assertIn("<span>Week</span>" + "".join(f"<span>{d}</span>" for d in columns.split()), page)
            self.assertIn("data-today hidden", page)  # needs the script
        index = (self.root / "bible-reading/index.html").read_text()
        self.assertIn("Every day plans start Friday, January 1, 2027.", index)
        self.assertIn("Monday to Friday plans start Monday, January 4, 2027.", index)

    def test_seven_day_plans_print_landscape(self):
        self.build([raw("2026-06-09")])
        for key, plan in PLANS.items():
            html = (self.root / f"bible-reading/{key}/index.html").read_text()
            self.assertEqual("letter landscape" in html, len(plan["weeks"][0]) == 7, key)

    def test_nothing_visitors_see_names_the_tradition(self):
        self.build([raw("2026-06-09")])
        for page in (self.root / "bible-reading").rglob("index.html"):
            text = page.read_text().lower()
            for word in ("reformed", "confession", "westminster"):
                self.assertNotIn(word, text, page)

    def test_plan_pages_work_without_javascript(self):
        self.build([raw("2026-06-09")])
        for key in PLANS:
            html = (self.root / f"bible-reading/{key}/index.html").read_text()
            self.assertIn('<details class="week-jump" id="weeks">', html)
            self.assertIn('<a href="#week-52"', html)
            self.assertIn("use your browser's Print command", html)
            # The print button needs the script, so it is hidden until the script shows it.
            self.assertIn("data-print hidden", html)

    def test_bible_reading_index(self):
        self.build([raw("2026-06-09")])
        html = (self.root / "bible-reading/index.html").read_text()
        for key in PLANS:
            self.assertEqual(html.count(f'href="/bible-reading/{key}/"'), 1, key)
        self.assertEqual(html.count("Start here"), 1)
        self.assertLess(html.index('href="/bible-reading/nt-weekdays/"'), html.index("Start here"))
        self.assertLess(html.index("Start here"), html.index('href="/bible-reading/ot-weekdays/"'))
        self.assertIn('href="/resources/"', html)
        self.assertIn("not the only way", html)
        self.assertNotIn("coming soon", html.lower())

    def test_a_plan_added_to_the_data_appears_everywhere(self):
        week = [[dict(label=f"Test {n}", url=f"https://www.esv.org/Test+{n}/")] for n in range(1, 8)]
        without = {k: v for k, v in PLANS.items() if k != "nt-daily"}
        added = dict(title="New Testament", pace="Every day", weeks=[week] * 52)
        self.build([raw("2026-06-09")], plans=without)
        self.assertNotIn("nt-daily", (self.root / "bible-reading/index.html").read_text())
        self.build([raw("2026-06-09")], plans={**without, "nt-daily": added})  # added last
        html = (self.root / "bible-reading/index.html").read_text()
        self.assertEqual(html.count("<h2>New Testament</h2>"), 1)
        self.assertLess(html.index('href="/bible-reading/nt-daily/"'), html.index("<h2>Old Testament</h2>"))
        self.assertEqual(self.plan_page("nt-daily").weeks, added["weeks"])
        for f in ("sitemap.xml", "llms.txt"):
            self.assertIn("/bible-reading/nt-daily/", (self.root / f).read_text())

    def test_bible_reading_is_listed_and_linked(self):
        self.build([raw("2026-06-09")])
        sitemap, llms = ((self.root / f).read_text() for f in ("sitemap.xml", "llms.txt"))
        for path in ["/bible-reading/"] + [f"/bible-reading/{key}/" for key in PLANS]:
            self.assertIn(f"<loc>https://heartafla.me{path}</loc>", sitemap)
            self.assertIn(f"(https://heartafla.me{path})", llms)
        for f in ("devotion/2026-06-09/index.html", "samples/index.html", "resources/index.html"):
            self.assertIn('<li><a href="/bible-reading/">Bible Reading</a></li>', (self.root / f).read_text(), f)


class HelperTest(unittest.TestCase):
    def test_plans_move_to_the_next_year_when_they_end(self):
        for today, start in [((2026, 12, 26), (2027, 1, 4)), ((2027, 7, 1), (2027, 1, 4)), ((2028, 1, 2), (2027, 1, 4)),
                             ((2028, 1, 3), (2028, 1, 3)), ((2028, 12, 31), (2028, 1, 3)), ((2029, 1, 1), (2029, 1, 1)),
                             ((2029, 12, 31), (2030, 1, 7))]:
            self.assertEqual(b.plan_start(dt.date(*today)), dt.date(*start), today)
        for today, year in [((2026, 12, 26), 2027), ((2027, 12, 30), 2027), ((2027, 12, 31), 2028),
                            ((2028, 12, 29), 2028), ((2028, 12, 30), 2029)]:
            self.assertEqual(b.plan_start(dt.date(*today), every_day=True), dt.date(year, 1, 1), today)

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

    def test_hand_edited_pages_link_to_bible_reading(self):
        root = Path(__file__).parent.parent
        for name in ("index.html", "today.html", "app/index.html", "404.html", "support.html"):
            self.assertIn('<li><a href="/bible-reading/">Bible Reading</a></li>', (root / name).read_text(), name)

    def test_reading_plans_shape(self):
        self.assertLessEqual(set(PLANS), set(b.PLAN_NOTES))
        self.assertIn(b.START_HERE, PLANS)
        for key, plan in PLANS.items():
            days = 5 if key.endswith("weekdays") else 7
            self.assertEqual([len(w) for w in plan["weeks"]], [days] * 52, key)
            for reading in (r for week in plan["weeks"] for day in week for r in day):
                self.assertTrue(reading["url"].startswith("https://www.esv.org/"), reading)
                if key.startswith("nt-"):
                    self.assertNotIn("Psalm", reading["label"], key)

    def test_samples_config(self):
        s = json.loads((Path(__file__).parent / "samples.json").read_text())
        self.assertEqual(len({x["date"] for x in s}), len(s))


if __name__ == "__main__":
    unittest.main()
