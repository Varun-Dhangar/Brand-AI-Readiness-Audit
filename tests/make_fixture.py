#!/usr/bin/env python3
"""
Generate a synthetic 'defective' site used by the offline selftest.

Every defect is planted deliberately so the selftest can assert that the
marketplace's deterministic checks find it, with no network access required.

Planted defects
  1. /pricing            linked ONLY from the global footer  -> boilerplate-only inlinks
  2. /orphan             reachable only via sitemap.xml      -> orphan page
  3. /products/*         empty SPA shell, text only in JS    -> JS render gap
  4. robots.txt          Disallow: / for GPTBot + ClaudeBot  -> AI crawler block
  5. no JSON-LD anywhere except a broken block on /about     -> structured data gaps
  6. /legacy             copyright 2016, stale dates         -> staleness
  7. /deadend            no outgoing internal links          -> dangling node
  8. no viewport meta on /products/b                          -> mobile finding
  9. /about              two <h1>s                            -> heading hygiene
 10. /broken-link target /missing (404)                      -> broken internal link
"""
import os
import sys

NAV = (
    '<nav><a href="/">Home</a> <a href="/about">About</a> '
    '<a href="/products/a">Widget A</a> <a href="/products/b">Widget B</a> '
    '<a href="/blog/one">Blog</a></nav>'
)
FOOTER = (
    '<footer><a href="/">Home</a> <a href="/about">About</a> '
    '<a href="/pricing">Pricing</a> <a href="/legacy">Legacy</a> '
    '<a href="/deadend">Contact</a> <a href="/products/a">Widget A</a> '
    '<a href="/products/b">Widget B</a> <a href="/blog/one">Blog</a> '
    '<p>&copy; 2016 Acme Widget Co.</p></footer>'
)


def page(title, body, viewport=True, extra_head="", nav=NAV, footer=FOOTER):
    vp = '<meta name="viewport" content="width=device-width, initial-scale=1">' if viewport else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>{vp}{extra_head}
</head><body>{nav}<main>{body}</main>{footer}</body></html>"""


PAGES = {
    "index.html": page(
        "Acme Widget Co",
        "<h1>Acme Widget Co</h1><p>We make widgets. Established some time ago. "
        "Our widgets are the best widgets for widget-related purposes.</p>"
        '<p><a href="/about">Learn more</a> and <a href="/missing">see the guide</a>.</p>',
    ),
    "about.html": page(
        "About",
        "<h1>About Acme</h1><h1>Our Story</h1><p>Acme Widget Co was founded in 2011 "
        "in Bengaluru, India. We employ 42 people and ship to 19 countries.</p>"
        '<p><a href="/blog/one">Read the blog</a></p>',
        extra_head='<script type="application/ld+json">{"@context":"https://schema.org",'
                   '"@type":"Organization","name":}</script>',
    ),
    "pricing.html": page(
        "Pricing",
        "<h1>Pricing</h1><p>Plans start at $49 per month. Enterprise is custom.</p>",
    ),
    "legacy.html": page(
        "Legacy Widgets",
        "<h1>Legacy Widgets</h1><p>Last updated 2016-03-04. Prices as of 2016.</p>",
    ),
    "deadend.html": page(
        "Contact",
        "<h1>Contact</h1><p>Email us.</p>",
        nav="", footer="<footer><p>&copy; 2016 Acme</p></footer>",
    ),
    "orphan.html": page(
        "Widget Sizing Guide",
        "<h1>Widget Sizing Guide</h1><p>A long, useful guide nothing links to.</p>",
    ),
    "products/a.html": page(
        "Widget A",
        '<div id="root"></div>',
        extra_head='<script src="/static/app.js"></script>',
    ),
    "products/b.html": page(
        "Widget B",
        '<div id="__next"></div>'
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{"name":"Widget B","price":"$99"}}}</script>',
        viewport=False,
    ),
    "blog/one.html": page(
        "How widgets work",
        "<h1>How widgets work</h1><p>Widgets work by widgeting. Published 2016-01-02.</p>"
        '<p><a href="/products/a">Widget A</a></p>',
    ),
}

ROBOTS = """User-agent: GPTBot
Disallow: /

User-agent: ClaudeBot
Disallow: /

User-agent: *
Disallow: /admin/
Allow: /

Sitemap: {base}/sitemap.xml
"""

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{entries}
</urlset>
"""


def build(root, base_url):
    for rel, html in PAGES.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(html)
    os.makedirs(os.path.join(root, "static"), exist_ok=True)
    with open(os.path.join(root, "static", "app.js"), "w", encoding="utf-8") as fh:
        fh.write("// pretend bundle\nwindow.__DATA__={name:'Widget A',price:'$79'};\n" + "x=1;\n" * 400)
    with open(os.path.join(root, "robots.txt"), "w", encoding="utf-8") as fh:
        fh.write(ROBOTS.format(base=base_url))
    entries = "\n".join(
        "  <url><loc>%s/%s</loc></url>" % (base_url, rel.replace("index.html", "").replace(".html", ""))
        for rel in PAGES
    )
    with open(os.path.join(root, "sitemap.xml"), "w", encoding="utf-8") as fh:
        fh.write(SITEMAP.format(entries=entries))
    return root


# ---------------------------------------------------------------------------
# A deliberately WELL-BUILT site. The point of this fixture is the opposite of
# the one above: an auditor that reports problems here is producing false
# positives, which is the failure mode the rubric cares most about.
# ---------------------------------------------------------------------------
import time as _time

YEAR = _time.gmtime().tm_year

CLEAN_NAV = ('<nav><a href="/">Home</a> <a href="/about">About</a> '
             '<a href="/services">Services</a> <a href="/pricing">Pricing</a> '
             '<a href="/contact">Contact</a></nav>')
CLEAN_FOOTER = ('<footer><a href="/press">Press</a> <a href="/blog/tuning-kilns">Blog</a>'
                '<p>&copy; %d Northwind Ceramics Ltd. Registered in Leeds, UK.</p>'
                '</footer>' % YEAR)

ORG_LD = """<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Organization",
 "name":"Northwind Ceramics","url":"%(base)s/",
 "logo":"%(base)s/logo.png",
 "description":"Northwind Ceramics is a studio pottery workshop in Leeds making hand-thrown tableware for restaurants.",
 "foundingDate":"2014","email":"studio@northwind-ceramics.example",
 "telephone":"+44 113 496 0000",
 "address":{"@type":"PostalAddress","addressLocality":"Leeds","addressCountry":"GB"},
 "sameAs":["https://www.linkedin.com/company/northwind-ceramics",
           "https://www.wikidata.org/wiki/Q000000",
           "https://www.crunchbase.com/organization/northwind-ceramics"]}
</script>"""

PROSE = (
    "Northwind Ceramics is a studio pottery workshop based in Leeds, United Kingdom. "
    "We were founded in 2014 and we make hand-thrown stoneware tableware for "
    "restaurants, hotels and home cooks. Every piece is thrown on the wheel in our "
    "workshop, fired twice in an electric kiln, and finished with a food-safe glaze "
    "that we mix ourselves. We currently supply thirty-one restaurants across the "
    "north of England and ship internationally through a single courier partner. "
    "Our team is eight people: four throwers, two glaze technicians and two people "
    "who handle orders and delivery. If you would like to commission a range, the "
    "fastest route is to email the studio and describe the service you run, the "
    "number of covers you seat, and the date you need the first delivery."
)


def clean_page(title, desc, body, base, canonical, extra_ld=""):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{title} | Northwind Ceramics</title>
<meta name="description" content="{desc}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="canonical" href="{base}{canonical}">
{ORG_LD % {"base": base}}{extra_ld}
</head><body>{CLEAN_NAV}<main><h1>{title}</h1>{body}</main>{CLEAN_FOOTER}</body></html>"""


def build_clean(root, base_url):
    b = base_url
    pages = {
        "index.html": clean_page(
            "Hand-thrown tableware from Leeds",
            "Northwind Ceramics is a Leeds studio pottery making hand-thrown "
            "stoneware tableware for restaurants since 2014.",
            f"<p>{PROSE}</p><p>See our <a href='/services'>commission service</a>, "
            f"read <a href='/pricing'>current prices</a> from &pound;18 per piece, "
            f"or <a href='/contact'>book a studio visit</a>. Recent work is covered "
            f"in our <a href='/blog/tuning-kilns'>workshop notes</a>.</p>", b, "/"),
        "about.html": clean_page(
            "About the studio",
            "Founded in 2014 in Leeds, Northwind Ceramics is an eight-person studio "
            "pottery workshop.",
            f"<p>{PROSE}</p><p>Our founder, Ada Whitfield, trained in Stoke-on-Trent. "
            f"Read the <a href='/press'>press coverage</a> or see "
            f"<a href='/pricing'>pricing</a> and <a href='/contact'>get in touch</a>."
            f"</p>", b, "/about"),
        "services.html": clean_page(
            "Restaurant commissions",
            "We design and throw bespoke tableware ranges for restaurants, from "
            "sampling to delivery.",
            f"<p>{PROSE}</p><p>A commission runs in four stages: sampling, approval, "
            f"production and delivery. Typical lead time is ten weeks. "
            f"<a href='/pricing'>See prices</a> and then "
            f"<a href='/contact'>request a quote</a>.</p>", b, "/services"),
        "pricing.html": clean_page(
            "Pricing",
            "Plates from £18, bowls from £22, full restaurant ranges quoted per "
            "cover.",
            f"<p>Side plates start at &pound;18 each. Dinner plates are &pound;26 "
            f"each. Bowls start at &pound;22. A full restaurant range is quoted per "
            f"cover and typically lands between &pound;40 and &pound;70 per place "
            f"setting depending on glaze and volume. {PROSE}</p>"
            f"<p><a href='/contact'>Request a quote</a> or read about "
            f"<a href='/services'>how commissions work</a>.</p>", b, "/pricing"),
        "contact.html": clean_page(
            "Contact the studio",
            "Email studio@northwind-ceramics.example or call +44 113 496 0000.",
            f"<p>Email <a href='mailto:studio@northwind-ceramics.example'>"
            f"studio@northwind-ceramics.example</a> or call +44 113 496 0000. The "
            f"workshop is at Unit 4, Sheepscar Works, Leeds LS7 2AH, United Kingdom, "
            f"and is open Tuesday to Friday. {PROSE}</p>"
            f"<p>Before you write, it helps to read <a href='/pricing'>pricing</a> "
            f"and <a href='/services'>the commission process</a>.</p>", b, "/contact"),
        "press.html": clean_page(
            "Press and coverage",
            "Independent coverage of Northwind Ceramics in the trade and national "
            "press.",
            f"<p>{PROSE}</p><ul>"
            f"<li><a href='https://www.theguardian.com/example-northwind'>The "
            f"Guardian on northern studio potteries</a></li>"
            f"<li><a href='https://www.bbc.co.uk/example-northwind'>BBC Look North "
            f"workshop feature</a></li>"
            f"<li><a href='https://craftscouncil.org.uk/example'>Crafts Council "
            f"directory entry</a></li></ul>"
            f"<p><a href='/about'>More about the studio</a>.</p>", b, "/press"),
        "blog/tuning-kilns.html": clean_page(
            "Tuning an electric kiln for stoneware",
            "Workshop notes on firing schedules for stoneware glazes.",
            f"<p><time datetime='{YEAR}-0{max(1, _time.gmtime().tm_mon % 9)}-12'>"
            f"Published {YEAR}</time> by Ada Whitfield.</p><p>{PROSE}</p>"
            f"<p>Related: <a href='/services'>commission service</a> and "
            f"<a href='/pricing'>pricing</a>.</p>", b, "/blog/tuning-kilns",
            extra_ld="""<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Article",
 "headline":"Tuning an electric kiln for stoneware",
 "datePublished":"%d-03-12","author":{"@type":"Person","name":"Ada Whitfield"}}
</script>""" % YEAR),
    }
    for rel, html in pages.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(html)
    with open(os.path.join(root, "robots.txt"), "w", encoding="utf-8") as fh:
        fh.write("User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % base_url)
    with open(os.path.join(root, "llms.txt"), "w", encoding="utf-8") as fh:
        fh.write("# Northwind Ceramics\n\nStudio pottery in Leeds, founded 2014.\n"
                 "- [Pricing](%s/pricing)\n- [Contact](%s/contact)\n"
                 % (base_url, base_url))
    entries = "\n".join(
        "  <url><loc>%s/%s</loc></url>"
        % (base_url, rel.replace("index.html", "").replace(".html", ""))
        for rel in pages)
    with open(os.path.join(root, "sitemap.xml"), "w", encoding="utf-8") as fh:
        fh.write(SITEMAP.format(entries=entries))
    return root


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "./_fixture"
    base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8099"
    print(build(out, base))
