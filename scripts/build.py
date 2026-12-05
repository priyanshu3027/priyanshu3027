#!/usr/bin/env python3
"""Builds every SVG in assets/ for the profile README.

All lettering is converted to vector outlines, because GitHub shows README
images through <img>, where web fonts cannot load. Live numbers (bounty,
Ship's Log, sea chart) come from the GitHub GraphQL API; if no token is set
the last saved scripts/stats.json is used instead.

    GH_TOKEN=$(gh auth token) python scripts/build.py
"""
import base64
import colorsys
import datetime as dt
import json
import math
import os
import random
import sys
import urllib.request
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "scripts" / "fonts"
OUT = ROOT / "assets"
STATS_FILE = ROOT / "scripts" / "stats.json"
LOGIN = "priyanshu3027"
W = 900


# ----------------------------------------------------------------- palette
def hsl(h, s, l):
    r, g, b = colorsys.hls_to_rgb(h / 360, l / 100, s / 100)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


BG = hsl(222, 52, 6)
CARD = hsl(220, 42, 10)
CARD2 = hsl(220, 36, 15)
BORDER = hsl(220, 30, 20)
FG = hsl(40, 40, 94)
MUTED = hsl(215, 18, 72)
GOLD = hsl(44, 96, 56)
RED = hsl(356, 80, 58)
SEA = hsl(192, 85, 46)
PARCH = hsl(40, 58, 84)
PARCH2 = hsl(38, 50, 76)
INK = hsl(24, 45, 12)
INKSOFT = hsl(24, 28, 30)
STAMP = "#b3202c"

GOLD_GRAD = (
    '<linearGradient id="gold" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#ffe27a"/><stop offset=".55" stop-color="#fbc123"/>'
    '<stop offset="1" stop-color="#e88a06"/></linearGradient>'
)
BASE_CSS = "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"


# ------------------------------------------------------------ text engine
class Kerning:
    """Pair kerning read straight from the font's GPOS table."""

    def __init__(self, tt):
        self.lookups, self.cache = [], {}
        try:
            gpos = tt["GPOS"].table
            wanted = set()
            for rec in gpos.FeatureList.FeatureRecord:
                if rec.FeatureTag == "kern":
                    wanted.update(rec.Feature.LookupListIndex)
            for i in sorted(wanted):
                subs = []
                for st in gpos.LookupList.Lookup[i].SubTable:
                    st = getattr(st, "ExtSubTable", st)
                    if type(st).__name__ == "PairPos":
                        subs.append((set(st.Coverage.glyphs), st))
                if subs:
                    self.lookups.append(subs)
        except Exception:
            self.lookups = []

    def get(self, a, b):
        key = (a, b)
        if key not in self.cache:
            total = 0
            for subs in self.lookups:
                for cov, st in subs:
                    if a not in cov:
                        continue
                    if st.Format == 1:
                        ps = st.PairSet[st.Coverage.glyphs.index(a)]
                        hit = next((r for r in ps.PairValueRecord if r.SecondGlyph == b), None)
                        if hit is None:
                            continue
                        v = hit.Value1
                    else:
                        c1 = st.ClassDef1.classDefs.get(a, 0)
                        c2 = st.ClassDef2.classDefs.get(b, 0)
                        v = st.Class1Record[c1].Class2Record[c2].Value1
                    total += (getattr(v, "XAdvance", 0) or 0) if v else 0
                    break
            self.cache[key] = total
        return self.cache[key]


class Font:
    def __init__(self, file, fallback=None):
        self.tt = TTFont(FONTS / file)
        self.gs = self.tt.getGlyphSet()
        self.cmap = self.tt.getBestCmap()
        self.upm = self.tt["head"].unitsPerEm
        self.adv = self.tt["hmtx"].metrics
        self.kern = Kerning(self.tt)
        self.fallback = fallback

    def _run(self, text, size, ls):
        """Yield (font, glyph, x offset) and finally the total width."""
        x, prev, out = 0.0, None, []
        for ch in text:
            f = self
            while ord(ch) not in f.cmap and f.fallback:
                f = f.fallback
            g = f.cmap.get(ord(ch), ".notdef")
            s = size / f.upm
            if prev and prev[0] is f:
                x += f.kern.get(prev[1], g) * s
            out.append((f, g, x))
            x += f.adv[g][0] * s + ls
            prev = (f, g)
        return out, (x - ls if text else 0.0)

    def width(self, text, size, ls=0):
        return self._run(text, size, ls)[1]

    def d(self, text, size, x, y, anchor="start", ls=0):
        run, w = self._run(text, size, ls)
        if anchor == "middle":
            x -= w / 2
        elif anchor == "end":
            x -= w
        prec = 1 if size >= 12 else 2
        ntos = lambda v: ("%.*f" % (prec, v)).rstrip("0").rstrip(".") or "0"
        parts = []
        for f, g, off in run:
            pen = SVGPathPen(f.gs, ntos=ntos)
            s = size / f.upm
            f.gs[g].draw(TransformPen(pen, (s, 0, 0, -s, x + off, y)))
            parts.append(pen.getCommands())
        return "".join(parts)


SGM = Font("SpaceGrotesk-Medium.ttf")
SGB = Font("SpaceGrotesk-Bold.ttf")
PIRATA = Font("PirataOne-Regular.ttf", SGB)
BANG = Font("Bangers-Regular.ttf", SGB)
FELL = Font("IMFeENit28P.ttf", SGM)
PLAY = Font("PlayfairDisplay-Black.ttf", SGB)


def tx(font, text, size, x, y, fill, anchor="start", ls=0, extra=""):
    return f'<path d="{font.d(text, size, x, y, anchor, ls)}" fill="{fill}" {extra}/>'


def fit(font, text, size, maxw, ls=0):
    """Largest size <= `size` at which `text` fits in maxw."""
    w = font.width(text, size, ls)
    return size if w <= maxw else size * maxw / w


def wrap(font, text, size, maxw):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and font.width(trial, size) > maxw:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def para(font, text, size, x, y, maxw, fill, lh=1.45, anchor="start", max_lines=None):
    lines = wrap(font, text, size, maxw)
    if max_lines:
        lines = lines[:max_lines]
    out = "".join(tx(font, ln, size, x, y + i * size * lh, fill, anchor) for i, ln in enumerate(lines))
    return out, len(lines) * size * lh


def chips(items, x, y, maxw, fill, stroke, color, font=None, size=11.5, h=23, padx=10, gap=6):
    font = font or SGM
    out, cx, cy = [], x, y
    for it in items:
        w = font.width(it, size) + 2 * padx
        if cx + w > x + maxw and cx > x:
            cx, cy = x, cy + h + gap
        out.append(
            f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{w:.1f}" height="{h}" rx="{h / 2}" fill="{fill}" stroke="{stroke}"/>'
            + tx(font, it, size, cx + padx, cy + h / 2 + size * 0.36, color)
        )
        cx += w + gap
    return "".join(out), cy + h - y


def berry(font, amount, size, x, y, fill, anchor="start"):
    """Bounty figure with the barred-B currency mark drawn by hand."""
    num = f"{amount:,}" if isinstance(amount, int) else amount
    bw = font.width("B", size)
    gap = size * 0.12
    total = bw + gap + font.width(num, size)
    if anchor == "middle":
        x -= total / 2
    elif anchor == "end":
        x -= total
    bar = (
        f'<rect x="{x + bw * 0.43:.1f}" y="{y - size * 0.83:.1f}" width="{size * 0.075:.2f}" '
        f'height="{size * 0.98:.1f}" fill="{fill}"/>'
    )
    return tx(font, "B", size, x, y, fill) + bar + tx(font, num, size, x + bw + gap, y, fill), total


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")


def svg(w, h, body, label, defs="", style=""):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{esc(label)}"><title>{esc(label)}</title>'
        f"<defs>{GOLD_GRAD}{defs}</defs><style>{BASE_CSS}{style}</style>{body}</svg>"
    )


def card(h, kicker, title, body, label, defs="", style="", w=W, note=""):
    tw = PIRATA.width(title, 36)
    head = tx(BANG, kicker, 13.5, 32, 36, RED, ls=1.6) + tx(PIRATA, title, 36, 32, 74, "url(#gold)")
    x2 = w - 32
    if note:
        nw = SGM.width(note, 11.5)
        head += tx(SGM, note, 11.5, w - 32, 66, MUTED, "end")
        x2 = w - 32 - nw - 14
    head += (
        f'<line x1="{32 + tw + 18:.0f}" y1="62" x2="{x2:.0f}" y2="62" stroke="{GOLD}" stroke-opacity=".4" '
        'stroke-width="1.6" stroke-dasharray="1 8" stroke-linecap="round"/>'
    )
    bg = (
        f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="16" fill="{CARD}" stroke="{BORDER}"/>'
        f'<rect x="1" y="1" width="{w - 2}" height="110" rx="15" fill="url(#sheen)"/>'
    )
    sheen = (
        '<linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{GOLD}" stop-opacity=".07"/><stop offset="1" stop-color="{GOLD}" stop-opacity="0"/>'
        "</linearGradient>"
    )
    return svg(w, h, bg + head + body, label, sheen + defs, style)


# ------------------------------------------------------------ small parts
def wave_path(width, period, amp, y, depth):
    d, x = f"M0 {y}", 0
    while x < width + period:
        d += f" q{period / 4} {-amp} {period / 2} 0 t{period / 2} 0"
        x += period
    return d + f" V{y + depth} H0 Z"


def jagged(w, h, rng, step=9, bite=3.2):
    pts = []
    for i in range(int(w / step) + 1):
        pts.append((min(i * step, w), rng.uniform(0, bite)))
    for i in range(1, int(h / step) + 1):
        pts.append((w - rng.uniform(0, bite), min(i * step, h)))
    for i in range(1, int(w / step) + 1):
        pts.append((max(w - i * step, 0), h - rng.uniform(0, bite)))
    for i in range(1, int(h / step)):
        pts.append((rng.uniform(0, bite), h - i * step))
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts) + "Z"


def ship(fill="#08080f", lamp=GOLD):
    """Three-masted ship silhouette in a 130 x 100 box."""
    sails = ""
    for m, top in ((38, 20), (66, 8), (94, 22)):
        sails += f'<rect x="{m - 1.2}" y="{top - 6}" width="2.4" height="{72 - top + 6}"/>'
        sails += f'<path d="M{m - 13} {top + 2}Q{m} {top - 2} {m + 13} {top + 2}L{m + 15} {top + 22}Q{m} {top + 27} {m - 15} {top + 22}Z"/>'
        sails += f'<path d="M{m - 16} {top + 26}Q{m} {top + 22} {m + 16} {top + 26}L{m + 18} {66}Q{m} {70} {m - 18} {66}Z"/>'
    return (
        f'<g fill="{fill}">{sails}'
        '<path d="M4 58L37 18 37 62Z"/>'
        '<path d="M-6 56L22 68 20 70-7 58Z"/>'
        '<path d="M12 70H118Q122 62 126 56L128 70Q124 90 104 94H34Q16 90 12 70Z"/>'
        '<path d="M65 2Q73 -1 80 3Q73 6 65 8Z"/></g>'
        f'<g fill="{lamp}"><circle cx="44" cy="80" r="1.6"/><circle cx="62" cy="80" r="1.6"/>'
        '<circle cx="80" cy="80" r="1.6"/><circle cx="98" cy="80" r="1.6"/></g>'
    )


def icon(name, x, y, color, s=1.0):
    paths = {
        "anchor": '<circle cx="12" cy="5" r="2.6"/><path d="M12 7.6V21M5 13a7 7 0 0 0 14 0M8.5 11.5h7"/>',
        "compass": '<circle cx="12" cy="12" r="9.5"/><path d="M15.8 8.2l-2 5.6-5.6 2 2-5.6z"/>',
        "download": '<path d="M12 3.5v11.5M7 10.5l5 5 5-5M4.5 20.5h15"/>',
        "mail": '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3.5 8l8.5 5.8L20.5 8"/>',
        "link": '<rect x="3.5" y="3.5" width="17" height="17" rx="3.5"/><path d="M8 10.5V16M8 7.6v.2M12 16v-5.5M12 13a2.2 2.2 0 0 1 4.4 0v3"/>',
        "pin": '<path d="M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.4"/>',
    }[name]
    return (
        f'<g transform="translate({x} {y}) scale({s})" fill="none" stroke="{color}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{paths}</g>'
    )


def catmull(points):
    d = f"M{points[0][0]} {points[0][1]}"
    for i in range(len(points) - 1):
        p0 = points[max(i - 1, 0)]
        p1, p2 = points[i], points[i + 1]
        p3 = points[min(i + 2, len(points) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]} {p2[1]}"
    return d


# ------------------------------------------------------------------ data
ME = {
    "name": "Priyanshu Singh",
    "epithet": "“THE AGENTIC ENGINEER”",
    "roles": [
        "Generative AI & Agentic Automation",
        "Full-Stack (MERN) Engineer",
        "Open-source MCP Server Builder",
        "Playwright Test Automation",
        "Data & Machine Learning",
    ],
}

HEADLINES = [
    ("WANTED POSTER ISSUED", "Rookie engineer spotted at Chennai Port — the Captain's Log has been recovered!"),
    ("GRAND LINE ENTERED", "Rookie crosses the Grand Line and joins the IIT Madras-incubated Planys crew!"),
    ("SHOCKWAVES IN THE AI SEAS", "Open-source MCP server with 111 tests sighted — the World Tech Government is nervous!"),
    ("UNPRECEDENTED", "Confirmed: one engineer, FOUR Devil Fruits — Full-Stack, Agentic AI, Data and DevOps!"),
    ("TREASURE HAUL", "AWS GenAI, ReactJS and more — a treasure chest of certifications uncovered!"),
]

FEATS = [
    ("111", "Automated tests on my open-source MCP server"),
    ("70+", "REST endpoints across 13 modules in AlumSphere"),
    ("84.98%", "Accuracy of my tuned XGBoost model"),
    ("300K+", "Transactions modelled in my ETL pipeline"),
]

VOYAGE = [
    ("2021", "Starting Village", "HCL TechBee Qualified", "Where the voyage was charted"),
    ("2024", "East Blue", "BSc — Ewing Christian College", "Prayagraj, Uttar Pradesh"),
    ("2026", "Grand Line", "MCA — Chandigarh University", "Punjab · CGPA 7.86"),
    ("Sep 2026", "New World", "Engineer — Planys Technologies", "Chennai · Marine robotics"),
]

PROJECTS = [
    {
        "file": "bounty-rov",
        "title": "ROV Telemetry MCP Server",
        "subtitle": "Vehicle telemetry for AI assistants",
        "bounty": "1,110,000,000",
        "status": "OPEN SOURCE",
        "text": "Open-source Model Context Protocol server that lets AI assistants read underwater-vehicle "
        "telemetry over MAVLink. Read-only by design: 8 typed tools, a dive simulator and 111 automated tests in CI.",
        "stack": ["TypeScript", "MCP SDK", "MAVLink", "Zod", "Vitest", "GitHub Actions"],
    },
    {
        "file": "bounty-alumsphere",
        "title": "AlumSphere",
        "subtitle": "AI-powered alumni networking & placement platform",
        "bounty": "700,000,000",
        "status": "FULL-STACK + GENAI",
        "text": "MERN platform connecting students and alumni, with real-time chat on Socket.io, OpenAI + Gemini "
        "career features, 70+ REST endpoints with JWT, RBAC and 2FA, and a 27-test Playwright suite in CI.",
        "stack": ["React.js", "Node.js", "Express.js", "MongoDB", "Socket.io", "OpenAI", "Gemini", "Docker", "Playwright"],
    },
    {
        "file": "bounty-phonepe",
        "title": "PhonePe Transaction Analytics",
        "subtitle": "ETL & business intelligence",
        "bounty": "300,000,000",
        "status": "DATA & BI",
        "text": "ETL workflows in Power Query and SQL that clean and model 300,000+ transactions and 110,000+ user "
        "records, with KPI dashboards for volume, success rate and revenue built on DAX measures.",
        "stack": ["Power BI", "SQL", "Power Query", "DAX", "Excel"],
    },
    {
        "file": "bounty-road-safety",
        "title": "Road Safety Intelligence",
        "subtitle": "Accident severity prediction",
        "bounty": "84,980,000",
        "status": "MACHINE LEARNING",
        "text": "End-to-end ML pipeline on five years of Indian accident data, from cleaning and class balancing to "
        "feature engineering. XGBoost tuned to 84.98% accuracy and served through a Flask REST endpoint.",
        "stack": ["Python", "Scikit-learn", "XGBoost", "Pandas", "NumPy", "Flask"],
    },
]

FRUITS = [
    ("Full-Stack no Mi", "Paramecia · Frontend + Backend", hsl(355, 78, 56),
     ["React.js", "Node.js", "Express.js", "REST APIs", "JWT / RBAC", "Socket.io", "Flask", "Tailwind CSS", "MVC", "Figma UI/UX"]),
    ("Agent Agent no Mi", "Logia · Generative AI", hsl(270, 70, 62),
     ["Claude Code", "Multi-agent Workflows", "MCP Servers", "OpenAI API", "Gemini API", "Prompt Engineering", "RAG", "Embeddings", "Vector DBs", "LangChain"]),
    ("Data Data no Mi", "Zoan · ML & Analytics", hsl(150, 55, 42),
     ["Python", "Scikit-learn", "XGBoost", "Pandas", "NumPy", "Feature Engineering", "ETL", "Power BI", "Tableau", "SQL"]),
    ("Ship Ship no Mi", "Paramecia · DevOps & Testing", hsl(205, 80, 52),
     ["Docker", "Docker Compose", "Nginx", "Linux", "GitHub Actions", "Playwright", "Vitest", "Postman", "AWS (EC2, S3, IAM, RDS)"]),
]

FUNDAMENTALS = [
    ("Languages", ["JavaScript (ES6+)", "TypeScript", "Python", "SQL", "HTML5", "CSS3"]),
    ("Databases", ["MongoDB", "PostgreSQL", "MySQL"]),
    ("Practices", ["SDLC", "Agile / Scrum", "Code Review", "DSA", "OOP", "System Design"]),
    ("Crew Tools", ["Git", "GitHub", "Bitbucket", "Jira", "Copilot", "OpenAI Codex"]),
]

TREASURE = [
    ("Generative AI Foundations", "AWS Academy", "Certification"),
    ("ReactJS", "Infosys Springboard · 2025", "Certification"),
    ("Google Data Analytics Professional", "Google · In progress", "Certification"),
    ("HCL TechBee Qualified", "HCL · 2021", "Certification"),
    ("NSS Unit Leader", "Led National Service Scheme projects", "Leadership"),
    ("CU Hackathon", "EdTech & Deepfake Defense themes", "Hackathon"),
]


# ------------------------------------------------------------ live stats
def gql(query, token):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"login": LOGIN}}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme-build"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]["user"]


def fetch_stats(token):
    u = gql(
        """query($login:String!){user(login:$login){createdAt followers{totalCount}
        pullRequests{totalCount} issues{totalCount}
        repositories(ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC,first:100){totalCount
          nodes{stargazerCount languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name color}}}}}
        contributionsCollection{contributionCalendar{totalContributions
          weeks{contributionDays{date contributionCount}}}}}}""",
        token,
    )
    first = int(u["createdAt"][:4])
    this = dt.datetime.now(dt.timezone.utc).year
    parts = " ".join(
        f'y{y}:contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{y}-12-31T23:59:59Z")'
        "{totalCommitContributions contributionCalendar{totalContributions}}"
        for y in range(first, this + 1)
    )
    years = gql("query($login:String!){user(login:$login){" + parts + "}}", token)
    langs = {}
    for repo in u["repositories"]["nodes"]:
        for e in repo["languages"]["edges"]:
            item = langs.setdefault(e["node"]["name"], {"color": e["node"]["color"] or "#8b949e", "size": 0})
            item["size"] += e["size"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    return {
        "followers": u["followers"]["totalCount"],
        "prs": u["pullRequests"]["totalCount"],
        "issues": u["issues"]["totalCount"],
        "repos": u["repositories"]["totalCount"],
        "stars": sum(r["stargazerCount"] for r in u["repositories"]["nodes"]),
        "commits": sum(v["totalCommitContributions"] for v in years.values()),
        "contributions": sum(v["contributionCalendar"]["totalContributions"] for v in years.values()),
        "last_year": cal["totalContributions"],
        "weeks": [[[d["date"], d["contributionCount"]] for d in w["contributionDays"]] for w in cal["weeks"]],
        "languages": sorted(
            ({"name": k, **v} for k, v in langs.items()), key=lambda x: -x["size"]
        ),
    }


def load_stats():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        try:
            stats = fetch_stats(token)
            STATS_FILE.write_text(json.dumps(stats, separators=(",", ":")) + "\n", encoding="utf-8")
            return stats
        except Exception as e:  # keep the last good numbers rather than fail the build
            print(f"warning: live stats unavailable ({e}); using saved copy", file=sys.stderr)
    if not STATS_FILE.exists():
        sys.exit("No GH_TOKEN and no scripts/stats.json to fall back on.")
    return json.loads(STATS_FILE.read_text(encoding="utf-8"))


def bounty_of(s):
    """Starting bounty from the portfolio, raised by real GitHub activity."""
    return (
        30_000_000
        + s["contributions"] * 1_000_000
        + s["repos"] * 10_000_000
        + s["prs"] * 2_000_000
        + (s["stars"] + s["followers"]) * 5_000_000
    )


# -------------------------------------------------------------- the hero
def build_hero(stats):
    H, HOR = 480, 338
    rng = random.Random(3027)
    defs = (
        f'<clipPath id="frame"><rect width="{W}" height="{H}" rx="18"/></clipPath>'
        f'<clipPath id="above"><rect width="{W}" height="{HOR}"/></clipPath>'
        '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#0a0c1c"/><stop offset=".3" stop-color="#33203f"/>'
        '<stop offset=".56" stop-color="#8a4f47"/><stop offset=".82" stop-color="#e39b5b"/>'
        '<stop offset="1" stop-color="#cf7a68"/></linearGradient>'
        '<linearGradient id="sea" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#b96d62"/><stop offset=".18" stop-color="#6a3c4b"/>'
        '<stop offset=".55" stop-color="#231a2f"/><stop offset="1" stop-color="#070b17"/></linearGradient>'
        '<radialGradient id="glow"><stop offset="0" stop-color="#ffe9b0" stop-opacity=".75"/>'
        '<stop offset=".45" stop-color="#ffc878" stop-opacity=".28"/><stop offset="1" stop-color="#ffc878" stop-opacity="0"/></radialGradient>'
        '<radialGradient id="parch" cx=".5" cy=".45" r=".75"><stop offset="0" stop-color="#eedfbb"/>'
        '<stop offset=".7" stop-color="#dcc699"/><stop offset="1" stop-color="#b9996a"/></radialGradient>'
        '<linearGradient id="shade" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#05070f" stop-opacity=".5"/>'
        '<stop offset=".62" stop-color="#05070f" stop-opacity=".12"/><stop offset="1" stop-color="#05070f" stop-opacity="0"/></linearGradient>'
        '<filter id="sepia"><feColorMatrix values=".42 .72 .18 0 .02  .34 .64 .16 0 .01  .24 .48 .12 0 0  0 0 0 1 0"/></filter>'
    )
    css = (
        ".tw{animation:tw 3.2s ease-in-out infinite}@keyframes tw{50%{opacity:.15}}"
        ".st{animation:st 4s ease-in-out infinite}@keyframes st{50%{opacity:.08}}"
        ".bird{animation:fly 46s linear infinite}@keyframes fly{to{transform:translateX(980px)}}"
        ".w1{animation:wv 9s linear infinite}.w2{animation:wv 14s linear infinite reverse}"
        "@keyframes wv{to{transform:translateX(-180px)}}"
        ".cur{animation:bl 1s steps(1) infinite}@keyframes bl{50%{opacity:0}}"
        ".pulse{animation:pu 2.6s ease-in-out infinite}@keyframes pu{50%{opacity:.45}}"
    )
    b = [f'<g clip-path="url(#frame)"><rect width="{W}" height="{HOR}" fill="url(#sky)"/>']
    for _ in range(46):
        x, y = rng.uniform(0, W), rng.uniform(4, 170)
        b.append(
            f'<circle class="tw" cx="{x:.0f}" cy="{y:.0f}" r="{rng.choice([.6, .8, 1, 1.3])}" fill="#fff" '
            f'opacity="{rng.uniform(.35, .9):.2f}" style="animation-delay:-{rng.uniform(0, 3.2):.1f}s"/>'
        )
    # sun, sea and the shimmer path
    sx = 512
    b.append(f'<circle cx="{sx}" cy="{HOR}" r="210" fill="url(#glow)"/>')
    b.append(f'<circle cx="{sx}" cy="{HOR}" r="86" fill="#fff3d2" clip-path="url(#above)"/>')
    b.append(f'<rect y="{HOR}" width="{W}" height="{H - HOR}" fill="url(#sea)"/>')
    for i in range(34):
        t = rng.uniform(0, 1)
        y = HOR + 5 + t * (H - HOR - 22)
        spread = 30 + t * 190
        w = rng.uniform(18, 60 + t * 90)
        x = sx + rng.uniform(-spread, spread) - w / 2
        b.append(
            f'<rect class="st" x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{1.6 + t * 1.8:.1f}" rx="1.5" '
            f'fill="#ffe7b3" opacity="{.75 - t * .35:.2f}" style="animation-delay:-{rng.uniform(0, 4):.1f}s;'
            f'animation-duration:{rng.uniform(2.6, 5.5):.1f}s"/>'
        )
    for x, y, s, d in ((-60, 30, 1.0, 0), (-240, 44, .8, -14), (-420, 20, .7, -30)):
        b.append(
            f'<path class="bird" d="M{x} {y}q{7 * s} {-6 * s} {13 * s} 0q{6 * s} {-6 * s} {13 * s} 0" fill="none" '
            f'stroke="#141018" stroke-width="1.6" stroke-linecap="round" style="animation-delay:{d}s"/>'
        )
    # ship riding in front of the sun
    b.append(
        f'<g transform="translate({sx - 53} {HOR - 72}) scale(.82)"><g>{ship()}'
        '<animateTransform attributeName="transform" type="rotate" values="-2.2 64 92;2.2 64 92;-2.2 64 92" '
        'dur="5.5s" repeatCount="indefinite" calcMode="spline" keySplines=".45 0 .55 1;.45 0 .55 1"/></g></g>'
    )
    b.append(f'<path class="w1" d="{wave_path(W, 180, 5, HOR + 6, 20)}" fill="#3a2438" opacity=".55"/>')
    b.append(f'<path class="w2" d="{wave_path(W, 180, 7, H - 34, 40)}" fill="#0c1020" opacity=".7"/>')
    b.append(f'<path class="w1" d="{wave_path(W, 180, 6, H - 18, 30)}" fill="{BG}"/>')
    b.append(f'<rect width="{W}" height="{H}" fill="url(#shade)"/>')

    # left column: who this is
    pill = "NOW SAILING WITH PLANYS TECHNOLOGIES"
    pw = BANG.width(pill, 14, 1.1) + 54
    b.append(
        f'<rect x="34" y="52" width="{pw:.0f}" height="30" rx="15" fill="#0b0f1d" fill-opacity=".8" stroke="{GOLD}" stroke-opacity=".55"/>'
        + icon("anchor", 46, 58, GOLD, .75)
        + tx(BANG, pill, 14, 72, 72.2, GOLD, ls=1.1)
    )
    b.append(tx(PIRATA, "Ahoy, I'm", 46, 34, 138, FG))
    b.append(tx(PIRATA, ME["name"], 88, 32, 222, "#3a1c05", extra='transform="translate(2.5 3.5)" opacity=".7"'))
    b.append(tx(PIRATA, ME["name"], 88, 32, 222, "url(#gold)"))
    b.append(tx(BANG, ME["epithet"], 25, 36, 262, RED, ls=.8))

    # typed roles: each phrase is revealed by a clip that grows and shrinks
    x0, base, seg = 36, 300, 3.8
    total = seg * len(ME["roles"])
    cur_vals, cur_times = [], []
    for i, role in enumerate(ME["roles"]):
        w = SGB.width(role, 22) + 4
        t0 = i * seg
        kt = [0, t0 / total, (t0 + 1.3) / total, (t0 + 3.1) / total, (t0 + 3.6) / total, 1]
        b.append(
            f'<clipPath id="c{i}"><rect x="{x0}" y="{base - 26}" height="36" width="{w if i == 0 else 0:.0f}">'
            f'<animate attributeName="width" dur="{total}s" repeatCount="indefinite" '
            f'values="0;0;{w:.0f};{w:.0f};0;0" keyTimes="{";".join(f"{k:.4f}" for k in kt)}"/></rect></clipPath>'
            + tx(SGB, role, 22, x0, base, FG, extra=f'clip-path="url(#c{i})"')
        )
        cur_vals += [x0, x0 + w, x0 + w, x0]
        cur_times += [t0 / total, (t0 + 1.3) / total, (t0 + 3.1) / total, (t0 + 3.6) / total]
    cur_vals.append(x0)
    cur_times.append(1)
    b.append(
        f'<rect class="cur" x="{x0}" y="{base - 21}" width="3" height="26" fill="{GOLD}">'
        f'<animate attributeName="x" dur="{total}s" repeatCount="indefinite" '
        f'values="{";".join(f"{v:.0f}" for v in cur_vals)}" keyTimes="{";".join(f"{k:.4f}" for k in cur_times)}"/></rect>'
    )

    lead, rest = "His bounty rises with every commit.", "Recounted daily from live GitHub activity."
    lw = SGB.width(lead, 12.5)
    box = lw + SGM.width(rest, 12.5) + 62
    b.append(
        f'<rect x="34" y="372" width="{box:.0f}" height="38" rx="10" fill="#0b0f1d" fill-opacity=".82" stroke="{BORDER}"/>'
        f'<circle class="pulse" cx="55" cy="391" r="5" fill="{GOLD}"/>'
        + tx(SGB, lead, 12.5, 70, 395.4, GOLD)
        + tx(SGM, rest, 12.5, 76 + lw, 395.4, FG)
    )
    b.append(icon("pin", 36, 424, GOLD, .7) + tx(SGM, "Chennai, Tamil Nadu", 13, 58, 437, FG))

    # right column: the wanted poster
    pw_, ph_ = 244, 404
    outline = jagged(pw_, ph_, rng)
    photo = base64.b64encode((ROOT / "scripts" / "photo.jpg").read_bytes()).decode()
    p = [f'<path d="{outline}" fill="#000" opacity=".35" transform="translate(7 9)"/>']
    p.append(f'<path d="{outline}" fill="url(#parch)"/>')
    for _ in range(14):
        p.append(
            f'<ellipse cx="{rng.uniform(10, pw_ - 10):.0f}" cy="{rng.uniform(10, ph_ - 10):.0f}" rx="{rng.uniform(10, 46):.0f}" '
            f'ry="{rng.uniform(6, 26):.0f}" fill="#7a4a12" opacity="{rng.uniform(.03, .08):.2f}"/>'
        )
    ws = fit(PLAY, "WANTED", 58, pw_ - 40)
    p.append(tx(PLAY, "WANTED", ws, pw_ / 2, 64, INK, "middle"))
    p.append(f'<rect x="18" y="76" width="{pw_ - 36}" height="{(pw_ - 36) * 196 / 204:.0f}" fill="{INK}"/>')
    ph = (pw_ - 42) * 196 / 204
    p.append(
        f'<image x="21" y="79" width="{pw_ - 42}" height="{ph:.0f}" preserveAspectRatio="xMidYMid slice" '
        f'filter="url(#sepia)" href="data:image/jpeg;base64,{photo}"/>'
    )
    yb = 79 + ph
    dw = PLAY.width("DEAD OR ALIVE", 14.5, 1.6) / 2 + 8
    p.append(
        f'<path d="M22 {yb + 21}H{pw_ / 2 - dw:.0f}M{pw_ / 2 + dw:.0f} {yb + 21}H{pw_ - 22}" stroke="{INK}" stroke-width="1.4"/>'
        + tx(PLAY, "DEAD OR ALIVE", 14.5, pw_ / 2, yb + 26, INK, "middle", ls=1.6)
    )
    ns = fit(PLAY, "PRIYANSHU", 34, pw_ - 52, 1)
    p.append(tx(PLAY, "PRIYANSHU", ns, pw_ / 2, yb + 59, INK, "middle", ls=1))
    amount = bounty_of(stats)
    bs = 23
    while berry(PLAY, amount, bs, 0, 0, INK)[1] + PLAY.width(" -", bs) > pw_ - 44:
        bs -= .5
    bsvg, bw = berry(PLAY, amount, bs, (pw_ - PLAY.width(" -", bs)) / 2, yb + 88, INK, "middle")
    p.append(bsvg + tx(PLAY, "-", bs, (pw_ - PLAY.width(" -", bs)) / 2 + bw / 2 + bs * .22, yb + 88, INK))
    p.append(tx(PLAY, "WORLD TECH GOV.", 7.5, 22, ph_ - 16, INKSOFT, ls=1.6))
    p.append(tx(FELL, "bounty updates live", 10, pw_ - 22, ph_ - 16, INKSOFT, "end"))
    # the stamp and the pin
    hw = BANG.width("HIRE ME", 19, 1.2)
    p.append(
        f'<g transform="translate({pw_ - hw - 26} {yb - 62}) rotate(-9)"><g class="pulse">'
        f'<rect x="-8" y="-21" width="{hw + 16:.0f}" height="29" rx="4" fill="{PARCH}" fill-opacity=".5" stroke="{STAMP}" stroke-width="2.2"/>'
        + tx(BANG, "HIRE ME", 19, 0, 1, STAMP, ls=1.2)
        + "</g></g>"
    )
    p.append(f'<circle cx="{pw_ / 2}" cy="13" r="5.5" fill="#6d7686"/><circle cx="{pw_ / 2 - 1.5}" cy="11.5" r="2" fill="#dfe6f2"/>')
    b.append(
        f'<g transform="translate(624 34) rotate(2)"><g>{"".join(p)}'
        f'<animateTransform attributeName="transform" type="rotate" values="-1.1 {pw_ / 2} 13;1.1 {pw_ / 2} 13;-1.1 {pw_ / 2} 13" '
        'dur="7s" repeatCount="indefinite" calcMode="spline" keySplines=".45 0 .55 1;.45 0 .55 1"/></g></g>'
    )
    b.append("</g>")
    label = (
        f"Ahoy, I'm Priyanshu Singh, the Agentic Engineer. Wanted poster with a live bounty of "
        f"{amount:,} berries, recounted daily from GitHub activity."
    )
    return svg(W, H, "".join(b), label, defs, css)


# ------------------------------------------------------------- the ticker
def build_news():
    H = 44
    label = "WORLD ENGINEERING NEWS"
    lw = BANG.width(label, 16, 1.2) + 34
    x, parts = 0.0, []
    for kicker, line in HEADLINES:
        parts.append(tx(SGB, kicker, 12.5, x, 27, GOLD, ls=1))
        x += SGB.width(kicker, 12.5, 1) + 12
        parts.append(tx(SGM, line, 13.5, x, 27.3, FG))
        x += SGM.width(line, 13.5) + 28
        parts.append(f'<path d="M{x:.0f} 22l5 -6 5 6 -5 6z" fill="{RED}"/>')
        x += 38
    dur = x / 52
    body = (
        f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="10" fill="{CARD}" stroke="{BORDER}"/>'
        f'<g clip-path="url(#win)"><g class="run"><g id="t">{"".join(parts)}</g><use href="#t" x="{x:.0f}"/></g></g>'
        f'<path d="M10.5 .5H{lw:.0f}L{lw + 16:.0f} {H / 2}L{lw:.0f} {H - .5}H10.5A10 10 0 0 1 .5 {H - 10.5}V10.5A10 10 0 0 1 10.5 .5Z" fill="{RED}"/>'
        + tx(BANG, label, 16, 16, 28, "#fff", ls=1.2)
    )
    defs = f'<clipPath id="win"><rect x="{lw + 16:.0f}" y="0" width="{W - lw - 26:.0f}" height="{H}"/></clipPath>'
    css = (
        f".run{{animation:run {dur:.0f}s linear infinite}}"
        f"@keyframes run{{from{{transform:translateX({lw + 40:.0f}px)}}to{{transform:translateX({lw + 40 - x:.0f}px)}}}}"
    )
    text = "World Engineering News. " + " ".join(f"{k}: {v}" for k, v in HEADLINES)
    return svg(W, H, body, text, defs, css)


# --------------------------------------------------------- captain's log
def build_captain():
    n, gap = len(FEATS), 14
    tw = (W - 64 - gap * (n - 1)) / n
    b = []
    for i, (num, lab) in enumerate(FEATS):
        x = 32 + i * (tw + gap)
        b.append(
            f'<g class="up" style="animation-delay:-{i * .6:.1f}s">'
            f'<rect x="{x:.1f}" y="100" width="{tw:.1f}" height="104" rx="12" fill="{CARD2}" stroke="{BORDER}"/>'
            + tx(PIRATA, num, 44, x + 18, 148, "url(#gold)")
            + para(SGM, lab, 12, x + 18, 170, tw - 34, MUTED, 1.4)[0]
            + "</g>"
        )
    css = ".up{animation:up 4.8s ease-in-out infinite}@keyframes up{50%{transform:translateY(-4px)}}"
    label = "Captain's Log. " + "; ".join(f"{a} {b_}" for a, b_ in FEATS)
    return card(232, "WANTED POSTER ISSUED", "Captain's Log", "".join(b), label, style=css)


# ------------------------------------------------------------ the voyage
def build_voyage():
    H = 356
    pts = [(118, 282), (338, 214), (566, 286), (786, 208)]
    route = catmull([(40, 312)] + pts + [(868, 196)])
    b = []
    for gx in range(60, W, 70):
        b.append(f'<path d="M{gx} 100V{H - 14}" stroke="{SEA}" stroke-opacity=".05"/>')
    for gy in range(120, H, 56):
        b.append(f'<path d="M14 {gy}H{W - 14}" stroke="{SEA}" stroke-opacity=".05"/>')
    rng = random.Random(7)
    for _ in range(16):
        x, y = rng.uniform(40, W - 60), rng.uniform(110, H - 24)
        b.append(f'<path d="M{x:.0f} {y:.0f}q4 -4 8 0t8 0" fill="none" stroke="{SEA}" stroke-opacity=".22" stroke-width="1.3" stroke-linecap="round"/>')
    b.append(f'<path class="route" d="{route}" fill="none" stroke="{GOLD}" stroke-width="2.2" stroke-dasharray="3 9" stroke-linecap="round"/>')
    for i, ((x, y), (year, island, title, place)) in enumerate(zip(pts, VOYAGE)):
        last = i == len(pts) - 1
        if last:
            b.append(f'<circle class="ring" cx="{x}" cy="{y}" r="16" fill="none" stroke="{RED}" stroke-width="2"/>')
        b.append(
            f'<ellipse cx="{x}" cy="{y + 3}" rx="27" ry="7.5" fill="{PARCH2}"/>'
            f'<path d="M{x - 18} {y + 1}Q{x - 6} {y - 15} {x + 6} {y - 7}Q{x + 16} {y - 9} {x + 19} {y + 1}Z" fill="#3d9a63"/>'
            f'<path d="M{x + 9} {y - 6}q2 -12 -1 -20" fill="none" stroke="#6b4423" stroke-width="2.2" stroke-linecap="round"/>'
            f'<path d="M{x + 8} {y - 26}q-9 -5 -15 2M{x + 8} {y - 26}q9 -6 15 0M{x + 8} {y - 26}q-3 -9 -11 -9M{x + 8} {y - 26}q5 -9 12 -8" '
            'fill="none" stroke="#3d9a63" stroke-width="2.4" stroke-linecap="round"/>'
        )
        ty = y - 44
        b.append(
            tx(BANG, year.upper(), 15, x, ty - 51, GOLD, "middle", ls=1)
            + tx(PIRATA, island, 23, x, ty - 28, RED if last else PARCH, "middle")
            + tx(SGB, title, 12, x, ty - 11, FG, "middle")
            + tx(SGM, place, 11, x, ty + 4, MUTED, "middle")
        )
    b.append(
        f'<g><g transform="translate(-21 -31) scale(.33)">{ship("#f6f2e9", GOLD)}</g>'
        f'<animateMotion dur="18s" repeatCount="indefinite" path="{route}" keyPoints="0;1;1" keyTimes="0;.92;1" calcMode="linear"/></g>'
    )
    # compass rose and the unexplored corner
    cx, cy = 838, 306
    b.append(
        f'<g transform="translate({cx} {cy})"><circle r="27" fill="{CARD2}" stroke="{GOLD}" stroke-opacity=".5"/>'
        f'<path d="M0 -21L4 -4 21 0 4 4 0 21 -4 4 -21 0 -4 -4Z" fill="{PARCH2}" opacity=".35"/>'
        f'<g><path d="M0 -19L4.5 0H-4.5Z" fill="{RED}"/><path d="M0 19L4.5 0H-4.5Z" fill="{PARCH}"/>'
        '<animateTransform attributeName="transform" type="rotate" values="-14;18;-6;10;-14" dur="9s" repeatCount="indefinite"/></g>'
        f'<circle r="2.4" fill="{GOLD}"/></g>'
        + tx(BANG, "N", 12, cx, cy - 32, GOLD, "middle")
    )
    b.append(
        tx(FELL, "here be bugs", 14, 232, 334, MUTED, extra='opacity=".75"')
        + f'<path d="M314 330q7 -12 14 0t14 0t14 0" fill="none" stroke="{SEA}" stroke-opacity=".6" stroke-width="2" stroke-linecap="round"/>'
    )
    css = (
        ".route{animation:mar 1.6s linear infinite}@keyframes mar{to{stroke-dashoffset:-24}}"
        ".ring{animation:ring 2.2s ease-out infinite;transform-box:fill-box;transform-origin:center}"
        "@keyframes ring{from{transform:scale(.5);opacity:1}to{transform:scale(2.3);opacity:0}}"
    )
    label = "The Grand Line, my voyage so far. " + "; ".join(f"{y}, {i}: {t} ({p})" for y, i, t, p in VOYAGE)
    return card(H, "GRAND LINE ENTERED", "The Grand Line", "".join(b), label, style=css, note="education & career")


# ---------------------------------------------------------- bounty board
def build_bounty_title():
    b = tx(BANG, "MOST WANTED · PROJECTS", 15, W - 32, 44, MUTED, "end", ls=1.4)
    svg_ = card(92, "SHOCKWAVES IN THE AI SEAS", "Bounty Board", "", "Bounty Board: most wanted projects")
    return svg_.replace("</svg>", b + "</svg>").replace(f'x2="{W - 32}" y2="62"', f'x2="{W - 32}" y2="62" opacity=".9"')


def build_project(p, seed):
    w, h = 440, 332
    rng = random.Random(seed)
    outline = jagged(w - 8, h - 10, rng, 10, 3.4)
    b = [f'<g transform="translate(2 2)"><path d="{outline}" fill="#000" opacity=".4" transform="translate(5 7)"/>']
    b.append(f'<path d="{outline}" fill="url(#parch)"/>')
    for _ in range(12):
        b.append(
            f'<ellipse cx="{rng.uniform(10, w - 20):.0f}" cy="{rng.uniform(10, h - 20):.0f}" rx="{rng.uniform(14, 60):.0f}" '
            f'ry="{rng.uniform(8, 30):.0f}" fill="#7a4a12" opacity="{rng.uniform(.03, .075):.2f}"/>'
        )
    inner = w - 8 - 48
    b.append(tx(BANG, "WANTED FOR", 12.5, 24, 34, STAMP, ls=1.6))
    b.append(tx(BANG, p["status"], 12.5, w - 32, 34, INKSOFT, "end", ls=1.2))
    ts = fit(PLAY, p["title"], 27, inner)
    b.append(tx(PLAY, p["title"], ts, 24, 68, INK))
    b.append(tx(FELL, p["subtitle"], 16.5, 24, 91, INKSOFT))
    b.append(f'<path d="M24 104H{w - 32}" stroke="{INK}" stroke-opacity=".45" stroke-dasharray="1 6" stroke-width="1.6" stroke-linecap="round"/>')
    text, th = para(SGM, p["text"], 12.2, 24, 127, inner, INKSOFT, 1.48, max_lines=4)
    b.append(text)
    cs, ch = chips(p["stack"], 24, 208, inner, "none", INKSOFT, INK, size=10.8, h=21, padx=9, gap=5)
    b.append(cs)
    b.append(tx(SGB, "BOUNTY", 9, 24, h - 62, INKSOFT, ls=2.4))
    b.append(berry(PLAY, p["bounty"], 25, 24, h - 34, INK)[0])
    sw = BANG.width("VIEW REPO", 15, 1.2)
    b.append(
        f'<g transform="translate({w - 44 - sw:.0f} {h - 40}) rotate(-6)"><g class="stamp">'
        f'<rect x="-9" y="-19" width="{sw + 18:.0f}" height="27" rx="4" fill="none" stroke="{STAMP}" stroke-width="2.2"/>'
        + tx(BANG, "VIEW REPO", 15, 0, 0, STAMP, ls=1.2)
        + "</g></g></g>"
    )
    defs = (
        '<radialGradient id="parch" cx=".5" cy=".45" r=".8"><stop offset="0" stop-color="#eedfbb"/>'
        '<stop offset=".7" stop-color="#dfc99c"/><stop offset="1" stop-color="#bd9d6e"/></radialGradient>'
    )
    css = ".stamp{animation:stp 5s ease-in-out infinite}@keyframes stp{0%,70%,100%{opacity:1}80%{opacity:.35}}"
    label = f"Wanted: {p['title']}, {p['subtitle']}. {p['text']} Built with {', '.join(p['stack'])}. Bounty {p['bounty']} berries."
    return svg(w, h, "".join(b), label, defs, css)


# ----------------------------------------------------------- devil fruits
def fruit_icon(x, y, color, i):
    swirls = "".join(
        f'<path d="M{sx} {sy}a4.2 4.2 0 1 1 4.2 4.2" fill="none" stroke="#000" stroke-opacity=".32" stroke-width="2" stroke-linecap="round"/>'
        for sx, sy in ((-11, -5), (2, -11), (-4, 5), (8, 2), (-14, 8))
    )
    return (
        f'<g transform="translate({x} {y})"><g class="bob" style="animation-delay:-{i * .7:.1f}s">'
        f'<circle r="21" fill="{color}"/><circle cx="-7" cy="-8" r="6" fill="#fff" opacity=".16"/>{swirls}'
        '<path d="M0 -20q-1 -9 6 -13" fill="none" stroke="#5c8a3a" stroke-width="3.2" stroke-linecap="round"/>'
        '<path d="M6 -33q9 -3 12 4q-8 3 -12 -4z" fill="#5c8a3a"/></g></g>'
    )


def build_fruits():
    gap, x0, y0 = 14, 28, 100
    cw = (W - 2 * x0 - gap) / 2
    cards, heights = [], []
    for i, (name, kind, color, skills) in enumerate(FRUITS):
        cs, ch = chips(skills, 20, 86, cw - 40, color + "24", color + "88", FG)
        cards.append((name, kind, color, cs, ch))
        heights.append(86 + ch + 20)
    rows = [max(heights[0], heights[1]), max(heights[2], heights[3])]
    b = []
    for i, (name, kind, color, cs, ch) in enumerate(cards):
        r, c = divmod(i, 2)
        x = x0 + c * (cw + gap)
        y = y0 + (rows[0] + gap if r else 0)
        b.append(
            f'<g transform="translate({x:.0f} {y:.0f})">'
            f'<rect width="{cw:.0f}" height="{rows[r]:.0f}" rx="13" fill="{CARD2}" stroke="{color}" stroke-opacity=".45"/>'
            f'<rect width="{cw:.0f}" height="4" y="0" rx="2" fill="{color}" opacity=".0"/>'
            + fruit_icon(46, 50, color, i)
            + tx(BANG, name, 24, 84, 46, color, ls=.8)
            + tx(FELL, kind, 15, 84, 67, MUTED)
            + cs
            + "</g>"
        )
    y = y0 + rows[0] + rows[1] + gap + 30
    b.append(tx(BANG, "THE FUNDAMENTALS", 13.5, 32, y, RED, ls=1.6))
    b.append(f'<path d="M168 {y - 5}H{W - 32}" stroke="{BORDER}" stroke-width="1.2"/>')
    colw = (W - 64 - 3 * 18) / 4
    maxh = 0
    for i, (name, items) in enumerate(FUNDAMENTALS):
        x = 32 + i * (colw + 18)
        b.append(tx(PIRATA, name, 21, x, y + 34, "url(#gold)"))
        t, th = para(SGM, "  ·  ".join(items), 12, x, y + 55, colw, MUTED, 1.55)
        b.append(t)
        maxh = max(maxh, th)
    H = int(y + 55 + maxh + 8)
    css = ".bob{animation:bob 4.2s ease-in-out infinite}@keyframes bob{50%{transform:translateY(-4px) rotate(4deg)}}"
    label = "Devil Fruits, my skills. " + " ".join(f"{n} ({k}): {', '.join(s)}." for n, k, _, s in FRUITS)
    label += " " + " ".join(f"{n}: {', '.join(s)}." for n, s in FUNDAMENTALS)
    return card(H, "UNPRECEDENTED", "Devil Fruits", "".join(b), label, style=css, note="one engineer, four fruits")


# ---------------------------------------------------------- treasure chest
def build_treasure():
    gap, cols = 14, 3
    cw = (W - 64 - gap * (cols - 1)) / cols
    ch = 70
    b = []
    for i, (title, by, kind) in enumerate(TREASURE):
        r, c = divmod(i, cols)
        x, y = 32 + c * (cw + gap), 100 + r * (ch + gap)
        ts = fit(SGB, title, 13.2, cw - 76)
        b.append(
            f'<rect x="{x:.1f}" y="{y}" width="{cw:.1f}" height="{ch}" rx="12" fill="{CARD2}" stroke="{BORDER}"/>'
            f'<g transform="translate({x + 34:.1f} {y + ch / 2})"><g class="coin" style="animation-delay:-{i * .9:.1f}s">'
            f'<circle r="18" fill="url(#gold)" stroke="#8a510f" stroke-width="1.5"/>'
            '<circle r="13" fill="none" stroke="#8a510f" stroke-opacity=".55" stroke-width="1.2"/>'
            '<path d="M0 -8.5L2.5 -2.7 8.6 -2.4 3.8 1.5 5.4 7.5 0 4.1 -5.4 7.5 -3.8 1.5 -8.6 -2.4 -2.5 -2.7Z" fill="#8a510f"/></g></g>'
            + tx(BANG, kind.upper(), 10.5, x + 64, y + 22, RED, ls=1.3)
            + tx(SGB, title, ts, x + 64, y + 40, FG)
            + tx(SGM, by, 11.2, x + 64, y + 56, MUTED)
        )
    H = 100 + 2 * ch + gap + 28
    css = (
        ".coin{animation:coin 5s ease-in-out infinite}"
        "@keyframes coin{0%,60%,100%{transform:scaleX(1)}75%{transform:scaleX(.08)}90%{transform:scaleX(1)}}"
    )
    label = "Treasure Chest: " + "; ".join(f"{t} ({b_}, {k})" for t, b_, k in TREASURE)
    return card(H, "TREASURE HAUL", "Treasure Chest", "".join(b), label, style=css, note="certifications & leadership")


# --------------------------------------------------------------- ship's log
def build_shiplog(s):
    tiles = [
        (s["contributions"], "Contributions, all time"),
        (s["commits"], "Commits"),
        (s["last_year"], "In the last 12 months"),
        (s["repos"], "Public repositories"),
        (s["prs"], "Pull requests"),
        (len(s["languages"]), "Languages sailed"),
    ]
    gap, tw, th = 12, 160, 76
    b = []
    for i, (num, lab) in enumerate(tiles):
        r, c = divmod(i, 3)
        x, y = 32 + c * (tw + gap), 100 + r * (th + gap)
        b.append(
            f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="12" fill="{CARD2}" stroke="{BORDER}"/>'
            + tx(PIRATA, f"{num:,}", 34, x + 16, y + 40, "url(#gold)")
            + tx(SGM, lab, 10.8, x + 16, y + 60, MUTED)
        )
    # cargo hold: share of code by language
    px = 32 + 3 * tw + 3 * gap + 8
    pw = W - 32 - px
    langs = s["languages"][:6]
    other = sum(l["size"] for l in s["languages"][6:])
    if other:
        langs = langs + [{"name": "Other", "color": "#8b949e", "size": other}]
    total = sum(l["size"] for l in langs) or 1
    b.append(tx(BANG, "CARGO HOLD · LANGUAGES", 13, px, 116, RED, ls=1.4))
    b.append(f'<clipPath id="bar"><rect x="{px}" y="128" width="{pw}" height="14" rx="7"/></clipPath><g clip-path="url(#bar)">')
    x = px
    for l in langs:
        w = pw * l["size"] / total
        b.append(f'<rect x="{x:.1f}" y="128" width="{max(w - 1.5, 1):.1f}" height="14" fill="{l["color"]}"/>')
        x += w
    b.append(f'<rect class="glint" x="{px - 60}" y="128" width="46" height="14" fill="#fff" opacity=".28" transform="skewX(-20)"/></g>')
    for i, l in enumerate(langs):
        r, c = divmod(i, 2)
        lx, ly = px + c * (pw / 2), 166 + r * 22
        b.append(
            f'<circle cx="{lx + 5:.0f}" cy="{ly - 4}" r="5" fill="{l["color"]}"/>'
            + tx(SGB, l["name"], 12, lx + 17, ly, FG)
            + tx(SGM, f'{100 * l["size"] / total:.1f}%', 11.5, lx + 22 + SGB.width(l["name"], 12), ly, MUTED)
        )
    H = 100 + 2 * th + gap + 28
    css = f".glint{{animation:gl 5s ease-in-out infinite}}@keyframes gl{{0%,55%{{transform:translateX(0) skewX(-20deg)}}100%{{transform:translateX({pw + 160}px) skewX(-20deg)}}}}"
    label = "Ship's Log, live from GitHub. " + "; ".join(f"{lab}: {num:,}" for num, lab in tiles)
    label += ". Languages: " + ", ".join(f"{l['name']} {100 * l['size'] / total:.0f}%" for l in langs)
    return card(H, "LIVE FROM GITHUB", "Ship's Log", "".join(b), label, style=css, note="recounted every day")


# --------------------------------------------------------------- sea chart
def build_chart(s):
    weeks = s["weeks"][-53:]
    cell, gap = 12.6, 3
    step = cell + gap
    gx = (W - len(weeks) * step + gap) / 2
    gy = 136
    peak = max((d[1] for w in weeks for d in w), default=0) or 1
    colors = ["#141d31", "#17425c", "#1989ab", "#f0a63a", "#ffe27a"]

    def level(n):
        return 0 if n == 0 else min(4, 1 + int(3.999 * (n - 1) / max(peak - 1, 1)))

    b, month = [], None
    for i, wk in enumerate(weeks):
        first = dt.date.fromisoformat(wk[0][0])
        if first.month != month and first.day <= 7 and i < len(weeks) - 2:
            month = first.month
            b.append(tx(SGM, first.strftime("%b"), 10.5, gx + i * step, gy - 9, MUTED))
        rects = ""
        for day, n in wk:
            wd = (dt.date.fromisoformat(day).weekday() + 1) % 7
            rects += f'<rect x="{gx + i * step:.1f}" y="{gy + wd * step:.1f}" width="{cell}" height="{cell}" rx="3" fill="{colors[level(n)]}"/>'
        b.append(f'<g class="col" style="animation-delay:{i * .07:.2f}s">{rects}</g>')
    gh = 7 * step
    # the ship works its way across the chart
    b.append(
        f'<g class="sail"><g transform="translate({gx - 30:.0f} {gy + gh / 2 - 24:.0f}) scale(.36)">{ship("#f6f2e9", GOLD)}</g></g>'
    )
    ly = gy + gh + 22
    b.append(tx(SGM, "Calm seas", 11, 32, ly, MUTED))
    lx = 32 + SGM.width("Calm seas", 11) + 10
    for i, c in enumerate(colors):
        b.append(f'<rect x="{lx + i * 17:.0f}" y="{ly - 10.5}" width="12.6" height="12.6" rx="3" fill="{c}"/>')
    b.append(tx(SGM, "Gold rush", 11, lx + 5 * 17 + 6, ly, MUTED))
    b.append(tx(SGB, f'{s["last_year"]:,} contributions charted in the last 12 months', 12, W - 32, ly, FG, "end"))
    H = int(ly + 26)
    css = (
        ".col{animation:rip 7s ease-in-out infinite}@keyframes rip{0%,12%,100%{opacity:1}6%{opacity:.45}}"
        f".sail{{animation:sail 26s linear infinite}}@keyframes sail{{0%{{transform:translateX(0);opacity:0}}4%,94%{{opacity:.95}}100%{{transform:translateX({len(weeks) * step + 20:.0f}px);opacity:0}}}}"
    )
    label = f"Sea chart of GitHub contributions: {s['last_year']:,} in the last 12 months."
    return card(H, "EVERY SQUARE IS A DAY AT SEA", "Sea Chart", "".join(b), label, style=css, note="brighter = more commits")


# ---------------------------------------------------------- den den mushi
def build_contact():
    H = 212
    b = []
    line1 = "Send a message in a bottle"
    b.append(tx(PIRATA, line1, 30, 32, 124, FG))
    t, _ = para(
        SGM,
        "Open to Software Engineer, Full-Stack and AI Engineer roles. I usually reply within 24 hours.",
        13.5, 32, 150, 660, MUTED, 1.5,
    )
    b.append(t)
    # a corked bottle bobbing on the swell
    b.append(
        f'<g transform="translate(786 118)"><g class="bob"><g transform="rotate(-24)">'
        f'<rect x="-38" y="-16" width="62" height="32" rx="14" fill="{SEA}" fill-opacity=".22" stroke="{SEA}" stroke-width="2"/>'
        f'<rect x="22" y="-8" width="20" height="16" rx="3" fill="{SEA}" fill-opacity=".22" stroke="{SEA}" stroke-width="2"/>'
        f'<rect x="41" y="-6" width="9" height="12" rx="2" fill="#a9743f"/>'
        f'<rect x="-26" y="-8" width="36" height="16" rx="2" fill="{PARCH}"/>'
        f'<path d="M-20 -3H4M-20 2H-2" stroke="{INKSOFT}" stroke-width="1.6" stroke-linecap="round"/>'
        f'<path d="M-30 -10q10 -4 22 -3" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="2" stroke-linecap="round"/>'
        "</g></g></g>"
    )
    b.append(f'<g clip-path="url(#cc)"><path class="w1" d="{wave_path(W, 160, 6, H - 34, 40)}" fill="{SEA}" opacity=".16"/>')
    b.append(f'<path class="w2" d="{wave_path(W, 160, 5, H - 22, 30)}" fill="{SEA}" opacity=".22"/></g>')
    defs = f'<clipPath id="cc"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="15"/></clipPath>'
    css = (
        ".bob{animation:bb 4.5s ease-in-out infinite}@keyframes bb{50%{transform:translateY(-7px) rotate(5deg)}}"
        ".w1{animation:wv 8s linear infinite}.w2{animation:wv 12s linear infinite reverse}@keyframes wv{to{transform:translateX(-160px)}}"
    )
    label = "Den Den Mushi: send a message in a bottle. Open to Software Engineer, Full-Stack and AI Engineer roles."
    return card(H, "NUMBER LEAKED", "Den Den Mushi", "".join(b), label, defs, css, note="contact")


def build_button(text, ic, primary=False):
    h, size = 48, 15.5
    tw = SGB.width(text, size)
    w = math.ceil(tw + 74)
    if primary:
        bg = f'<rect x="1" y="1" width="{w - 2}" height="{h - 6}" rx="12" fill="url(#gold)"/>'
        bg = f'<rect x="1" y="5" width="{w - 2}" height="{h - 6}" rx="12" fill="#a8650a"/>' + bg
        color = hsl(222, 52, 8)
    else:
        bg = f'<rect x="1" y="1" width="{w - 2}" height="{h - 6}" rx="12" fill="{CARD2}" stroke="{hsl(220, 30, 30)}"/>'
        color = FG
    body = bg + icon(ic, 20, 11, color, .9) + tx(SGB, text, size, 52, 27.4, color)
    return svg(w, h, body, text)


# ------------------------------------------------------------------ footer
def build_footer():
    H = 190
    rng = random.Random(11)
    b = [f'<g clip-path="url(#fr)"><rect width="{W}" height="{H}" fill="url(#night)"/>']
    for _ in range(40):
        b.append(
            f'<circle class="tw" cx="{rng.uniform(0, W):.0f}" cy="{rng.uniform(4, 110):.0f}" r="{rng.choice([.6, .9, 1.2])}" fill="#fff" '
            f'opacity="{rng.uniform(.3, .85):.2f}" style="animation-delay:-{rng.uniform(0, 3):.1f}s"/>'
        )
    b.append(tx(FELL, "“The treasure is real — it’s in the commits.”", 27, W / 2, 74, PARCH, "middle"))
    b.append(tx(PIRATA, "— Captain Priyanshu", 22, W / 2, 110, "url(#gold)", "middle"))
    b.append(
        f'<g class="drift"><g transform="translate(0 {H - 92}) scale(.5)">{ship("#05070f", GOLD)}</g></g>'
    )
    b.append(f'<path class="w2" d="{wave_path(W, 180, 7, H - 44, 50)}" fill="#12213f" opacity=".85"/>')
    b.append(f'<path class="w1" d="{wave_path(W, 180, 6, H - 28, 40)}" fill="#0c1730"/>')
    b.append(f'<path class="w3" d="{wave_path(W, 180, 5, H - 13, 30)}" fill="{BG}"/></g>')
    defs = (
        f'<clipPath id="fr"><rect width="{W}" height="{H}" rx="18"/></clipPath>'
        '<linearGradient id="night" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#070b17"/>'
        '<stop offset=".7" stop-color="#1c1a36"/><stop offset="1" stop-color="#3a2140"/></linearGradient>'
    )
    css = (
        ".tw{animation:tw 3s ease-in-out infinite}@keyframes tw{50%{opacity:.12}}"
        ".w1{animation:wv 9s linear infinite}.w2{animation:wv 15s linear infinite reverse}.w3{animation:wv 6s linear infinite}"
        "@keyframes wv{to{transform:translateX(-180px)}}"
        ".drift{animation:dr 60s linear infinite}@keyframes dr{from{transform:translateX(-80px)}to{transform:translateX(940px)}}"
    )
    return svg(W, H, "".join(b), "The treasure is real: it's in the commits. Captain Priyanshu.", defs, css)


# -------------------------------------------------------------------- main
def main():
    stats = load_stats()
    OUT.mkdir(exist_ok=True)
    files = {
        "hero": build_hero(stats),
        "news": build_news(),
        "captain": build_captain(),
        "voyage": build_voyage(),
        "bounties": build_bounty_title(),
        "fruits": build_fruits(),
        "treasure": build_treasure(),
        "ships-log": build_shiplog(stats),
        "sea-chart": build_chart(stats),
        "contact": build_contact(),
        "btn-portfolio": build_button("Start the voyage", "compass", True),
        "btn-resume": build_button("Resume", "download"),
        "btn-linkedin": build_button("LinkedIn", "link"),
        "btn-email": build_button("Email", "mail"),
        "footer": build_footer(),
    }
    for i, p in enumerate(PROJECTS):
        files[p["file"]] = build_project(p, 40 + i)
    for name, content in files.items():
        (OUT / f"{name}.svg").write_text(content + "\n", encoding="utf-8", newline="\n")
        print(f"{name}.svg  {len(content) / 1024:.0f} KB")
    print(f"bounty: {bounty_of(stats):,}")


if __name__ == "__main__":
    main()
