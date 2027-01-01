import re
#!/usr/bin/env python3
"""Static site builder for Kunal Darwani & Company, Chartered Accountants.

Usage:  python build.py            -> builds into ./dist
        python build.py --drafts   -> also renders posts marked `draft: true`

Content lives in:
  data/site.json          firm details and partners
  data/categories.json    service categories (display order)
  data/compliance.json    compliance calendar
  content/services/*.md   one file per service (front matter + body)
  content/blog/*.md       blog posts (front matter + body). `service:` links a post to a service page.
  content/pages/*.md      static pages (disclaimer, privacy, about)
"""
import json, re, shutil, sys, datetime as dt
from html import unescape
from pathlib import Path
from xml.sax.saxutils import escape

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).parent
DIST = ROOT / "dist"
SHOW_DRAFTS = "--drafts" in sys.argv

MD = markdown.Markdown(extensions=["extra", "sane_lists", "toc"])


def parse_md(path: Path):
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    MD.reset()
    html = MD.convert(body.strip())
    words = len(re.findall(r"\w+", body))
    meta.setdefault("slug", path.stem)
    meta["html"] = html
    meta["reading_minutes"] = max(1, round(words / 200))
    # "On this page" list for the article side rail (H2 headings only)
    meta["toc"] = [{"id": t["id"], "name": t["name"]} for t in getattr(MD, "toc_tokens", []) if t.get("level") == 2]
    return meta


def load_json(name):
    return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))


def fmt_date(d):
    if isinstance(d, str):
        d = dt.date.fromisoformat(d)
    return d.strftime("%-d %B %Y")


def main():
    site = load_json("site.json")
    categories = load_json("categories.json")
    compliance = load_json("compliance.json")
    upd_path = ROOT / "data" / "updates.json"
    updates = json.loads(upd_path.read_text(encoding="utf-8")) if upd_path.exists() else {"items": []}
    sum_path = ROOT / "data" / "summaries.json"
    summaries = json.loads(sum_path.read_text(encoding="utf-8")) if sum_path.exists() else {}
    # Due-date cards: hide past and extra dates in the page itself (the site is rebuilt daily), so the card
    # does not visibly shrink once site.js runs. site.js still corrects the list if the day has changed.
    today_ist = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date().isoformat()

    def upcoming(items, n):
        left, out = n, []
        for it in items:
            show = it["date"] >= today_ist and left > 0
            left -= show
            out.append({**it, "hide": not show})
        return out
    updates["updated_human"] = fmt_date(updates["updated"][:10]) if updates.get("updated") else ""
    for u in updates["items"]:
        u["date_human"] = fmt_date(u["date"])
        u["summary"] = summaries.get(u["link"], {}).get("summary", "")
    upd_news = [u for u in updates["items"] if u["kind"] == "news"]
    upd_circ = [u for u in updates["items"] if u["kind"] == "circular"]

    services = [parse_md(p) for p in sorted((ROOT / "content/services").glob("*.md"))]
    services.sort(key=lambda s: (s.get("order", 999), s["title"]))
    svc_by_slug = {s["slug"]: s for s in services}

    posts = []
    for p in (ROOT / "content/blog").glob("*.md"):
        post = parse_md(p)
        if post.get("draft") and not SHOW_DRAFTS:
            continue
        d = post.get("date")
        post["date"] = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))
        post["date_human"] = fmt_date(post["date"])
        posts.append(post)
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)

    for s in services:
        s["posts"] = [p for p in posts if p.get("service") == s["slug"]]
    for p in posts:
        p["service_obj"] = svc_by_slug.get(p.get("service"))

    cats = []
    for c in categories:
        c = dict(c)
        c["services"] = [s for s in services if s.get("category") == c["slug"]]
        cats.append(c)

    pages = {p.stem: parse_md(p) for p in (ROOT / "content/pages").glob("*.md")}

    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    enq = load_json("enquiry.json")
    enq_json = json.dumps({k: enq[k] for k in ("other", "popular", "items")}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    import hashlib  # cache-busting: links change whenever the CSS/JS changes, so visitors never get a stale stylesheet
    asset_v = hashlib.md5(b"".join((ROOT / "static" / f).read_bytes() for f in ("css/site.css", "js/site.js"))).hexdigest()[:8]
    # Page speed: the stylesheet (fonts + site.css, lightly minified) is inlined in every page's <head>,
    # so the first paint does not wait for a separate CSS download (PageSpeed "render-blocking requests").
    css = (ROOT / "static/css/fonts.css").read_text(encoding="utf-8") + "\n" + (ROOT / "static/css/site.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};,>])\s*", r"\1", css).replace(";}", "}").replace("</", "<\\/").strip()
    env.globals.update(site=site, categories=cats, year=dt.date.today().year, asset_v=asset_v,
                       build_date=dt.date.today().isoformat(), enq_json=enq_json, inline_css=css, upcoming=upcoming)

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    shutil.copytree(ROOT / "static", DIST / "static")
    try:  # smaller script for visitors; the readable copy stays in static/js
        import rjsmin
        js_out = DIST / "static/js/site.js"
        js_out.write_text(rjsmin.jsmin(js_out.read_text(encoding="utf-8")), encoding="utf-8")
    except ImportError:
        print("  rjsmin not installed: site.js published without minifying")

    urls = []
    base = site["base_url"].rstrip("/")
    org = {
        "@type": "AccountingService", "@id": base + "/#firm",
        "name": f"{site['firm_name']}, {site['firm_type']}", "url": base + "/",
        "telephone": site["phones"][0], "email": site["email"],
        "address": {"@type": "PostalAddress", "streetAddress": ", ".join(site["address_lines"][:2]),
                    "addressLocality": "Agra", "postalCode": "282001", "addressRegion": "Uttar Pradesh",
                    "addressCountry": "IN"},
        "areaServed": "IN",
    }

    def page_url(out):
        return f"{base}/{out}".replace("/index.html", "/")

    def render(tpl, out, depth=0, schema=None, lastmod=None, og_type="website", **ctx):
        rel = "../" * depth
        url = page_url(out)
        graph = [org] + ([schema] if schema else []) + list(ctx.pop("extra_schema", None) or [])
        ld = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("</", "<\\/")
        html = env.get_template(tpl).render(rel=rel, canonical=url, og_type=og_type, jsonld=ld, **ctx)
        target = DIST / out
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
        # Only real content dates go in the sitemap: stamping every page with the build date on
        # each daily build teaches Google to ignore <lastmod> for the whole site.
        urls.append((out, lastmod))

    render("updates.html", "updates.html", updates=updates, upd_news=upd_news, upd_circ=upd_circ,
           page_title="Latest News & Notifications", nav="updates")
    render("home.html", "index.html", services=services, posts=posts[:3],
           upd_news=upd_news[:6], upd_circ=upd_circ[:6], updates=updates,
           compliance=compliance, page_title=None, nav="home")
    render("services.html", "services/index.html", 1, page_title="Services", nav="services")
    for s in services:
        # Title tag carries the city for local search ("GST Registration in Agra");
        # the on-page H1 stays as the plain service name. A service can override with seo_title.
        render("service.html", f"services/{s['slug']}.html", 1, s=s,
               page_title=s.get("seo_title") or f"{s['title']} in Agra", description=s.get("summary"), nav="services")
    # Knowledge Centre search: one small word list per article (title, summary, keywords, FAQ and full text),
    # downloaded only when a visitor uses the search box. Rebuilt on every build, so new articles are included.
    def _search_words(text):
        text = unescape(re.sub(r"<[^>]+>", " ", text)).lower()
        found = set(re.findall(r"[a-z0-9]+", text))
        found |= {re.sub(r"[^a-z0-9]", "", w) for w in re.findall(r"[a-z0-9]+(?:[-\u2011/][a-z0-9]+)+", text)}  # GSTR-9 -> gstr9
        found |= {a + b for a, b in re.findall(r"\b([a-z]{2,5}) (\d[a-z0-9]{0,2})\b", text)}  # GSTR 9 -> gstr9
        return " ".join(sorted(w for w in found if len(w) <= 24))
    search_index = {}
    for p in posts:
        kw = p.get("keywords") or []
        kw = " ".join(map(str, kw)) if isinstance(kw, list) else str(kw)
        faq_text = " ".join(f"{f['q']} {f['a']}" for f in p.get("faq") or [])
        search_index[p["slug"]] = {"k": _search_words(kw),
                                   "b": _search_words(" ".join([p["title"], p.get("summary") or "", p["html"], faq_text]))}
    search_json = json.dumps(search_index, ensure_ascii=False, separators=(",", ":"))
    (DIST / "blog").mkdir(exist_ok=True)
    (DIST / "blog" / "search.json").write_text(search_json, encoding="utf-8")
    render("blog.html", "blog/index.html", 1, posts=posts, page_title="Knowledge Centre", nav="blog",
           search_v=hashlib.md5(search_json.encode("utf-8")).hexdigest()[:8])
    partners_by_name = {x["name"]: x for x in site.get("partners", [])}

    def author_schema(name):
        """Person schema linked to the partner's profile, so Google can tie the article to a real, qualified author."""
        a = {"@type": "Person", "name": name}
        partner = partners_by_name.get(name)
        if partner:
            a["url"] = f"{base}/partners.html#{partner['slug']}"
            a["jobTitle"] = "Chartered Accountant"
            if partner.get("qualifications"):
                a["honorificSuffix"] = partner["qualifications"]
            a["worksFor"] = {"@id": base + "/#firm"}
        return a

    for p in posts:
        p["author_slug"] = (partners_by_name.get(p.get("author")) or {}).get("slug")
        # Internal links (26 Nov 2026): up to 5 related posts (same service first, then shared keyword words),
        # plus previous/next article, so every post is linked from several others and gets crawled.
        def _words(q):
            kw = q.get("keywords") or []
            kw = kw if isinstance(kw, list) else [kw]
            return {w for w in re.findall(r"[a-z0-9]+", (" ".join(map(str, kw)) + " " + q["title"]).lower()) if len(w) > 3}
        mine = _words(p)
        same = [q for q in posts if q is not p and q.get("service") == p.get("service")]
        others = sorted((q for q in posts if q is not p and q not in same),
                        key=lambda q: len(mine & _words(q)), reverse=True)
        p["related"] = (same + others)[:5]
        # Latest articles (excluding this one and anything already in related)
        try:
            from scripts.make_social_image import TOPIC as _TOPIC
            _svc = str(p.get("service") or "")
            p["topic"] = next((v for k, v in _TOPIC if k in _svc or k in p["slug"]), "Compliance")
        except Exception:
            p["topic"] = "Compliance"
        p["recent"] = [q for q in posts if q is not p and q not in p["related"][:4]][:4]
        i = posts.index(p)
        p["newer"] = posts[i - 1] if i > 0 else None
        p["older"] = posts[i + 1] if i + 1 < len(posts) else None
        desc = p.get("meta_description") or p.get("summary")
        url = page_url(f"blog/{p['slug']}.html")
        article = {"@type": "Article", "headline": p["title"][:110], "description": desc,
                   "datePublished": p["date"].isoformat(),
                   "dateModified": str(p.get("updated") or p["date"]),
                   "author": author_schema(p.get("author", "CA. Kunal Darwani")),
                   "publisher": {"@id": base + "/#firm"}, "mainEntityOfPage": url,
                   "inLanguage": "en-IN"}
        if p.get("keywords"):
            article["keywords"] = ", ".join(p["keywords"]) if isinstance(p["keywords"], list) else p["keywords"]
        faq = p.get("faq") or []
        faq_schema = {"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": f["a"]}}
            for f in faq]} if faq else None
        og_image = None
        try:  # branded social cards: Instagram (portrait) + Google / link preview (wide)
            from scripts.make_social_image import card, card_wide
            (DIST / "social").mkdir(exist_ok=True)
            card(p, p["slug"], DIST / "social" / f"{p['slug']}.png")
            card_wide(p, p["slug"], DIST / "social" / f"{p['slug']}-wide.png")
            og_image = f"{base}/social/{p['slug']}-wide.png"
            article["image"] = og_image
        except Exception as e:  # never break the site build over an image
            print(f"  social image skipped for {p['slug']}: {e}")
        render("post.html", f"blog/{p['slug']}.html", 1, p=p, compliance=compliance,
               author_obj=partners_by_name.get(p.get("author")), page_title=p.get("seo_title") or p["title"],
               description=desc, nav="blog", og_type="article", schema=article, og_image=og_image,
               extra_schema=[faq_schema] if faq_schema else None,
               lastmod=str(p.get("updated") or p["date"]))
    render("partners.html", "partners.html", page_title="Partners", nav="partners")
    render("calendar.html", "compliance-calendar.html", compliance=compliance,
           page_title="Compliance Calendar", nav="calendar")
    render("contact.html", "contact.html", page_title="Contact", nav="contact")
    agra = load_json("agra.json")
    agra_faq = {"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", f["a"])}}
        for f in agra["faq"]]}
    render("agra.html", "chartered-accountants-in-agra.html", faq=agra["faq"], extra_schema=[agra_faq],
           page_title="Chartered Accountants in Agra – Income Tax, GST, Audit",
           description=("Kunal Darwani & Company, Chartered Accountants, Tajganj, Agra: income tax returns, GST, "
                        "tax and statutory audit, company law and accounting. Office address, hours and how to send a query."),
           nav="agra")
    render("careers.html", "careers.html", page_title="Careers",
           description="Careers at Kunal Darwani & Company, Chartered Accountants, Agra. Apply for articleship, CA, accounts and tax roles.", nav="careers")
    art = load_json("articleship.json")
    art_url = page_url("articleship-in-agra.html")
    art_faq = {"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": f["q"], "acceptedAnswer": {"@type": "Answer", "text": f["a"]}}
        for f in art["faq"]]}
    job = None
    if art.get("open"):
        st = art["stipend"]
        job = {"@type": "JobPosting", "title": "Articled Assistant (CA Articleship)",
               "description": ("<p>Two-year CA articleship (ICAI New Scheme) with Kunal Darwani &amp; Company, "
                               "Chartered Accountants, Agra. Training focuses on statutory audits, bank audits and income tax / GST litigation, "
                               "along with tax, GST, ROC and accounting work, handled end to end with AI tools under the partners' supervision.</p>"
                               "<p>Eligibility: passed both groups of CA Intermediate and completed ICITSS.</p>"
                               f"<p>Stipend: Rs. {st['year1']:,} a month in the first year and Rs. {st['year2']:,} in the second year, "
                               f"plus Rs. {st['single_attempt_bonus']:,} a month for students who cleared both Intermediate groups in a single attempt.</p>"),
               "datePosted": art["date_posted"], "validThrough": art["valid_through"] + "T23:59:59+05:30",
               "employmentType": "INTERN", "industry": "Accounting",
               "hiringOrganization": {"@type": "Organization", "name": f"{site['firm_name']}, {site['firm_type']}",
                                      "sameAs": base + "/"},
               "jobLocation": {"@type": "Place", "address": org["address"]},
               "baseSalary": {"@type": "MonetaryAmount", "currency": "INR",
                              "value": {"@type": "QuantitativeValue", "minValue": st["year1"],
                                        "maxValue": st["year2"] + st["single_attempt_bonus"], "unitText": "MONTH"}},
               "educationRequirements": {"@type": "EducationalOccupationalCredential",
                                         "credentialCategory": "professional certificate"},
               "qualifications": "Passed both groups of CA Intermediate (ICAI) and completed ICITSS",
               "url": art_url}
    render("articleship.html", "articleship-in-agra.html", a=art, schema=job, extra_schema=[art_faq],
           page_title="CA Articleship in Agra – Stipend & How to Apply",
           description=(f"CA articleship in Agra with Kunal Darwani & Company, Chartered Accountants: 2-year ICAI New Scheme "
                        f"training in statutory audit, bank audit and litigation, stipend Rs. {art['stipend']['year1']:,}–{art['stipend']['year2']:,} a month, and how to apply."),
           nav="careers")
    for slug, pg in pages.items():
        render("page.html", f"{slug}.html", pg=pg, page_title=pg["title"], description=pg.get("meta_description"), nav=slug)

    # Old-site URLs -> new pages (instant redirect pages; kept out of the sitemap).
    redirects = {k: v for k, v in load_json("redirects.json").items() if not k.startswith("_")}
    for old, new in redirects.items():
        target = f"{base}/{new}".replace("/index.html", "/")
        stub = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
                f'<title>Moved</title><link rel="canonical" href="{target}">'
                f'<meta http-equiv="refresh" content="0; url={target}">'
                f'<script>location.replace("{target}")</script></head>'
                f'<body><p>This page has moved to <a href="{target}">{target}</a>.</p></body></html>')
        out = DIST / f"{old}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            raise SystemExit(f"Redirect {old} would overwrite a real page")
        out.write_text(stub, encoding="utf-8")

    # sitemap + RSS
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f"  <url><loc>{page_url(u)}</loc>" + (f"<lastmod>{lm}</lastmod>" if lm else "") + "</url>" for u, lm in urls]
    sm.append("</urlset>")
    (DIST / "sitemap.xml").write_text("\n".join(sm), encoding="utf-8")
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")
    # IndexNow ownership file (public by design); same key as scripts/indexnow.py
    (DIST / "cbecb4000334324190d9cb6e542666af.txt").write_text("cbecb4000334324190d9cb6e542666af")

    items = "".join(
        f"<item><title>{escape(p['title'])}</title><link>{base}/blog/{p['slug']}.html</link>"
        f"<guid>{base}/blog/{p['slug']}.html</guid>"
        f"<pubDate>{p['date'].strftime('%a, %d %b %Y 00:00:00 +0530')}</pubDate>"
        f"<description>{escape(p.get('summary', ''))}</description></item>"
        for p in posts[:30])
    rss = (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
           f"<title>{escape(site['firm_name'])} – Knowledge Centre</title><link>{base}/blog/</link>"
           f"<description>Tax, GST, company law and accounting updates</description>{items}</channel></rss>")
    (DIST / "blog" / "feed.xml").write_text(rss, encoding="utf-8")
    (DIST / "CNAME").write_text(site["domain"] + "\n")

    print(f"Built {len(urls)} pages: {len(services)} services, {len(posts)} posts -> {DIST}")


if __name__ == "__main__":
    main()
