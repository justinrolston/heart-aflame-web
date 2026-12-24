#!/usr/bin/env python3
"""Build the static, searchable parts of heartafla.me. Standard library only.

    python3 scripts/build_site.py                    fetch everything and build
    python3 scripts/build_site.py --data devos.json  build from a saved JSON list

Only devotionals marked ready AND dated today or earlier (US Eastern) are built.
"""
import argparse
import datetime as dt
import html
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://heartafla.me"
API = "https://admin.heartafla.me/api/v1/devo/"
FIRST_DAY = dt.date(2025, 12, 31)
IOS = "https://apps.apple.com/us/app/heart-aflame/id6749877716"
ANDROID = ("https://play.google.com/store/apps/details?id=com.heartaflame"
           "&referrer=utm_source%3Dheartafla.me%26utm_medium%3Dwebsite")

# The newest devotionals are free to read and hear in full. Older pages keep only
# their opening, so shared links still work and the app holds the full collection.
FULL_DAYS = 7
PREVIEW_WORDS = 90
esc = lambda s: html.escape(s or "", quote=True)


# ---------- data ----------

def fetch_one(day):
    error = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{API}{day}", timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            error = e
        except (OSError, ValueError) as e:
            error = e
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"could not fetch {day}: {error}")


def fetch_all(today):
    days = [FIRST_DAY + dt.timedelta(i) for i in range((today - FIRST_DAY).days + 1)]
    with ThreadPoolExecutor(6) as pool:
        return [d for d in pool.map(fetch_one, days) if d]


def clean(text):
    """Strip invisible direction marks that come along when pasting from Bible apps."""
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", text or "")
    return text.replace("\u2028", "\n").replace("\u2029", "\n\n").replace("\r\n", "\n").strip()


def clean_ref(ref):
    ref = re.sub(r"\s+", " ", clean(ref))
    ref = re.sub(r"\s*\(?ESV\)?$", "", ref)
    ref = re.sub(r"^Psalms\b", "Psalm", ref)
    return re.sub(r":\s+", ":", ref)


def normalize(raw):
    d = {k: clean(raw.get(k)) for k in
         ("title", "scriptureText", "reflection", "quotationText",
          "quotationRef", "prayerPrompt", "goDeeper")}
    d["title"] = re.sub(r"\s+", " ", d["title"])
    d["ref"] = clean_ref(raw.get("scriptureRef"))
    d["date"] = raw["date"]
    d["day"] = dt.date.fromisoformat(raw["date"])
    d["path"] = f"/devotion/{raw['date']}/"
    d["links"] = [l for l in raw.get("additionalLinks") or []
                  if re.match(r"https?://", l.get("url") or "") and l.get("title")]
    audio = raw.get("audio") or {}
    url = audio.get("url") or ""
    d["audio"] = url if audio.get("status") == "completed" and url.startswith("https://") else None
    d["modified"] = max(d["date"], (raw.get("updatedAt") or "")[:10])
    return d


def select(raws, today):
    """Never let an unfinished or future devotional onto the public site."""
    out = [normalize(r) for r in raws
           if r.get("readyToPublish") is True and r["date"] <= today.isoformat()
           and r.get("title") and r.get("reflection")]
    seen = Counter((d["title"].lower(), d["ref"]) for d in out)
    for d in out:
        d["repeat_title"] = seen[(d["title"].lower(), d["ref"])] > 1
    # When a devotional is run again, search engines are pointed at the latest copy.
    latest = {d["reflection"]: d["path"] for d in out}
    for d in out:
        d["canonical"] = latest[d["reflection"]]
    return sorted(out, key=lambda d: d["date"])


def mark_full(devos, today):
    cutoff = today - dt.timedelta(FULL_DAYS - 1)
    for d in devos:
        d["full"] = d["day"] >= cutoff
        if not d["full"]:  # the page last changed when it became a preview
            d["modified"] = max(d["modified"], (d["day"] + dt.timedelta(FULL_DAYS)).isoformat())


def pick_samples(devos, curated):
    """Cut each excerpt straight from the devotional, so later corrections carry over."""
    by_date, out = {d["date"]: d for d in devos}, []
    for c in curated:
        d = by_date.get(c["date"])
        start = d["reflection"].find(c["start"]) if d else -1
        end = d["reflection"].find(c["end"], start) if start >= 0 else -1
        if end < 0:
            print(f'warning: sample {c["date"]} no longer matches its devotional; left out', file=sys.stderr)
            continue
        text = re.sub(r"(?<!\n)\n(?!\n)", " ", d["reflection"][start:end + len(c["end"])])
        out.append(dict(devo=d, theme=c["theme"], home=c.get("home", False), text=text))
    return out


# ---------- html ----------

def long_date(day):
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


def short_date(day):
    return f"{day:%b} {day.day}, {day.year}"


def inline(text):
    """Escape, then allow the one bit of markup writers use: *italic* and **bold**."""
    text = esc(text)
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", text)


def paragraphs(text):
    return "\n".join("<p>" + inline(p.strip()).replace("\n", "<br>") + "</p>"
                     for p in re.split(r"\n\s*\n", text) if p.strip())


def opening(text, limit=PREVIEW_WORDS):
    """The first paragraphs of a devotional, cut at a sentence end where possible."""
    words, out = 0, []
    for p in (p.strip() for p in re.split(r"\n\s*\n", text)):
        n = len(p.split())
        if words + n > limit:
            room = " ".join(p.split()[:limit - words])
            m = re.match(r"(.*[.!?][”\"’')]*)(?:\s|$)", room, re.S)
            if m:
                out.append(m[1])
            elif not out:
                out.append(room.rstrip(",;:–—- ") + "…")
            break
        out.append(p)
        words += n
    return "\n\n".join(out)


def summary(text, limit=155):
    text = re.sub(r"\s+", " ", re.sub(r"\*+", "", text)).strip()
    if len(text) <= limit:
        return text
    return text[:limit - 1].rsplit(" ", 1)[0].rstrip(",.;:–—- ") + "…"


def ld(obj):
    return ('<script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c") + "</script>")


def breadcrumbs(items):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": SITE + p}
        for i, (n, p) in enumerate(items, 1)]}


HEADER = """<a class="skip-link" href="#main">Skip to content</a>
<header class="header"><div class="container"><nav class="nav" aria-label="Main">
<a href="/" class="logo"><span class="logo-icon"><img src="/icon-192.png" alt="" width="40" height="40"></span><span class="logo-text">Heart Aflame</span></a>
<ul class="nav-links">
<li><a href="/today">Today</a></li>
<li><a href="/samples/">Samples</a></li>
<li><a href="/resources/">Resources</a></li>
<li class="nav-give-item"><a href="https://ko-fi.com/heartaflame" rel="noopener" class="nav-give">Support us</a></li>
<li class="nav-cta-item"><a href="/app/" class="nav-cta">Get the app</a></li>
</ul></nav></div></header>"""

BADGES = f"""<div class="store-buttons">
<a href="{IOS}" class="store-badge"><img src="/app-store-badge.svg" alt="Download on the App Store" height="50" loading="lazy"></a>
<a href="{esc(ANDROID)}" class="store-badge"><img src="/google-play-badge.svg" alt="Get it on Google Play" height="50" loading="lazy"></a>
</div>"""

APP_CTA = f"""<aside class="app-cta">
<h2>Get a new devotional every day</h2>
<p>Heart Aflame is a free app with a three-minute devotional each day, in text and audio, and a reminder at the time you choose.</p>
{BADGES}
</aside>"""


def footer():
    return f"""<footer class="footer"><div class="container">
<p class="footer-links"><a href="/today">Today</a> <a href="/samples/">Samples</a> <a href="/resources/">Resources</a> <a href="/app/">Get the app</a></p>
<p class="footer-links"><a href="https://ko-fi.com/heartaflame" rel="noopener">Support us on Ko-fi</a> <a href="/support.html">Help</a> <a href="/privacy/">Privacy</a> <a href="/feed.xml">RSS</a></p>
<p>&copy; {dt.date.today().year} Heart Aflame</p>
</div></footer>"""


def page(path, title, desc, body, graph=(), og_type="website", extra_head="", canonical=None):
    url = SITE + (canonical or path)
    data = ld({"@context": "https://schema.org", "@graph": list(graph)}) if graph else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="Heart Aflame">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Heart Aflame: a free three-minute devotional every day">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#F8F6F3">
<meta name="apple-itunes-app" content="app-id=6749877716">
<link rel="icon" type="image/png" href="/icon-192.png">
<link rel="apple-touch-icon" href="/icon-192.png">
<link rel="alternate" type="application/rss+xml" title="Heart Aflame devotionals" href="/feed.xml">
<link rel="stylesheet" href="/devotional-shared.css">
{extra_head}{data}
</head>
<body>
{HEADER}
<main id="main" class="main-content"><div class="container">
{body}
</div></main>
{footer()}
<script src="/devotional-shared.js" defer></script>
</body>
</html>
"""


def item_list(items):
    rows = "".join(
        f'<li><a href="{d["path"]}"><span class="item-title">{esc(d["title"])}</span>'
        f'<span class="item-meta">{esc(d["ref"])} · <time datetime="{d["date"]}">{short_date(d["day"])}</time></span></a></li>\n'
        for d in items)
    return f'<ul class="devo-list">\n{rows}</ul>'


def sample_cards(samples):
    cards = []
    for x in samples:
        d = x["devo"]
        cards.append(f"""<figure class="sample-card"><p class="sample-theme">{esc(x["theme"])}</p>
<blockquote>{paragraphs(x["text"])}</blockquote>
<figcaption><strong>{esc(d["title"])}</strong><span>{esc(d["ref"])}</span></figcaption></figure>""")
    return '<div class="sample-grid">\n' + "\n".join(cards) + "\n</div>"


def full_body(d):
    parts = []
    if d["audio"]:
        parts.append(f"""<div class="audio-section"><span class="audio-label">Listen to this devotional</span>
<audio class="audio-player" controls preload="none" src="{esc(d["audio"])}"></audio></div>""")
    if d["ref"]:
        verse = f'<blockquote class="scripture-text">{inline(d["scriptureText"]).replace(chr(10), "<br>")}</blockquote>' if d["scriptureText"] else ""
        parts.append(f"""<section class="section scripture-box"><h2 class="scripture-ref">{esc(d["ref"])}</h2>{verse}</section>""")
    parts.append(f"""<section class="section"><h2 class="section-title">Reflection</h2>
<div class="reflection-text">{paragraphs(d["reflection"])}</div></section>""")
    if d["quotationText"]:
        cite = f'<p class="quotation-ref">{esc(d["quotationRef"])}</p>' if d["quotationRef"] else ""
        parts.append(f"""<section class="section quotation-box"><blockquote class="quotation-text">{paragraphs(d["quotationText"])}</blockquote>{cite}</section>""")
    if d["prayerPrompt"]:
        parts.append(f"""<section class="section"><h2 class="section-title">Prayer</h2>
<div class="prayer-box prayer-text">{paragraphs(d["prayerPrompt"])}</div></section>""")
    if d["goDeeper"] or d["links"]:
        links = "".join(f'<li><a href="{esc(l["url"])}" rel="noopener">{esc(clean(l["title"]))}</a></li>' for l in d["links"])
        parts.append(f"""<section class="section"><h2 class="section-title">Go Deeper</h2>
<div class="go-deeper-text">{paragraphs(d["goDeeper"])}</div>{f'<ul class="additional-links">{links}</ul>' if links else ""}</section>""")
    return parts


def preview_body(d):
    ref = f'<h2 class="scripture-ref">{esc(d["ref"])}</h2>' if d["ref"] else ""
    return [f"""<section class="section">{ref}
<div class="reflection-text">{paragraphs(opening(d["reflection"]))}</div></section>
<p class="preview-note">This is the opening of a past devotional. <a href="/today">Read today's in full</a>, or get a new one every day in the free app.</p>"""]


GIVE = '''<p class="give-line">Heart Aflame is free. If it's helped you, <a href="https://ko-fi.com/heartaflame" rel="noopener">you can help keep it going</a>.</p>'''


def devotional_page(d, prev, nxt):
    title = f'{d["title"]} | {d["ref"]} Devotional' if d["ref"] else d["title"]
    if d["repeat_title"]:
        title += f' ({short_date(d["day"])})'
    desc = summary(d["reflection"])
    nav = ""
    if d["full"]:
        links = (f'<a class="nav-button" rel="prev" href="{prev["path"]}">← Previous day</a>' if prev and prev["full"] else "") \
            + (f'<a class="nav-button" rel="next" href="{nxt["path"]}">Next day →</a>' if nxt else "")
        nav = ('<p class="share-row"><button type="button" class="nav-button" data-share>Share this devotional</button></p>\n'
               + (f'<nav class="devotional-nav" aria-label="More devotionals">{links}</nav>' if links else ""))
    body = "\n".join([f"""<article class="devotional-container">
<header class="devotional-header">
<p class="devotional-date"><time datetime="{d["date"]}">{long_date(d["day"])}</time></p>
<h1 class="devotional-title">{esc(d["title"])}</h1>
</header>
<div class="devotional-card">""", *(full_body(d) if d["full"] else preview_body(d)), "</div>", nav, APP_CTA, *([GIVE] if d["full"] else []),
        '<p class="share-row"><a href="/samples/">See more samples</a></p>', "</article>"])

    org = {"@type": "Organization", "name": "Heart Aflame", "url": SITE + "/",
           "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png"}}
    article = {"@type": "Article", "headline": d["title"], "description": desc,
               "datePublished": d["date"], "dateModified": d["modified"],
               "author": org,
               "publisher": org, "mainEntityOfPage": SITE + d["canonical"],
               "image": SITE + "/og-image.png", "inLanguage": "en"}
    if d["ref"]:
        article["about"] = d["ref"]
    if d["full"] and d["audio"]:
        article["audio"] = {"@type": "AudioObject", "contentUrl": d["audio"],
                            "encodingFormat": "audio/mpeg", "name": d["title"]}
    head = f'<meta property="article:published_time" content="{d["date"]}">\n'
    return page(d["path"], title, desc, body,
                [article, breadcrumbs([("Home", "/"), (d["title"], d["path"])])],
                "article", head, d["canonical"])


def heading(title, intro):
    return f'<div class="page-head"><h1>{esc(title)}</h1><p>{esc(intro)}</p></div>'


def samples_page(samples, week):
    body = "\n".join([
        heading("A taste of Heart Aflame", "Short excerpts from our devotionals: hymns and hard sayings, prophets and prayer, anxiety, grief and doctrine. "
                "Different writers, the same aim of pointing you to Christ in Scripture."),
        sample_cards(samples), APP_CTA,
        f'<section class="week"><h2>Read this week in full</h2>{item_list(week)}</section>'])
    return page("/samples/", "Sample Daily Devotionals | Heart Aflame",
                "Excerpts from Heart Aflame's daily devotionals on hymns, prayer, anxiety, suffering, doctrine and more, plus this week's in full.",
                body, [breadcrumbs([("Home", "/"), ("Samples", "/samples/")])])


def cover(book):
    # alt is empty because the title is right beside it
    return f'<img src="/resources/covers/{book["cover"]}" alt="" width="88" height="132" loading="lazy">' if book.get("cover") else ""


def free(book):
    f = book.get("free")
    return f'<p class="book-free"><a href="{esc(f["url"])}" rel="noopener">{esc(f["text"])}</a></p>' if f else ""


def resources_page(res):
    query = res["affiliate_query"]
    rel = "sponsored noopener" if query else "noopener"

    def title_link(b):  # "shop": false marks an entry that is not on Westminster Bookstore
        paid = query and b.get("shop", True)
        return f'<a href="{esc(b["url"] + ("?" + query if paid else ""))}" rel="{rel if paid else "noopener"}">{esc(b["title"])}</a>'

    groups = "".join(f"""<section class="week"><h2>{esc(g["heading"])}</h2><ul class="book-list">{"".join(
        f'<li>{cover(b)}<div><h3>{title_link(b)}</h3>'
        f'<p class="book-author">{esc(b["author"])}</p><p>{esc(b["note"])}</p>{free(b)}</div></li>' for b in g["books"])}</ul></section>""" for g in res["groups"])
    note = "Many of these have something free to read or hear first, linked under the book. If one helps you, a printed copy is worth keeping beside your Bible. Book titles link to Westminster Bookstore."
    if query:
        note += " Heart Aflame may earn a commission when you buy through those links, at no extra cost to you."
    if res["reader_code"]:
        note += f" Use code {res['reader_code']} at checkout for a discount."
    body = "\n".join([
        heading("Books for your time with God", "Heart Aflame is a three-minute start. When you want to linger, these are longer devotionals we think are worth your time."),
        f'<p class="book-note">{esc(note)}</p>', groups, APP_CTA])
    return page("/resources/", "Recommended Devotional Books | Heart Aflame",
                "Longer daily devotionals worth your time, from Paul David Tripp, Alistair Begg, R. C. Sproul, John Piper, Charles Spurgeon and others.",
                body, [breadcrumbs([("Home", "/"), ("Resources", "/resources/")])])


# ---------- feeds and lists ----------

def rss(devos):
    stamp = lambda d: f"{d:%a, %d %b %Y} 05:00:00 GMT"
    items = "".join(f"""<item><title>{esc(d["title"])}</title><link>{SITE}{d["path"]}</link>
<guid isPermaLink="true">{SITE}{d["path"]}</guid><pubDate>{stamp(d["day"])}</pubDate>
<description>{esc((d["ref"] + ". " if d["ref"] else "") + summary(d["reflection"], 300))}</description></item>
""" for d in reversed(devos) if d["full"])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>
<title>Heart Aflame Daily Devotional</title><link>{SITE}/</link>
<atom:link href="{SITE}/feed.xml" rel="self" type="application/rss+xml"/>
<description>A three-minute devotional every day: Scripture, reflection and prayer.</description>
<language>en-us</language>
{items}</channel></rss>
"""


def sitemap(entries):
    rows = "".join(f"<url><loc>{SITE}{p}</loc>" + (f"<lastmod>{m}</lastmod>" if m else "") + "</url>\n"
                   for p, m in entries)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{rows}</urlset>\n'


def llms(count):
    return f"""# Heart Aflame

> A free daily devotional app for iPhone and Android. Each devotional takes about three minutes and has Scripture (ESV), a reflection and a prayer, in text and audio, written from a Reformed, confessional perspective. The app holds more than {count // 50 * 50} devotionals; the website has the last {FULL_DAYS} days in full, plus excerpts.

- [Get the app]({SITE}/app/)
- [Today's devotional]({SITE}/today)
- [Sample devotionals]({SITE}/samples/)
- [Recommended devotional books]({SITE}/resources/)
- [RSS feed]({SITE}/feed.xml)
"""


def replace_block(text, name, new):
    pattern = re.compile(rf"(<!-- build:{name} -->).*?(<!-- /build:{name} -->)", re.S)
    text, n = pattern.subn(lambda m: f"{m[1]}\n{new}\n{m[2]}", text)
    if n != 1:
        raise RuntimeError(f"expected one build:{name} block, found {n}")
    return text


def latest_card(d):
    more = "Read or listen" if d["audio"] else "Read the devotional"
    return f"""<a class="latest-card" href="{d["path"]}">
<span class="devotional-date"><time datetime="{d["date"]}">{long_date(d["day"])}</time></span>
<span class="latest-title">{esc(d["title"])}</span>
<span class="latest-ref">{esc(d["ref"])}</span>
<span class="latest-text">{esc(summary(d["reflection"], 260))}</span>
<span class="latest-more">{more}</span></a>"""


# ---------- build ----------

def build(raws, today, root, curated, resources):
    devos = select(raws, today)
    if not devos:
        raise RuntimeError("no published devotionals; refusing to build")
    existing = [p for p in (root / "devotion").glob("20*") if p.is_dir()]
    if len(devos) < len(existing) * 0.95:
        raise RuntimeError(f"only {len(devos)} devotionals but {len(existing)} pages exist; refusing to remove that many")
    mark_full(devos, today)
    week = [d for d in reversed(devos) if d["full"]]
    samples = pick_samples(devos, curated)

    files = {f'{d["path"].strip("/")}/index.html':
             devotional_page(d, devos[i - 1] if i else None, devos[i + 1] if i + 1 < len(devos) else None)
             for i, d in enumerate(devos)}
    files["samples/index.html"] = samples_page(samples, week)
    files["resources/index.html"] = resources_page(resources)
    files["feed.xml"] = rss(devos)
    files["llms.txt"] = llms(len(devos))
    files["sitemap.xml"] = sitemap(
        [("/", devos[-1]["date"]), ("/today", devos[-1]["date"]), ("/samples/", devos[-1]["date"]), ("/app/", None)]
        + [(d["path"], d["modified"]) for d in reversed(devos) if d["canonical"] == d["path"]]
        + [("/resources/", None), ("/support.html", None), ("/privacy/", None)])
    home = replace_block((root / "index.html").read_text(), "latest", latest_card(devos[-1]))
    files["index.html"] = replace_block(home, "samples", sample_cards([x for x in samples if x["home"]]))

    # Everything rendered without error, so it is now safe to touch the disk.
    for p in existing:
        shutil.rmtree(p)
    for name, content in files.items():
        out = root / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content)
    return dict(full=len(week), previews=len(devos) - len(week), samples=len(samples))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", help="JSON file with a list of API responses")
    a = ap.parse_args()
    today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    raws = json.loads(Path(a.data).read_text()) if a.data else fetch_all(today)
    curated = json.loads((ROOT / "scripts/samples.json").read_text())
    resources = json.loads((ROOT / "scripts/resources.json").read_text())
    print(json.dumps(build(raws, today, ROOT, curated, resources)))


if __name__ == "__main__":
    main()
