#!/usr/bin/env python3
"""
site-graph-pagerank / build_graph.py

Bounded, robots-aware crawl of ONE site -> parsed page cache -> internal link
graph -> PageRank (three variants) -> graph-shape metrics -> audit budget.

This is the shared, deterministic evidence substrate for the whole marketplace.
Nothing here interprets anything: it measures, and it writes what it measured.

Design constraints (from the handout):
  * read-only: GET/HEAD only, never POST, never authenticated, never destructive
  * respects robots.txt (per-UA rules, Crawl-delay, Sitemap discovery)
  * bounded: page cap, depth cap, per-request timeout, hard wall-clock budget
  * portable: Python 3.8+ standard library ONLY (optional accelerators are
    auto-detected and never required)
  * deterministic: same site + same caps -> same graph and same scores

Usage:
    python3 build_graph.py --url https://example.com --workdir ./_audit
    python3 build_graph.py --url example.com --workdir ./_audit --max-pages 40 --json

Outputs (under --workdir):
    crawl/index.json          crawl manifest: every URL, status, timing, headers
    crawl/pages/<id>.json     one parsed record per fetched HTML page
    crawl/raw/<id>.html       raw (pre-JS) HTML as served, for later inspection
    graph/graph.json          nodes, edges, PageRank variants, metrics, budget
"""

import argparse
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

VERSION = "1.0.0"
DEFAULT_UA = (
    "BrandAIReadinessAudit/1.0 (+read-only site audit; respects robots.txt)"
)

SKIP_EXT = {
    ".pdf", ".zip", ".gz", ".tgz", ".rar", ".7z", ".dmg", ".exe", ".pkg",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp",
    ".mp4", ".webm", ".mov", ".avi", ".mp3", ".wav", ".ogg", ".m4a",
    ".css", ".js", ".mjs", ".json", ".xml", ".rss", ".atom", ".txt", ".csv",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".map",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
}

TRACKING_PARAMS = re.compile(
    r"^(utm_|gclid$|fbclid$|msclkid$|mc_cid$|mc_eid$|ref$|referrer$|igshid$|_ga$)",
    re.I,
)

BOILERPLATE_TAGS = {"nav", "header", "footer", "aside"}
SKIP_TEXT_TAGS = {"script", "style", "template", "svg", "noscript", "iframe"}

APP_SHELL_MARKERS = [
    ("react-root", re.compile(r'id=["\'](root|app|__next|___gatsby)["\']', re.I)),
    ("data-reactroot", re.compile(r"data-reactroot", re.I)),
    ("next-data", re.compile(r'id=["\']__NEXT_DATA__["\']', re.I)),
    ("nuxt-state", re.compile(r"window\.__NUXT__", re.I)),
    ("angular", re.compile(r"\bng-(app|version)\b", re.I)),
    ("vue-app", re.compile(r'id=["\']app["\'][^>]*>\s*</div>', re.I)),
    ("spa-router", re.compile(r"(vue-router|react-router|@sveltekit)", re.I)),
]

STATE_BLOB = re.compile(
    r"(window\.__(NEXT_DATA__|NUXT__|APOLLO_STATE__|INITIAL_STATE__|PRELOADED_STATE__)"
    r"|id=[\"']__NEXT_DATA__[\"'])",
    re.I,
)

YEAR_RE = re.compile(r"(19|20)\d{2}")
COPYRIGHT_RE = re.compile(r"(?:©|&copy;|copyright)\s*([^\n<]{0,40})", re.I)
DATE_ISO_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")


# --------------------------------------------------------------------------
# URL helpers
# --------------------------------------------------------------------------
def normalize_url(url, base=None):
    """Absolutise, strip fragments and tracking params, canonicalise slashes."""
    if base:
        url = urllib.parse.urljoin(base, url)
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if p.scheme not in ("http", "https"):
        return None
    netloc = p.netloc.lower()
    if netloc.endswith(":80") and p.scheme == "http":
        netloc = netloc[:-3]
    if netloc.endswith(":443") and p.scheme == "https":
        netloc = netloc[:-4]
    path = urllib.parse.quote(urllib.parse.unquote(p.path), safe="/%:@&=+$,~!*'()")
    if not path:
        path = "/"
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
        if not TRACKING_PARAMS.match(k)
    ]
    query = urllib.parse.urlencode(sorted(query_pairs))
    return urllib.parse.urlunsplit((p.scheme, netloc, path, query, ""))


def registrable(host):
    """Crude eTLD+1. Good enough to keep a crawl on one brand's property."""
    host = (host or "").lower().split(":")[0]
    parts = [p for p in host.split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    two = ".".join(parts[-2:])
    multi = {
        "co.uk", "org.uk", "ac.uk", "gov.uk", "co.jp", "co.in", "co.nz", "co.za",
        "com.au", "com.br", "com.mx", "com.sg", "com.tr", "com.cn", "co.kr",
    }
    if two in multi and len(parts) >= 3:
        return ".".join(parts[-3:])
    return two


def url_id(url):
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def path_section(url):
    p = urllib.parse.urlsplit(url).path.strip("/")
    return p.split("/")[0].lower() if p else "(root)"


def looks_binary(url):
    path = urllib.parse.urlsplit(url).path.lower()
    _, ext = os.path.splitext(path)
    return ext in SKIP_EXT


# --------------------------------------------------------------------------
# HTML parsing (stdlib only)
# --------------------------------------------------------------------------
class PageParser(HTMLParser):
    """Single pass over the served HTML. Collects only measurable facts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.title_parts = []
        self.meta = {}
        self.canonical = None
        self.alternates = []
        self.lang = None
        self.headings = []
        self._heading_buf = None
        self.text_parts = []
        self.text_chars = 0
        self.links = []
        self.images = {"count": 0, "missing_alt": 0, "no_dims": 0, "lazy": 0}
        self.scripts = {"external": 0, "inline": 0, "inline_bytes": 0, "jsonld": 0,
                        "defer_or_async": 0}
        self.jsonld_raw = []
        self._jsonld_buf = None
        self.noscript_chars = 0
        self._in_noscript = False
        self.microdata = False
        self.rdfa = False
        self.forms = 0
        self.search_inputs = 0
        self.iframes = 0
        self.body_started = False
        self.first_text_budget = 1500
        self.above_fold = []
        self.h1_count = 0
        self.time_tags = []

    # -- helpers -------------------------------------------------------
    def _in_boiler(self):
        return any(t in BOILERPLATE_TAGS for t in self.stack)

    def _attrs(self, attrs):
        return {k.lower(): (v if v is not None else "") for k, v in attrs}

    # -- HTMLParser API ------------------------------------------------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = self._attrs(attrs)
        self.stack.append(tag)

        if tag == "html" and "lang" in a:
            self.lang = a["lang"][:20]
        elif tag == "body":
            self.body_started = True
        elif tag == "meta":
            key = a.get("name") or a.get("property") or a.get("http-equiv")
            if key:
                self.meta[key.lower()[:60]] = a.get("content", "")[:400]
        elif tag == "link":
            rel = (a.get("rel") or "").lower()
            if "canonical" in rel:
                self.canonical = a.get("href")
            elif "alternate" in rel and a.get("hreflang"):
                self.alternates.append(
                    {"hreflang": a.get("hreflang"), "href": a.get("href")}
                )
        elif tag == "a":
            href = a.get("href")
            if href:
                rel = (a.get("rel") or "").lower()
                self.links.append(
                    {
                        "href": href[:600],
                        "rel": rel[:60],
                        "nofollow": "nofollow" in rel,
                        "in_boilerplate": self._in_boiler(),
                        "anchor": "",
                        "_idx": len(self.links),
                    }
                )
        elif tag == "img":
            self.images["count"] += 1
            if not (a.get("alt") or "").strip():
                self.images["missing_alt"] += 1
            if not (a.get("width") and a.get("height")):
                self.images["no_dims"] += 1
            if (a.get("loading") or "").lower() == "lazy":
                self.images["lazy"] += 1
        elif tag == "script":
            stype = (a.get("type") or "").lower()
            if "ld+json" in stype:
                self.scripts["jsonld"] += 1
                self._jsonld_buf = []
            elif a.get("src"):
                self.scripts["external"] += 1
                if "defer" in a or "async" in a:
                    self.scripts["defer_or_async"] += 1
            else:
                self.scripts["inline"] += 1
        elif tag == "noscript":
            self._in_noscript = True
        elif tag == "form":
            self.forms += 1
        elif tag == "input":
            t = (a.get("type") or "").lower()
            nm = (a.get("name") or "") + (a.get("id") or "") + (a.get("placeholder") or "")
            if t == "search" or "search" in nm.lower() or "q" == (a.get("name") or "").lower():
                self.search_inputs += 1
        elif tag == "iframe":
            self.iframes += 1
        elif tag in ("h1", "h2", "h3"):
            if tag == "h1":
                self.h1_count += 1
            self._heading_buf = [tag, []]
        elif tag == "time":
            if a.get("datetime"):
                self.time_tags.append(a["datetime"][:40])

        if "itemscope" in a or a.get("itemtype"):
            self.microdata = True
        if a.get("typeof") or a.get("vocab") or a.get("property"):
            if tag not in ("meta",):
                self.rdfa = True

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "noscript":
            self._in_noscript = False
        if tag in ("h1", "h2", "h3") and self._heading_buf:
            text = " ".join(self._heading_buf[1]).strip()
            if text:
                self.headings.append(
                    {"level": int(self._heading_buf[0][1]), "text": text[:200]}
                )
            self._heading_buf = None
        if tag == "script" and self._jsonld_buf is not None:
            blob = "".join(self._jsonld_buf).strip()
            if blob:
                self.jsonld_raw.append(blob[:20000])
            self._jsonld_buf = None
        # unwind the stack to the matching open tag when possible
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                if t == tag:
                    break

    def handle_data(self, data):
        if self._jsonld_buf is not None:
            self._jsonld_buf.append(data)
            return
        top = self.stack[-1] if self.stack else ""
        if top == "title":
            self.title_parts.append(data.strip())
            return
        if self._in_noscript:
            self.noscript_chars += len(data.strip())
            return
        if top in SKIP_TEXT_TAGS:
            if top == "script":
                self.scripts["inline_bytes"] += len(data)
            return
        text = data.strip()
        if not text:
            return
        if self._heading_buf:
            self._heading_buf[1].append(text)
        if self.links and self.stack and "a" in self.stack:
            if not self.links[-1]["anchor"]:
                self.links[-1]["anchor"] = text[:120]
        self.text_chars += len(text)
        if len(self.text_parts) < 4000:
            self.text_parts.append(text)
        if self.body_started and self.first_text_budget > 0 and not self._in_boiler():
            self.above_fold.append(text)
            self.first_text_budget -= len(text)

    def error(self, message):  # py<3.10 compat
        pass


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------
class Fetcher:
    def __init__(self, user_agent, timeout, max_bytes=3_000_000):
        self.ua = user_agent
        self.timeout = timeout
        self.max_bytes = max_bytes
        try:
            self.ctx = ssl.create_default_context()
        except Exception:
            self.ctx = None

    def get(self, url, method="GET"):
        started = time.time()
        req = urllib.request.Request(
            url,
            method=method,
            headers={
                "User-Agent": self.ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en;q=0.9,*;q=0.5",
                "Connection": "close",
            },
        )
        out = {
            "url": url, "status": 0, "final_url": url, "elapsed_ms": 0,
            "bytes": 0, "content_type": "", "headers": {}, "body": "", "error": None,
        }
        try:
            opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=self.ctx) if self.ctx
                else urllib.request.HTTPSHandler()
            )
            with opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(self.max_bytes)
                out["status"] = resp.status
                out["final_url"] = resp.geturl()
                out["content_type"] = resp.headers.get("Content-Type", "")
                for h in ("X-Robots-Tag", "Cache-Control", "Last-Modified",
                          "Content-Encoding", "Server", "Content-Language", "Age"):
                    v = resp.headers.get(h)
                    if v:
                        out["headers"][h] = v[:200]
                out["bytes"] = len(raw)
                charset = "utf-8"
                m = re.search(r"charset=([\w\-]+)", out["content_type"], re.I)
                if m:
                    charset = m.group(1)
                else:
                    m2 = re.search(rb'charset=["\']?([\w\-]+)', raw[:4096], re.I)
                    if m2:
                        charset = m2.group(1).decode("ascii", "ignore")
                try:
                    out["body"] = raw.decode(charset, errors="replace")
                except (LookupError, UnicodeDecodeError):
                    out["body"] = raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            # The BODY of an error response is evidence too: a Cloudflare challenge,
            # a soft-404 template, a maintenance page. Read it rather than discarding
            # it, so the audit can say what a machine actually received.
            out["status"] = e.code
            out["error"] = "http_%s" % e.code
            try:
                raw = e.read(self.max_bytes) or b""
                out["bytes"] = len(raw)
                out["content_type"] = e.headers.get("Content-Type", "") or ""
                out["final_url"] = e.geturl() or url
                for h in ("X-Robots-Tag", "Retry-After", "Server", "Cache-Control"):
                    v = e.headers.get(h)
                    if v:
                        out["headers"][h] = v[:200]
                charset = "utf-8"
                m = re.search(r"charset=([\w\-]+)", out["content_type"], re.I)
                if m:
                    charset = m.group(1)
                out["body"] = raw.decode(charset, errors="replace")
            except Exception:
                pass
        except Exception as e:  # timeouts, DNS, TLS, malformed URLs
            out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        out["elapsed_ms"] = int((time.time() - started) * 1000)
        return out


# --------------------------------------------------------------------------
# robots.txt / sitemaps
# --------------------------------------------------------------------------
AI_AGENTS = [
    "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User",
    "Claude-SearchBot", "anthropic-ai", "PerplexityBot", "Perplexity-User",
    "Google-Extended", "Applebot-Extended", "Bingbot", "Googlebot", "CCBot",
    "Amazonbot", "meta-externalagent", "cohere-ai", "YouBot",
]


def load_robots(fetcher, origin):
    url = urllib.parse.urljoin(origin, "/robots.txt")
    res = fetcher.get(url)
    info = {
        "url": url, "status": res["status"], "fetched": res["status"] == 200,
        "body_chars": len(res["body"]), "sitemaps": [], "crawl_delay": None,
        "agent_rules": {}, "raw_excerpt": res["body"][:4000],
        "blocks_all": False,
    }
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(url)
    if res["status"] == 200 and res["body"].strip():
        try:
            rp.parse(res["body"].splitlines())
        except Exception:
            rp.allow_all = True
    else:
        rp.allow_all = True
    info["sitemaps"] = [s for s in (rp.site_maps() or [])][:20]
    for agent in AI_AGENTS + ["*"]:
        try:
            allowed_root = rp.can_fetch(agent, urllib.parse.urljoin(origin, "/"))
        except Exception:
            allowed_root = True
        cd = None
        try:
            cd = rp.crawl_delay(agent)
        except Exception:
            cd = None
        info["agent_rules"][agent] = {"can_fetch_root": bool(allowed_root),
                                      "crawl_delay": cd}
    info["crawl_delay"] = info["agent_rules"].get("*", {}).get("crawl_delay")
    info["blocks_all"] = not info["agent_rules"].get("*", {}).get("can_fetch_root", True)
    return rp, info


WELL_KNOWN_PATHS = [
    "/llms.txt",              # emerging convention: a plain-text map for LLM agents
    "/llms-full.txt",
    "/ai.txt",
    "/sitemap.xml",
    "/humans.txt",
]


def probe_well_known(fetcher, origin, rp, user_agent, ignore_robots=False):
    """
    Cheap HEAD-ish probes for agent-facing surfaces, plus two structural probes:
      * soft-404 detection (a random path that returns 200 confuses every crawler)
      * origin duplication (http/https and www/non-www both serving 200 without a
        redirect splits the entity across two hostnames)
    All of the marketplace's network access lives in this skill; the three
    consumer skills are pure offline analysers over what is written here.
    """
    out = {"files": {}, "soft_404": None, "origin_variants": {}}
    for path in WELL_KNOWN_PATHS:
        u = urllib.parse.urljoin(origin, path)
        if not ignore_robots:
            try:
                if not rp.can_fetch(user_agent, u):
                    out["files"][path] = {"status": None, "skipped": "robots"}
                    continue
            except Exception:
                pass
        r = fetcher.get(u)
        out["files"][path] = {
            "status": r["status"],
            "bytes": r["bytes"],
            "content_type": (r["content_type"] or "")[:80],
            "excerpt": (r["body"] or "")[:600],
        }

    probe = urllib.parse.urljoin(origin, "/zz-audit-probe-%s" % hashlib.sha1(
        origin.encode()).hexdigest()[:10])
    r = fetcher.get(probe)
    out["soft_404"] = {
        "probe_url": probe,
        "status": r["status"],
        "is_soft_404": r["status"] == 200,
        "bytes": r["bytes"],
    }

    split = urllib.parse.urlsplit(origin)
    host = split.netloc
    alt_host = host[4:] if host.startswith("www.") else "www." + host
    for label, variant in (
        ("http", "http://%s/" % host),
        ("alt_host", "%s://%s/" % (split.scheme, alt_host)),
    ):
        r = fetcher.get(variant)
        final = r.get("final_url") or ""
        out["origin_variants"][label] = {
            "url": variant,
            "status": r["status"],
            "final_url": final,
            "redirects_to_canonical": bool(
                final and urllib.parse.urlsplit(final).netloc == host
                and urllib.parse.urlsplit(final).scheme == split.scheme
            ),
            "error": r["error"],
        }
    return out


SITEMAP_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)


def seed_from_sitemaps(fetcher, sitemap_urls, host_reg, limit=300, budget_left=30):
    """Read up to a few sitemaps for seed URLs. Never a hard requirement."""
    seeds, seen_maps, queue = [], set(), deque(sitemap_urls[:5])
    t0 = time.time()
    while queue and len(seeds) < limit and (time.time() - t0) < budget_left:
        sm = queue.popleft()
        if sm in seen_maps:
            continue
        seen_maps.add(sm)
        res = fetcher.get(sm)
        if res["status"] != 200:
            continue
        locs = SITEMAP_LOC.findall(res["body"])[:1000]
        for loc in locs:
            n = normalize_url(loc)
            if not n:
                continue
            if registrable(urllib.parse.urlsplit(n).netloc) != host_reg:
                continue
            if n.lower().endswith(".xml") or n.lower().endswith(".xml.gz"):
                if len(seen_maps) < 6:
                    queue.append(n)
                continue
            if looks_binary(n):
                continue
            seeds.append(n)
            if len(seeds) >= limit:
                break
    return seeds, sorted(seen_maps)


# --------------------------------------------------------------------------
# Graph maths (pure stdlib power iteration)
# --------------------------------------------------------------------------
def pagerank(nodes, out_edges, damping=0.85, teleport=None, tol=1.0e-10, max_iter=200):
    """
    Standard PageRank by power iteration.
      nodes      : list of node ids (order-independent, sorted for determinism)
      out_edges  : {node: set(node)} internal, self-loops removed
      teleport   : optional {node: weight} personalisation vector; uniform if None
    Dangling nodes redistribute their mass over the teleport vector, which is the
    standard formulation and keeps the total mass at exactly 1.0.
    """
    nodes = sorted(nodes)
    n = len(nodes)
    if n == 0:
        return {}, 0
    if teleport:
        total = float(sum(teleport.get(v, 0.0) for v in nodes))
        if total <= 0:
            tp = {v: 1.0 / n for v in nodes}
        else:
            tp = {v: teleport.get(v, 0.0) / total for v in nodes}
    else:
        tp = {v: 1.0 / n for v in nodes}

    rank = {v: tp[v] for v in nodes}
    out_deg = {v: len(out_edges.get(v, ())) for v in nodes}
    in_edges = {v: [] for v in nodes}
    for src in nodes:
        for dst in out_edges.get(src, ()):
            if dst in in_edges:
                in_edges[dst].append(src)

    iters = 0
    for iters in range(1, max_iter + 1):
        dangling = sum(rank[v] for v in nodes if out_deg[v] == 0)
        new = {}
        for v in nodes:
            acc = 0.0
            for src in in_edges[v]:
                if out_deg[src]:
                    acc += rank[src] / out_deg[src]
            new[v] = (1.0 - damping) * tp[v] + damping * (acc + dangling * tp[v])
        delta = sum(abs(new[v] - rank[v]) for v in nodes)
        rank = new
        if delta < tol:
            break
    return rank, iters


def hits(nodes, out_edges, iters=30):
    """Hub/authority scores. Hubs = the site's navigational spines."""
    nodes = sorted(nodes)
    if not nodes:
        return {}, {}
    hub = {v: 1.0 for v in nodes}
    auth = {v: 1.0 for v in nodes}
    in_edges = {v: [] for v in nodes}
    for src in nodes:
        for dst in out_edges.get(src, ()):
            if dst in in_edges:
                in_edges[dst].append(src)
    for _ in range(iters):
        auth = {v: sum(hub[s] for s in in_edges[v]) for v in nodes}
        norm = max(sum(auth.values()), 1e-12)
        auth = {v: a / norm for v, a in auth.items()}
        hub = {v: sum(auth[d] for d in out_edges.get(v, ()) if d in auth) for v in nodes}
        norm = max(sum(hub.values()), 1e-12)
        hub = {v: h / norm for v, h in hub.items()}
    return hub, auth


def gini(values):
    vals = sorted(v for v in values if v is not None)
    n = len(vals)
    if n == 0:
        return 0.0
    total = sum(vals)
    if total <= 0:
        return 0.0
    cum = 0.0
    for i, v in enumerate(vals, start=1):
        cum += i * v
    return round((2.0 * cum) / (n * total) - (n + 1.0) / n, 4)


def entropy_norm(values):
    vals = [v for v in values if v and v > 0]
    n = len(vals)
    if n <= 1:
        return 0.0
    import math
    total = sum(vals)
    h = -sum((v / total) * math.log(v / total) for v in vals)
    return round(h / math.log(n), 4)


# --------------------------------------------------------------------------
# Crawl
# --------------------------------------------------------------------------
def crawl(args):
    t_start = time.time()
    for sub in ("crawl/pages", "crawl/raw", "graph"):
        os.makedirs(os.path.join(args.workdir, *sub.split("/")), exist_ok=True)
    base = args.url if "://" in args.url else "https://" + args.url
    base_norm = normalize_url(base)
    if not base_norm:
        raise SystemExit("Could not parse --url %r" % args.url)
    origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(base_norm))
    host_reg = registrable(urllib.parse.urlsplit(base_norm).netloc)

    fetcher = Fetcher(args.user_agent, args.timeout)
    rp, robots_info = load_robots(fetcher, origin)

    # Politeness: honour Crawl-delay, but cap it so the wall-clock budget holds.
    delay = args.delay
    cd = robots_info.get("crawl_delay")
    delay_capped = False
    if cd:
        try:
            cd = float(cd)
            if cd > delay:
                delay = min(cd, 2.0)
                delay_capped = cd > 2.0
        except (TypeError, ValueError):
            pass

    def allowed(u):
        if args.ignore_robots:
            return True
        try:
            return rp.can_fetch(args.user_agent, u) and rp.can_fetch("*", u)
        except Exception:
            return True

    well_known = probe_well_known(fetcher, origin, rp, args.user_agent,
                                  args.ignore_robots)

    seeds, sitemaps_read = [], []
    if robots_info["sitemaps"] and not args.no_sitemap:
        seeds, sitemaps_read = seed_from_sitemaps(
            fetcher, robots_info["sitemaps"], host_reg,
            limit=max(args.max_pages * 3, 60),
            budget_left=min(30, args.budget_seconds * 0.15),
        )
    if not seeds and not args.no_sitemap:
        for guess in ("/sitemap.xml", "/sitemap_index.xml"):
            s, m = seed_from_sitemaps(fetcher, [urllib.parse.urljoin(origin, guess)],
                                      host_reg, limit=args.max_pages * 2,
                                      budget_left=10)
            if s:
                seeds, sitemaps_read = s, m
                break

    # Crawl strategy: follow links from the homepage FIRST, breadth-first. The
    # sitemap is a fallback pool, not a seed list - seeding from a large sitemap
    # (often alphabetical) would fetch a set of unrelated leaf pages, produce a
    # graph with almost no edges, and turn every graph-shape check into a false
    # positive. Sitemap URLs are sampled across path sections so that when the
    # pool is used it represents the site rather than its first N entries.
    by_section = {}
    for s in seeds:
        by_section.setdefault(path_section(s), []).append(s)
    sitemap_pool, sections = [], sorted(by_section)
    while any(by_section.values()) and len(sitemap_pool) < args.max_pages * 2:
        for sec in sections:
            if by_section[sec]:
                sitemap_pool.append(by_section[sec].pop(0))
    sitemap_pool = deque(sitemap_pool)

    entry_urls = {base_norm}
    pages, errors, blocked, seeded = {}, [], [], set()
    frontier = deque([(base_norm, 0)])
    queued = {base_norm}
    link_discovery_exhausted = False

    def budget_left():
        return args.budget_seconds - (time.time() - t_start)

    def fetch_one(item):
        u, depth = item
        if delay:
            time.sleep(delay)
        res = fetcher.get(u)
        res["depth"] = depth
        return res

    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        while (frontier or sitemap_pool) and len(pages) < args.max_pages \
                and budget_left() > 8:
            if not frontier:
                # Link-following is done; top up from the sitemap sample so the
                # audit still sees pages the navigation never reaches.
                link_discovery_exhausted = True
                added = 0
                while sitemap_pool and added < max(1, args.concurrency):
                    u = sitemap_pool.popleft()
                    if u in queued or u in pages:
                        continue
                    queued.add(u)
                    seeded.add(u)
                    entry_urls.add(u)
                    frontier.append((u, 1))
                    added += 1
                if not frontier:
                    break
            batch = []
            while frontier and len(batch) < max(1, args.concurrency):
                u, d = frontier.popleft()
                if u in pages:
                    continue
                if d > args.max_depth:
                    continue
                if looks_binary(u):
                    continue
                if not allowed(u):
                    blocked.append(u)
                    continue
                batch.append((u, d))
                if len(pages) + len(batch) >= args.max_pages:
                    break
            if not batch:
                continue
            for res in pool.map(fetch_one, batch):
                u = res["url"]
                ctype = (res.get("content_type") or "").lower()
                rec = {
                    "url": u,
                    "id": url_id(u),
                    "final_url": res["final_url"],
                    "status": res["status"],
                    "depth": res["depth"],
                    "elapsed_ms": res["elapsed_ms"],
                    "bytes": res["bytes"],
                    "content_type": ctype,
                    "headers": res["headers"],
                    "error": res["error"],
                    "html": "text/html" in ctype or "xhtml" in ctype,
                }
                pages[u] = rec
                if res["error"] and res["status"] == 0:
                    errors.append({"url": u, "error": res["error"]})
                    continue
                if not rec["html"] or not res["body"]:
                    continue
                # Error and challenge responses are parsed too: their CONTENT is
                # evidence (a bot wall, a soft 404, a maintenance page). They are
                # kept out of the graph and their links are not followed.
                parsed = parse_page(rec, res["body"], host_reg, args)
                rec["parsed_id"] = parsed["id"]
                write_json(
                    os.path.join(args.workdir, "crawl", "pages", parsed["id"] + ".json"),
                    parsed,
                )
                if args.keep_raw:
                    raw_path = os.path.join(args.workdir, "crawl", "raw",
                                            parsed["id"] + ".html")
                    with open(raw_path, "w", encoding="utf-8") as fh:
                        fh.write(res["body"][: args.max_raw_chars])
                rec["n_internal_links"] = len(parsed["internal_targets"])
                if res["status"] >= 400:
                    continue
                for tgt in parsed["internal_targets"]:
                    if tgt not in queued and len(queued) < args.max_pages * 6:
                        frontier.append((tgt, res["depth"] + 1))
                        queued.add(tgt)

    crawl_seconds = round(time.time() - t_start, 2)
    index = {
        "tool": "site-graph-pagerank/build_graph.py",
        "version": VERSION,
        "base_url": base_norm,
        "origin": origin,
        "registrable_domain": host_reg,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t_start)),
        "crawl_seconds": crawl_seconds,
        "user_agent": args.user_agent,
        "caps": {
            "max_pages": args.max_pages, "max_depth": args.max_depth,
            "timeout": args.timeout, "budget_seconds": args.budget_seconds,
            "concurrency": args.concurrency, "delay_used": delay,
            "crawl_delay_capped": delay_capped,
        },
        "robots": robots_info,
        "well_known": well_known,
        "sitemaps_read": sitemaps_read,
        "sitemap_seed_count": len(seeds),
        "entry_urls": sorted((entry_urls & set(pages)) | {base_norm}),
        "sitemap_seeded_urls": sorted(seeded & set(pages)),
        "link_discovery_exhausted": link_discovery_exhausted and not frontier,
        "crawl_truncated": bool(frontier or sitemap_pool) and len(pages) >= args.max_pages,
        "blocked_by_robots": blocked[:200],
        "errors": errors[:100],
        "urls_discovered": len(queued),
        "pages": {u: {k: v for k, v in r.items() if k != "body"} for u, r in pages.items()},
    }
    write_json(os.path.join(args.workdir, "crawl", "index.json"), index)
    return index, base_norm


def parse_page(rec, body, host_reg, args):
    p = PageParser()
    try:
        p.feed(body)
        p.close()
    except Exception:
        pass  # malformed HTML: keep whatever was parsed before the failure

    base_for_links = rec["final_url"] or rec["url"]
    internal, external_domains, links_out = [], set(), []
    seen_targets = set()
    for ln in p.links[:1500]:
        abs_u = normalize_url(ln["href"], base_for_links)
        if not abs_u:
            continue
        host = urllib.parse.urlsplit(abs_u).netloc
        is_internal = registrable(host) == host_reg
        if is_internal:
            if not looks_binary(abs_u) and abs_u not in seen_targets:
                seen_targets.add(abs_u)
                internal.append(abs_u)
        else:
            external_domains.add(host.lower())
        links_out.append(
            {
                "target": abs_u,
                "internal": is_internal,
                "anchor": ln["anchor"],
                "nofollow": ln["nofollow"],
                "boilerplate": ln["in_boilerplate"],
            }
        )

    shell_markers = [name for name, rx in APP_SHELL_MARKERS if rx.search(body[:200000])]
    text = " ".join(p.text_parts)
    above = " ".join(p.above_fold)[:1500]
    years = sorted({int(y) for y in YEAR_RE.findall(text[:60000])})
    copyrights = [m.strip()[:60] for m in COPYRIGHT_RE.findall(body[-6000:])][:5]
    iso_dates = sorted({"-".join(d) for d in DATE_ISO_RE.findall(body[:120000])})[:30]

    return {
        "id": rec["id"],
        "url": rec["url"],
        "final_url": rec["final_url"],
        "status": rec["status"],
        "depth": rec["depth"],
        "elapsed_ms": rec["elapsed_ms"],
        "bytes": rec["bytes"],
        "headers": rec["headers"],
        "section": path_section(rec["url"]),
        "title": " ".join(p.title_parts).strip()[:300] or (p.meta.get("og:title", "")[:300]),
        "lang": p.lang,
        "meta": p.meta,
        "canonical": normalize_url(p.canonical, base_for_links) if p.canonical else None,
        "alternates": p.alternates[:20],
        "headings": p.headings[:60],
        "h1_count": p.h1_count,
        "text": text[:20000],
        "text_chars": p.text_chars,
        "word_count": len(text.split()),
        "above_fold_text": above,
        "internal_targets": internal[:400],
        "links": links_out[:600],
        "internal_link_count": len(internal),
        "boilerplate_link_count": sum(1 for l in links_out if l["boilerplate"] and l["internal"]),
        "external_domains": sorted(external_domains)[:120],
        "images": p.images,
        "scripts": p.scripts,
        "script_bytes": p.scripts["inline_bytes"],
        "html_bytes": len(body),
        "noscript_chars": p.noscript_chars,
        "jsonld_raw": p.jsonld_raw[:20],
        "microdata": p.microdata,
        "rdfa": p.rdfa,
        "forms": p.forms,
        "search_inputs": p.search_inputs,
        "iframes": p.iframes,
        "app_shell_markers": shell_markers,
        "state_blob": bool(STATE_BLOB.search(body[:200000])),
        "years_mentioned": years[-8:],
        "copyright_strings": copyrights,
        "iso_dates": iso_dates,
        "time_tags": p.time_tags[:20],
    }


# --------------------------------------------------------------------------
# Graph assembly
# --------------------------------------------------------------------------
def build_graph(index, args):
    pages_dir = os.path.join(args.workdir, "crawl", "pages")
    parsed = {}
    for u, rec in index["pages"].items():
        pid = rec.get("parsed_id")
        if not pid:
            continue
        if (rec.get("status") or 0) >= 400:
            continue  # parsed for evidence, but not a node of the site's graph
        path = os.path.join(pages_dir, pid + ".json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                parsed[u] = json.load(fh)

    nodes = sorted(parsed)
    node_set = set(nodes)

    if not nodes:
        # The site served nothing crawlable. Emit a well-formed empty graph so the
        # rest of the marketplace can still run and report WHY, rather than crashing.
        graph = {
            "version": VERSION, "base_url": index["base_url"],
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "damping": args.damping, "entry_urls": [],
            "home_url": index["base_url"], "nav_core": [], "nodes": {},
            "edges_out": {}, "edges_out_content": {}, "orphan_urls": [],
            "unreachable_from_home_urls": [], "deep_urls": [], "dangling_urls": [],
            "boilerplate_only_urls": [], "ranking": [],
            "metrics": {
                "nodes": 0, "edges": 0, "avg_out_degree": 0.0,
                "pagerank_iterations": 0, "pagerank_gini": 0.0,
                "pagerank_entropy_normalised": 0.0, "pagerank_mass_top3": 0.0,
                "max_depth_seen": 0, "avg_depth": 0.0, "dangling_pages": 0,
                "dangling_ratio": 0.0, "orphan_pages": 0,
                "unreachable_from_home": 0, "deep_pages_4plus_hops": 0,
                "boilerplate_only_pages": 0, "boilerplate_only_ratio": 0.0,
                "nav_core_size": 0, "median_response_ms": 0,
                "broken_internal_pages": sum(
                    1 for r in index["pages"].values()
                    if 400 <= (r.get("status") or 0) < 600),
            },
            "budget": {"deep_check_urls": [], "rationale": "no pages were crawlable",
                       "coverage_pagerank_mass": 0.0},
        }
        write_json(os.path.join(args.workdir, "graph", "graph.json"), graph)
        return graph

    out_all, out_content = {}, {}
    edge_count = 0
    for u, rec in parsed.items():
        dsts_all, dsts_content = set(), set()
        for ln in rec["links"]:
            if not ln["internal"]:
                continue
            t = ln["target"]
            if t == u or t not in node_set:
                continue
            dsts_all.add(t)
            if not ln["boilerplate"]:
                dsts_content.add(t)
        out_all[u] = dsts_all
        out_content[u] = dsts_content
        edge_count += len(dsts_all)

    entry = [u for u in index.get("entry_urls", []) if u in node_set] or nodes[:1]
    home = index["base_url"] if index["base_url"] in node_set else (entry[0] if entry else nodes[0])

    pr_all, it_all = pagerank(nodes, out_all, damping=args.damping)
    pr_content, _ = pagerank(nodes, out_content, damping=args.damping)
    # Home-biased PageRank models the reader/crawler that lands on the homepage and
    # follows links. Comparing it with uniform PageRank exposes pages that exist but
    # are not reachable by clicking.
    pr_home, _ = pagerank(nodes, out_all, damping=args.damping, teleport={home: 1.0})
    hub, auth = hits(nodes, out_all)

    # Hop distance from the homepage over internal links (None = unreachable).
    hops = {u: None for u in nodes}
    hops[home] = 0
    q = deque([home])
    while q:
        cur = q.popleft()
        for nxt in sorted(out_all.get(cur, ())):
            if hops.get(nxt) is None and nxt != home:
                hops[nxt] = hops[cur] + 1
                q.append(nxt)

    indeg_all, indeg_content = {u: 0 for u in nodes}, {u: 0 for u in nodes}
    for src, dsts in out_all.items():
        for d in dsts:
            indeg_all[d] += 1
    for src, dsts in out_content.items():
        for d in dsts:
            indeg_content[d] += 1

    # site-wide boilerplate link core: internal targets present on >=80% of pages
    counter = {}
    for u, rec in parsed.items():
        for t in set(ln["target"] for ln in rec["links"]
                     if ln["internal"] and ln["boilerplate"]):
            counter[t] = counter.get(t, 0) + 1
    # 0.6 rather than 0.8: a handful of odd pages (error pages, challenge pages,
    # landing pages with a stripped template) should not erase a nav that the rest
    # of the site plainly shares.
    threshold = max(2, int(0.6 * len(nodes)))
    nav_core = sorted([t for t, c in counter.items() if c >= threshold])

    ordered = sorted(nodes, key=lambda u: (-pr_all[u], u))
    rank_of = {u: i + 1 for i, u in enumerate(ordered)}
    n = len(nodes)

    node_records = {}
    for u in nodes:
        rec = parsed[u]
        pct = 1.0 - ((rank_of[u] - 1) / max(1, n - 1)) if n > 1 else 1.0
        node_records[u] = {
            "id": rec["id"],
            "url": u,
            "title": rec["title"],
            "section": rec["section"],
            "depth": rec["depth"],
            "status": rec["status"],
            "word_count": rec["word_count"],
            "pagerank": round(pr_all[u], 8),
            "pagerank_content_only": round(pr_content[u], 8),
            "pagerank_home_biased": round(pr_home[u], 8),
            "hops_from_home": hops[u],
            "pagerank_rank": rank_of[u],
            "pagerank_percentile": round(pct, 4),
            "hub_score": round(hub.get(u, 0.0), 6),
            "authority_score": round(auth.get(u, 0.0), 6),
            "in_degree": indeg_all[u],
            "in_degree_content": indeg_content[u],
            "out_degree": len(out_all[u]),
            "out_degree_content": len(out_content[u]),
            # Links to anywhere internal, including pages the crawl never fetched.
            # out_degree above is confined to the crawled sample; this one is a
            # property of the page itself and is what "dead end" must be judged on.
            "internal_links_on_page": rec["internal_link_count"],
            "sitemap_seeded": u in set(index.get("sitemap_seeded_urls") or []),
            "boilerplate_only_inlinks": indeg_all[u] > 0 and indeg_content[u] == 0,
            "elapsed_ms": rec["elapsed_ms"],
            "bytes": rec["bytes"],
        }

    pr_values = [node_records[u]["pagerank"] for u in nodes]
    # A page is a dead end only if IT links nowhere internally - not merely if the
    # pages it links to happened to fall outside this crawl's sample.
    dangling = [u for u in nodes if node_records[u]["internal_links_on_page"] == 0]
    # Orphan / unreachable claims are only sound once link-following has run out;
    # otherwise they are artefacts of the page cap, not properties of the site.
    exhausted = bool(index.get("link_discovery_exhausted"))
    orphans = ([u for u in nodes if node_records[u]["in_degree"] == 0 and u != home]
               if exhausted else [])
    unreachable = ([u for u in nodes
                    if node_records[u]["hops_from_home"] is None and u != home]
                   if exhausted else [])
    boiler_only = [u for u in nodes
                   if node_records[u]["boilerplate_only_inlinks"] and u != home]
    deep = [u for u in nodes
            if (node_records[u]["hops_from_home"] or 0) >= 4]
    depths = [node_records[u]["depth"] for u in nodes]

    top3_mass = sum(sorted(pr_values, reverse=True)[:3])
    metrics = {
        "nodes": n,
        "edges": edge_count,
        "avg_out_degree": round(edge_count / max(1, n), 2),
        "pagerank_iterations": it_all,
        "pagerank_gini": gini(pr_values),
        "pagerank_entropy_normalised": entropy_norm(pr_values),
        "pagerank_mass_top3": round(top3_mass, 4),
        "max_depth_seen": max(depths) if depths else 0,
        "avg_depth": round(sum(depths) / max(1, n), 2),
        "dangling_pages": len(dangling),
        "dangling_ratio": round(len(dangling) / max(1, n), 3),
        "orphan_pages": len(orphans),
        "unreachable_from_home": len(unreachable),
        "deep_pages_4plus_hops": len(deep),
        "boilerplate_only_pages": len(boiler_only),
        "boilerplate_only_ratio": round(len(boiler_only) / max(1, n), 3),
        "nav_core_size": len(nav_core),
        "crawl_truncated": bool(index.get("crawl_truncated")),
        "link_discovery_exhausted": exhausted,
        "sitemap_seeded_pages": len(index.get("sitemap_seeded_urls") or []),
        "median_response_ms": sorted(
            [node_records[u]["elapsed_ms"] for u in nodes]
        )[n // 2] if n else 0,
        "broken_internal_pages": sum(
            1 for r in index["pages"].values() if 400 <= (r.get("status") or 0) < 600
        ),
    }

    # ---- audit budget: PageRank-ranked, section-diversified ---------------
    top_by_pr = ordered[: args.top_k]
    seen_sections = {node_records[u]["section"] for u in top_by_pr}
    for u in ordered:
        if len(top_by_pr) >= args.top_k + args.diversity_slots:
            break
        s = node_records[u]["section"]
        if s not in seen_sections:
            top_by_pr.append(u)
            seen_sections.add(s)
    budget = {
        "deep_check_urls": top_by_pr,
        "rationale": (
            "Expensive checks run on the highest-PageRank pages first (that is where "
            "crawler attention and human traffic concentrate), plus one representative "
            "page per otherwise-unrepresented URL section so the sample is not confined "
            "to a single part of the site."
        ),
        "coverage_pagerank_mass": round(sum(node_records[u]["pagerank"] for u in top_by_pr), 4),
    }

    graph = {
        "version": VERSION,
        "base_url": index["base_url"],
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "damping": args.damping,
        "entry_urls": entry,
        "home_url": home,
        "nav_core": nav_core[:60],
        "nodes": node_records,
        "edges_out": {u: sorted(out_all[u]) for u in nodes},
        "edges_out_content": {u: sorted(out_content[u]) for u in nodes},
        "orphan_urls": orphans,
        "unreachable_from_home_urls": unreachable,
        "deep_urls": deep,
        "dangling_urls": dangling,
        "boilerplate_only_urls": boiler_only,
        "metrics": metrics,
        "budget": budget,
        "ranking": ordered,
    }
    write_json(os.path.join(args.workdir, "graph", "graph.json"), graph)
    return graph


# --------------------------------------------------------------------------
def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True, ensure_ascii=False)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Crawl one site and build its PageRank graph.")
    ap.add_argument("--url", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--max-depth", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--budget-seconds", type=float, default=150.0)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--delay", type=float, default=0.05)
    ap.add_argument("--damping", type=float, default=0.85)
    ap.add_argument("--top-k", type=int, default=12)
    ap.add_argument("--diversity-slots", type=int, default=4)
    ap.add_argument("--user-agent", default=DEFAULT_UA)
    ap.add_argument("--max-raw-chars", type=int, default=400000)
    ap.add_argument("--keep-raw", action="store_true", default=True)
    ap.add_argument("--no-keep-raw", dest="keep_raw", action="store_false")
    ap.add_argument("--no-sitemap", action="store_true")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="NOT for audits. Present only so the offline selftest can "
                         "run against a local fixture server with no robots.txt.")
    ap.add_argument("--json", action="store_true", help="print a summary as JSON")
    args = ap.parse_args(argv)

    os.makedirs(args.workdir, exist_ok=True)
    index, base = crawl(args)
    graph = build_graph(index, args)

    summary = {
        "base_url": base,
        "pages_fetched": len(index["pages"]),
        "html_nodes": graph["metrics"]["nodes"],
        "edges": graph["metrics"]["edges"],
        "crawl_seconds": index["crawl_seconds"],
        "robots_fetched": index["robots"]["fetched"],
        "robots_blocks_all": index["robots"]["blocks_all"],
        "orphan_pages": graph["metrics"]["orphan_pages"],
        "pagerank_gini": graph["metrics"]["pagerank_gini"],
        "deep_check_urls": len(graph["budget"]["deep_check_urls"]),
        "workdir": os.path.abspath(args.workdir),
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print("site-graph-pagerank %s" % VERSION)
        for k, v in summary.items():
            print("  %-22s %s" % (k, v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
