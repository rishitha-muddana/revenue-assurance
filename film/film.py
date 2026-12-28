"""Revenue Assurance, explained for someone who has never heard of it. Made with Cinetic Studio (github.com/Leonxlnx/cinetic).
CINETIC=/path/to/cinetic/skills/cinetic-studio/scripts python film/film.py still SECONDS...
The narration sets the timing. Every number comes from the project's own saved data."""
import json, math, os, sys
from functools import lru_cache
from pathlib import Path
import cv2, numpy as np, skia as sk
sys.path.insert(0, os.environ.get("CINETIC", "cinetic/skills/cinetic-studio/scripts"))
import lettering as lt, stage as st

ROOT = Path(__file__).resolve().parent.parent
FONT = {k: str(ROOT / f"film/fonts/{v}.ttf") for k, v in dict(d="Display", b="Body", s="Bold", m="Mono", n="MonoBold").items()}
S = json.load(open(ROOT / "film/voice/marks.json"))
W, H, FPS = 1920, 1080, 60
A = lambda k: S[k][0]
Z = lambda k: S[k][1]
END = Z("i2") + .3
SECONDS = math.ceil(END + 2.1)
MINT, DEEP, SOFT, PAPER, RED, AMB, VIO, GREEN, LINE = 0xC6EADD, 0x0B302A, 0x3F645C, 0xFFFFFF, 0xDE3F34, 0xF2A100, 0x7253E8, 0x128A68, 0xDCE9E4
COLOR = {"missing": RED, "duplicate": AMB, "incorrect_price": VIO}

GLOW = {"missing": 0xFF5F52, "duplicate": 0xFFB31F, "incorrect_price": 0xB3A0FF}  # Brighter on the dark screen.
summary = json.load(open(ROOT / "demo_data/summary.json")); field = json.load(open(ROOT / "site/requests.json"))
bench = {(b["scope"], b["approach"]): b for b in json.load(open(ROOT / "demo_data/benchmarks.json"))["summary"]}
follow, total = summary["snapshots"]["followup"], summary["recovery_totals"]
N = summary["population"]["source_events"]; COUNT = dict(missing=follow["missing_count"], duplicate=follow["duplicate_occurrences"], incorrect_price=follow["pricing_exceptions"])
FULL, FIX = bench["repair_only", "full"], bench["repair_only", "targeted"]; TIMES = FULL["median_seconds"] / FIX["median_seconds"]
# The narration says these out loud, so stop if the data ever changes.
assert (N, sum(COUNT.values()), total["recovery_actions"]) == (100_000, 275, 275) and 9 < TIMES < 10
assert total["expected_charge_usd"] == total["corrected_charge_usd"] and summary["verification"]["event_differences"] == 0
WHOLE = [bench["end_to_end", k]["median_seconds"] for k in ("full", "targeted")]; assert all(2.4 < w < 2.6 for w in WHOLE)
SUM = f"${float(total['corrected_charge_usd']):,.6f}"
act = next(a for a in json.load(open(ROOT / "demo_data/actions.json")) if a["anomaly_types"] == "duplicate")

def rgba(c, a=1.0): return sk.Color((c >> 16) & 255, (c >> 8) & 255, c & 255, max(0, min(255, round(a * 255))))
def paint(c, a=1.0): return sk.Paint(Color=rgba(c, a), AntiAlias=True)
def pen(c, w, a=1.0): return sk.Paint(Color=rgba(c, a), AntiAlias=True, Style=sk.Paint.kStroke_Style, StrokeWidth=w, StrokeCap=sk.Paint.kRound_Cap, StrokeJoin=sk.Paint.kRound_Join)
def blend(p, q, k): return sum(round(st.mix((p >> s) & 255, (q >> s) & 255, max(0, min(1, k)))) << s for s in (16, 8, 0))
@lru_cache(8192)
def line(f, s): return lt.shape(FONT[f], s, tracking=-0.01 if f == "d" else 0)
def wide(s, size, f="b"): return line(f, s).width(size) if s.strip() else 0
def text(cv, s, x, y, size, c=DEEP, a=1.0, f="b", align=0.0):
    if a > .004 and s.strip(): cv.drawPath(line(f, s).place(size, x, y, align=align).path, paint(c, a))
def rect(cv, x, y, w, h, c, a=1.0, r=14.0):
    if a > .004 and w > 0 and h > 0: cv.drawRoundRect(sk.Rect.MakeXYWH(x, y, w, h), r, r, paint(c, a))
def frame(cv, x, y, w, h, c, s, a=1.0, r=14.0, dash=0):
    if a > .004:
        p = pen(c, s, a)
        if dash: p.setPathEffect(sk.DashPathEffect.Make([dash, dash], 0))
        cv.drawRoundRect(sk.Rect.MakeXYWH(x, y, w, h), r, r, p)
def inn(t, a, d=.4): return st.arrive(t, a, a + d) if t >= a else 0
def out(t, b, d=.25): return 1 - st.phase(t, b - d, b)
def during(t, a, b, i=.35, o=.22): return min(inn(t, a, i), out(t, b, o)) if a <= t < b else 0
def pop(t, a, d=.4): return st.settle(t, a, a + d) if t >= a else 0
def title(cv, t, a, b, s, y=128, size=78, c=DEEP):
    k = during(t, a, b)
    if k: text(cv, s, W / 2, y + (1 - inn(t, a)) * 22, size, c, k, "d", .5)
def tick(cv, x, y, r, c, k=1.0, a=1.0, fg=PAPER):
    if k <= 0: return
    cv.drawCircle(x, y, r * min(1.08, k), paint(c, a)); p = sk.Path(); p.moveTo(x - r * .42, y + r * .04); p.lineTo(x - r * .1, y + r * .36); p.lineTo(x + r * .46, y - r * .3); cv.drawPath(p, pen(fg, r * .2, a * min(1, k)))
def cross(cv, x, y, r, c, k=1.0, a=1.0):
    if k <= 0: return
    cv.drawCircle(x, y, r * min(1.08, k), paint(c, a)); q = r * .34
    for s in (1, -1): cv.drawLine(x - q, y - q * s, x + q, y + q * s, pen(PAPER, r * .2, a * min(1, k)))
def lens(cv, x, y, r, c, a=1.0, w=7): cv.drawCircle(x, y, r, pen(c, w, a)); cv.drawLine(x + r * .74, y + r * .74, x + r * 1.6, y + r * 1.6, pen(c, w, a))
def sheet(cv, x, y, w, h, a=1.0, teeth=18):
    """A paper bill with a torn bottom edge."""
    if a <= .004: return
    n = max(2, round(w / (teeth * 1.6))); s = w / n; p = sk.Path(); p.moveTo(x, y); p.lineTo(x + w, y); p.lineTo(x + w, y + h)
    for i in range(n): p.lineTo(x + w - s * (i + .5), y + h + teeth * .7); p.lineTo(x + w - s * (i + 1), y + h)
    p.close(); cv.save(); cv.translate(0, 9); cv.drawPath(p, paint(DEEP, .13 * a)); cv.restore(); cv.drawPath(p, paint(PAPER, a))
def wire(cv, x0, y0, x1, y1, c, k=1.0, a=1.0, w=8):
    """A line from a search to its line on the bill, drawn from left to right."""
    if k <= 0 or a <= 0: return
    p = sk.Path(); m = (x0 + x1) / 2; p.moveTo(x0, y0); p.cubicTo(m, y0, m, y1, x1, y1)
    if k < 1: q = sk.Path(); meas = sk.PathMeasure(p, False); meas.getSegment(0, meas.getLength() * k, q, True); p = q
    cv.drawPath(p, pen(c, w, a)); cv.drawCircle(x0, y0, w * 1.15, paint(c, a))
    if k >= 1: cv.drawCircle(x1, y1, w * 1.15, paint(c, a))

STEPS = [("The problem", A("b1"), A("e1")), ("The check", A("e1"), A("f1")), ("The test", A("f1"), A("g3")), ("The result", A("g3"), END)]
def steps(cv, t):
    a = min(inn(t, A("b1") + .1), out(t, END, .3))
    if a <= 0: return
    dark = darkness(t); w, g = 400, 26; x0 = (W - 4 * w - 3 * g) / 2
    for n, (s, b, e) in enumerate(STEPS):
        x, y = x0 + n * (w + g), 1002 + (1 - a) * 80; p = st.phase(t, b, e); on = p > 0
        rect(cv, x, y, w, 8, blend(0x9CCFBE, 0x23554B, dark), a, 4); rect(cv, x, y, w * p, 8, blend(DEEP, 0x7FE0BF, dark), a, 4)
        text(cv, s, x, y + 48, 32, blend(DEEP if on else SOFT, 0xFFFFFF if on else 0x8DB8AC, dark), a, "s")

SEARCH = ["flights to Rome", "rain tomorrow", "pasta recipe", "train times"]; COST = "$0.005"
LX, LW, RX, RW, TOP, STEP, RH = 170, 610, 1140, 610, 268, 126, 100
mid = lambda n: TOP + n * STEP + RH / 2
def chip(cv, n, a=1.0, typed=1.0, c=DEEP, x=LX, mark=None, k=0.0):
    if a <= .004: return
    y = TOP + n * STEP; rect(cv, x, y, LW, RH, PAPER, a, 50)
    if mark: frame(cv, x + 3, y + 3, LW - 6, RH - 6, mark, 6, a * min(1, k), 47)
    lens(cv, x + 56, y + 45, 17, c, a, 6); s = SEARCH[n]; text(cv, s[:round(len(s) * typed)], x + 104, y + 65, 44, DEEP, a, "s")
def bill(cv, a=1.0, x=RX): sheet(cv, x - 40, 186, RW + 80, 716, a); text(cv, "The bill", x + 14, 242, 40, DEEP, a, "d")
def searches(cv, a=1.0): text(cv, "Searches", LX + 40, 242, 40, DEEP, a, "d")
def row(cv, n, name="Search", a=1.0, c=DEEP, tint=0, price=COST, tc=AMB, dy=0):
    if a <= .004: return
    y = TOP + n * STEP + dy; rect(cv, RX - 16, y + 4, RW + 32, RH - 8, blend(0xF1F7F5, tc, tint), a, 14)
    text(cv, name, RX + 14, y + 64, 42, c, a, "s"); text(cv, price, RX + RW - 10, y + 63, 40, c, a, "n", 1.0)
def totals(cv, a=1.0, left="Should be"):
    if a > .004: text(cv, "Total", RX + 14, 858, 44, DEEP, a, "s"); text(cv, "$0.020", RX + RW - 10, 858, 48, DEEP, a, "n", 1.0); rect(cv, RX - 16, 796, RW + 32, 4, DEEP, a * .8, 2)

def opening(cv, t):
    e = A("b1") - .05
    if t >= e: return
    g = out(t, e, .22); k = pop(t, .0, .5)
    text(cv, "Revenue", 130, 392 + (1 - k) * 60, 168, DEEP, min(1, k) * g, "d"); text(cv, "Assurance", 130, 560 + (1 - k) * 60, 168, DEEP, min(1, k) * g, "d")
    q = inn(t, A("a1") + 1.05); text(cv, "finds billing mistakes", 136, 672 + (1 - q) * 20, 66, SOFT, q * g, "s")
    q = inn(t, A("a2") + .1); text(cv, "and fixes only what’s wrong.", 136, 756 + (1 - q) * 20, 66, GREEN, q * g, "s")
    names = ["train times", "city map", "flights to Rome", "movie tonight", "rain tomorrow", "bus 22", "pasta recipe", "pasta recipe", "news today", "song lyrics", "nearest bank"]
    roll = st.arrive(t, -.1, 1.1); x, w, h = 1130, 620, 84; y0 = st.mix(-900, 74, roll); cv.save(); cv.translate(0, 0); sheet(cv, x - 34, y0 - 60, w + 68, 11 * h + 76, g)
    f0 = A("a2") + .55; bad = {2: (RED, A("a1") + .75, "missing"), 7: (AMB, A("a1") + 1.05, "twice"), 9: (VIO, A("a1") + 1.35, "wrong price")}
    gone = st.travel(t, f0 + .28, f0 + .75) # the copy leaves and the rows under it close up
    for n, s in enumerate(names):
        y = y0 + n * h - (gone * h if n > 7 else 0); c, at, tag = bad.get(n, (DEEP, 99, "")); m = inn(t, at, .3); fx = pop(t, f0 + [.0, .28, .56][list(bad).index(n)], .4) if n in bad else 0; col = blend(c, GREEN, fx)
        if n == 7 and gone: rect(cv, x - 14, y + 5, w + 28, (h - 10) * (1 - gone), AMB, g * (1 - gone), 12); 
        elif n in bad and n != 2: rect(cv, x - 14, y + 5, w + 28, h - 10, col, m * g, 12)
        if n == 2:
            rect(cv, x - 14, y + 5, w + 28, h - 10, GREEN, min(1, fx) * g, 12); frame(cv, x - 10, y + 9, w + 20, h - 18, RED, 5, m * g * (1 - min(1, fx)), 12, 14)
            text(cv, s, x + 12, y + 56, 39, PAPER, min(1, fx) * g, "s"); text(cv, COST, x + w - 10, y + 55, 37, PAPER, min(1, fx) * g, "n", 1.0); text(cv, "missing", x + w / 2, y + 55, 38, RED, m * g * (1 - min(1, fx)), "s", .5)
        else:
            fade = 1 - st.phase(gone, 0, .5) if n == 7 else 1; c1 = blend(DEEP, PAPER, m) if n == 9 else DEEP; text(cv, s, x + 12, y + 56, 39, c1, g * fade, "s")
            if n == 9:
                text(cv, "$0.015", x + w - 10, y + 55, 37, c1, g * (1 - min(1, fx)), "n", 1.0); text(cv, COST, x + w - 10, y + 55, 37, c1, g * min(1, fx), "n", 1.0)
            else: text(cv, COST, x + w - 10, y + 55, 37, c1, g * fade, "n", 1.0)
            if n in bad and m: text(cv, tag, x + w - 190, y + 55, 33, c1, g * m * (1 - min(1, fx)) * fade, "s", 1.0)
    cv.restore()

def charge(cv, t):
    """One search, one line on the bill."""
    a, e = A("b1") - .05, A("c1") - .02
    if not a <= t < e: return
    g = out(t, e, .2); title(cv, t, a, A("b2") - .05, "A company charges for every search."); title(cv, t, A("b2") - .05, e, "One search, one line on the bill.")
    bill(cv, inn(t, a + .15) * g); searches(cv, inn(t, a + .15) * g); starts = [a + .2, A("b2") + .75, A("b2") + .93, A("b2") + 1.11]
    for n, s in enumerate(starts):
        if t < s: continue
        chip(cv, n, inn(t, s, .3) * g, st.phase(t, s + .15, s + (1.25 if n == 0 else .4))); w = A("b2") + .05 if n == 0 else s + .22; d = .32 if n == 0 else .22
        wire(cv, LX + LW + 18, mid(n), RX - 34, mid(n), GREEN, st.travel(t, w, w + d), g); k = inn(t, w + d - .03, .28); row(cv, n, a=k * g, tint=.35 * (1 - st.phase(t, w + d + .1, w + d + .7)), tc=GREEN, dy=(k - 1) * 18)
    totals(cv, inn(t, A("b2") + 1.45) * g)

def three(cv, t):
    a, e = A("c1") - .04, A("d1") - .06
    if not a <= t < e: return
    g = out(t, e, .2); title(cv, t, a, e, "Three things go wrong.")
    for n, (key, big, small, c) in enumerate((("c1", "Missing", "Never billed", RED), ("c2", "Counted twice", "Billed two times", AMB), ("c3", "Wrong price", "Should be $0.005", VIO))):
        if t < A(key) - .04: continue
        k = pop(t, A(key) - .04, .42); x, w = 120 + n * 573, 534; y = 232 + (1 - k) * 130; o = min(1, k * 1.4) * g; rect(cv, x, y, w, 660, PAPER, o, 34)
        rect(cv, x + 40, y + 48, w - 80, 86, 0xF1F7F5, o, 43); lens(cv, x + 86, y + 86, 14, DEEP, o, 5); text(cv, ["flights to Rome", "pasta recipe", "train times"][n], x + 124, y + 104, 38, DEEP, o, "s")
        d = inn(t, A(key) + .28, .3); cv.drawLine(x + w / 2, y + 148, x + w / 2, y + 148 + 52 * d, pen(c, 7, o))
        if n == 0: frame(cv, x + 43, y + 219, w - 86, 100, c, 6, o * d, 16, 16); text(cv, "no line", x + w / 2, y + 283, 40, c, o * d, "s", .5)
        for m in range(2 if n == 1 else 1) if n else ():
            dd = inn(t, A(key) + .28 + m * .16, .28); yy = y + 216 + m * 122 - (1 - dd) * 30; rect(cv, x + 40, yy, w - 80, 106, c, o * dd, 16); fg = DEEP if n == 1 else PAPER; text(cv, "Search", x + 68, yy + 68, 40, fg, o * dd, "s"); text(cv, "$0.015" if n == 2 else COST, x + w - 66, yy + 67, 40, fg, o * dd, "n", 1.0)
        text(cv, big, x + 40, y + 548, 68, c if c != AMB else 0xB87500, o, "d"); text(cv, small, x + 42, y + 606, 38, SOFT, o, "s")

def tangle(cv, t):
    """The totals match, but two searches are billed wrong."""
    a, e = A("d1") - .08, A("e1") - .05
    if not a <= t < e: return
    b, c = A("d2") - .05, A("d3") - .05; g = 1 if t < e - .01 else 0
    title(cv, t, a, b, "4 searches. 4 lines. Same total."); title(cv, t, b, c, "But one is missing."); title(cv, t, c, e + .3, "And one is there twice.")
    k = inn(t, a, .3); bill(cv, k); searches(cv, k); m, tw = inn(t, b + .55, .3), inn(t, c + .5, .3); same = st.travel(t, b + .1, b + .6)
    for n in range(4): chip(cv, n, k, mark=[None, RED, AMB, None][n], k=[0, m, tw, 0][n])
    named = inn(t, b + .3, .35)
    for n, s in enumerate(("flights to Rome", "pasta recipe", "pasta recipe", "train times")):
        hot = tw if n in (1, 2) else 0; cc = DEEP; nn = inn(t, (c + .35) if n in (1, 2) else b + .3, .3); row(cv, n, "Search", k * (1 - nn), DEEP); row(cv, n, s, k * nn, cc, hot, tc=AMB)
    totals(cv, k); text(cv, "Should be", LX + 40, 858, 44, DEEP, k, "s"); text(cv, "$0.020", LX + LW - 30, 858, 48, DEEP, k, "n", 1.0)
    q = pop(t, A("d1") + 1.75, .45) * (1 - st.phase(t, b - .1, b + .15)); tick(cv, (LX + LW + RX) / 2, 540, 84, GREEN, q, min(1, q)); text(cv, "Looks right", (LX + LW + RX) / 2, 684, 50, GREEN, min(1, q), "s", .5)
    x0, x1 = LX + LW + 18, RX - 34
    for n in (0, 3): wire(cv, x0, mid(n), x1, mid(n), 0x86B9A9, st.travel(t, b + .1, b + .5), 1)
    p = st.travel(t, b + .3, b + .65); wire(cv, x0, mid(1), x0 + 118, mid(1) - 24, RED, min(.999, p), 1); cross(cv, x0 + 128, mid(1) - 26, 28, RED, pop(t, b + .62, .35))
    for i, n in enumerate((1, 2)): wire(cv, x0, mid(2), x1, mid(n), AMB, st.travel(t, c + .1 + i * .16, c + .48 + i * .16), 1)

def check(cv, t):
    a, e = A("e1") - .05, A("f1") + .02
    if not a <= t < e: return
    q = [A("e2"), A("e2") + 1.0, A("e2") + 1.72]; title(cv, t, a, A("e2") - .06, "It checks every search, one by one."); title(cv, t, A("e2") - .06, e + .4, "Three questions for each one.")
    go = inn(t, a, .35); searches(cv)
    if go < 1: bill(cv, 1 - go, RX + go * 160)
    seen = [None, RED, AMB, None]; hit = [q[2] + .35, q[0] + .5, q[1] + .42, q[2] + .5]
    for n in range(4):
        k = inn(t, hit[n], .3) if n not in (1, 2) else 1; c = seen[n] if n in (1, 2) else GREEN; chip(cv, n, 1, mark=c, k=k); xx = LX + LW - 54
        (cross if n in (1, 2) else tick)(cv, xx, mid(n), 27, c, pop(t, hit[n], .35))
    s = st.track(t, [(a + .25, 0, 0), (a + .55, 0, 0), (a + .8, 1, 0), (a + 1.0, 1, 0), (a + 1.25, 2, 0), (a + 1.45, 2, 0), (a + 1.7, 3, 0)]); f = min(inn(t, a + .15), out(t, a + 2.15, .25))
    frame(cv, LX - 14, TOP - 14 + s * STEP, LW + 28, RH + 28, DEEP, 9, f, 62)
    x = 960; k = inn(t, a + .2, .45); 
    for n, (w, c, tag) in enumerate((("Is there a line?", RED, "1 missing"), ("Only one?", AMB, "1 counted twice"), ("The right price?", VIO, "all correct"))):
        y = 262 + n * 172 + (1 - k) * 60; on = inn(t, q[n] - .04, .25); rect(cv, x, y, 800, 148, blend(PAPER, DEEP, on), k * (.55 + .45 * on), 28); text(cv, w, x + 44, y + 93, 58, blend(DEEP, PAPER, on), k * (.6 + .4 * on), "d")
        r = pop(t, q[n] + .5, .35); lab = (GREEN if n == 2 else c); ww = wide(tag, 36, "s") + 48
        if r: rect(cv, x + 800 - ww - 28, y + 42, ww, 64, lab, min(1, r), 32); text(cv, tag, x + 800 - 28 - ww / 2, y + 86, 36, PAPER if n != 1 else DEEP, min(1, r), "s", .5)
    r = inn(t, q[2] + .55, .35); text(cv, "If a line is only late, it waits.", x + 6, 836 + (1 - r) * 16, 42, SOFT, r, "s")

# Every dot is one of the 100,000 requests, in order. Bright dots cost money, dim dots are free.
COLS, ROWS, CELL = 500, 200, 3; FX, FY = (W - COLS * CELL) // 2, 212
def darkness(t): return min(st.travel(t, A("f1") - .12, A("f1") + .28), 1 - st.travel(t, A("g2") - .3, A("g2") + .02))
@lru_cache(1)
def dots():
    pay = np.unpackbits(np.frombuffer(bytes.fromhex(field["billable"]), np.uint8))[:N].reshape(ROWS, COLS); im = np.zeros((ROWS * CELL, COLS * CELL, 4), np.uint8)
    for r in range(2):
        for c in range(2): im[r::CELL, c::CELL] = np.where(pay[..., None] == 1, np.array([0x6F, 0xC9, 0xAE, 255], np.uint8), np.array([0x2A, 0x5D, 0x52, 255], np.uint8))
    return sk.Image.fromarray(im, copy=True)
BAD = [(i % COLS, i // COLS, k) for i, k in ((m["n"] - 1, m["kind"]) for m in field["mistakes"])]; ORDER = sorted(range(275), key=lambda j: (list(COLOR).index(BAD[j][2]), BAD[j][0])); SLOT = {j: n for n, j in enumerate(ORDER)}
def many(cv, t):
    a, e = A("f1") - .02, A("g2") - .02
    if not a <= t < e: return
    b, c = A("f2"), A("g1") - .1; g = out(t, e, .2); fl = st.travel(t, A("f1") + .1, A("f1") + 1.9, 1.5); dim = st.mix(1, .1, st.travel(t, c, c + .5)) * g
    k = during(t, a + .1, b - .02); num = f"{int(N * fl):,}"; full = wide("100,000", 104, "d") + 26 + wide("made-up requests", 60, "s"); x = (W - full) / 2
    text(cv, num, x + wide("100,000", 104, "d"), 156, 104, PAPER, k, "d", 1.0); text(cv, "made-up requests", x + full, 152, 60, 0xA9DCCB, k, "s", 1.0)
    cv.save(); cv.clipRect(sk.Rect.MakeXYWH(FX, FY, COLS * CELL, math.ceil(ROWS * fl) * CELL)); cv.drawImage(dots(), FX, FY, sk.SamplingOptions(), sk.Paint(Alphaf=dim)); cv.restore()
    sw = st.phase(t, b + .05, b + 1.25); X = FX + COLS * CELL * sw; found = 0
    if 0 < sw < 1: rect(cv, X - 70, FY - 14, 70, ROWS * CELL + 28, 0x7FE0BF, .16, 0); rect(cv, X - 4, FY - 22, 8, ROWS * CELL + 44, PAPER, 1, 4)
    size, gap = 40, 50; gx, gy = (W - 25 * gap + 10) / 2, 262
    for j, (cx, cy, kind) in enumerate(BAD):
        at = b + .05 + 1.2 * cx / COLS
        if t < at: continue
        found += 1; p = pop(t, at, .3); n = SLOT[j]; f = st.travel(t, c + .05 + (n % 25) * .008, c + .6 + (n % 25) * .008); x0, y0 = FX + cx * CELL + 1, FY + cy * CELL + 1; x1, y1 = gx + (n % 25) * gap + size / 2, gy + (n // 25) * gap + size / 2
        x, y = st.mix(x0, x1, f), st.mix(y0, y1, f); r = st.mix(7.5 * p, size / 2, f); fix = st.phase(t, A("g1") + .75 + (n % 25) * .016, A("g1") + .9 + (n % 25) * .016); rect(cv, x - r, y - r, 2 * r, 2 * r, blend(GLOW[kind], 0x3CCB9E, fix), g, st.mix(r, 9, f))
        if fix > .5: q = sk.Path(); q.moveTo(x - 8, y + 1); q.lineTo(x - 2, y + 7); q.lineTo(x + 9, y - 6); cv.drawPath(q, pen(DEEP, 4.5, g))
    k = min(inn(t, b), out(t, c, .2)) if t >= b else 0
    s = f"{found} mistakes"; text(cv, s, W / 2, 156, 104, PAPER, k, "d", .5)
    for n, (kind, lab) in enumerate((("missing", "missing"), ("duplicate", "counted twice"), ("incorrect_price", "wrong price"))):
        q = inn(t, b + .9 + n * .18, .3) * g; s = f"{COUNT[kind]} {lab}"; xx = W / 2 + (n - 1) * 470; w = wide(s, 48, "s"); yy = 906
        if q: cv.drawCircle(xx - w / 2 - 34, yy - 16, 15, paint(GLOW[kind], q)); text(cv, s, xx - w / 2, yy, 48, PAPER, q, "s")
    title(cv, t, c + .02, e, "It repaired only these 275.", 156, 92, PAPER)

def race(cv, t):
    a, e = A("g2") - .06, A("g3") - .05
    if not a <= t < e: return
    g = out(t, e, .2); s0 = A("g2") + .35; real = (t - s0) / 10.5; title(cv, t, a, e, "Repair only what’s wrong, or redo it all?") # slowed down 10.5 times
    for n, (nm, b, c, y) in enumerate((("Only what’s wrong", FIX, GREEN, 250), ("The whole bill", FULL, 0x4C776B, 520))):
        k = inn(t, a + .1 + n * .1) * g; p = min(1, max(0, real / b["median_seconds"])); w = 1580 * b["median_seconds"] / FULL["median_seconds"]; rect(cv, 170, y + 100, 1580, 104, PAPER, k * .75, 20); rect(cv, 170, y + 100, max(20, w * p), 104, c, k * (p > 0), 20)
        text(cv, nm, 170, y + 68, 60, DEEP, k, "d"); text(cv, f"{b['records_recomputed']:,} records", 170 + wide(nm, 60, "d") + 30, y + 66, 42, SOFT, k, "s"); d = pop(t, s0 + 10.5 * b["median_seconds"], .35)
        if d: text(cv, f"{b['median_seconds']:.3f} seconds", (170 + w + 34) if n == 0 else 1716, y + 168, 46, DEEP if n == 0 else PAPER, min(1, d) * g, "n", 0 if n == 0 else 1.0)
    d = pop(t, s0 + 10.5 * FULL["median_seconds"] + .02, .4)
    if d: s = f"{TIMES:.1f}× faster"; w = wide(s, 96, "d") + 80; cv.save(); cv.translate(1750 - w / 2, 402); cv.scale(d, d); rect(cv, -w / 2, -72, w, 144, DEEP, g, 72); text(cv, s, 0, 33, 96, 0x8CF0CF, g, "d", .5); cv.restore()
    text(cv, "This is the repair step. Finding the mistakes comes first, so the full run took about 2.5 seconds both ways.", W / 2, 846, 36, SOFT, inn(t, a + .7) * g, "s", .5)

def same(cv, t):
    a, e = A("g3") - .05, A("h1") - .05
    if not a <= t < e: return
    g = out(t, e, .2); title(cv, t, a, e, "Both ways gave the same answer.")
    for n, nm in enumerate(("Only what’s wrong", "The whole bill")):
        y = 230 + n * 316; k = inn(t, a + .05 + n * .08) * g; rect(cv, 300, y, 1320, 280, PAPER, k, 34); text(cv, nm, 356, y + 76, 48, SOFT, k, "s"); x = 352
        for i, ch in enumerate(SUM):
            lock = a + .35 + i * .06; s = ch if t >= lock or not ch.isdigit() else str((i * 7 + int(t * 30) * (3 + n)) % 10); w = wide("0", 148, "n"); text(cv, s, x + w / 2, y + 222, 148, DEEP if t >= lock else 0x9DB8B0, k, "n", .5); x += w
    tick(cv, 1620, 526, 82, GREEN, pop(t, a + 1.2, .4), g)

def written(cv, t):
    a, e = A("h1") - .05, A("i1") - .05
    if not a <= t < e: return
    g = out(t, e, .2); title(cv, t, a, e, "Every fix is written down."); y = st.mix(-520, 208, st.arrive(t, a + .02, a + .75)); cv.save(); cv.clipRect(sk.Rect.MakeXYWH(0, 172, W, 800)); sheet(cv, 480, y - 60, 960, 760, g)
    off = float(act["recovery_adjustment_usd"]); rows = [("Request", f"{int(act['event_id'][4:]):,}", DEEP), ("What was wrong", "counted twice", 0xB87500), ("Billed", f"${float(act['observed_charge_usd']):.6f}", DEEP), ("Should be", f"${float(act['corrected_charge_usd']):.6f}", DEEP), ("Fix", f"−${abs(off):.6f}", GREEN)]
    for n, (l, r, c) in enumerate(rows):
        yy = y + 62 + n * 126; k = inn(t, a + .4 + n * .17, .3) * g; text(cv, l, 548, yy + 40, 50, SOFT, k, "s"); text(cv, r, 1372, yy + 40, 54, c, k, "n", 1.0)
        if n < 4: rect(cv, 548, yy + 74, 824, 3, LINE, k, 0)
    cv.restore()

def fair(cv, t):
    """The same four searches, now with one line each."""
    a, e = A("i1") - .05, END
    if not a <= t < e: return
    g = out(t, e, .2); title(cv, t, a, A("i2") - .04, "Customers pay the right amount."); title(cv, t, A("i2") - .04, e + .3, "The company gets paid for what it sold."); k = inn(t, a, .3) * g; bill(cv, k); searches(cv, k); u = st.travel(t, a + .35, a + .95)
    x0, x1 = LX + LW + 18, RX - 34
    for n in range(4):
        d = pop(t, a + .8 + n * .1, .35); chip(cv, n, k, mark=GREEN, k=d); 
        w0 = [0, 1, 1, 3][n]; col = [0x86B9A9, RED, AMB, 0x86B9A9][n]; wire(cv, x0, mid(n), x1, st.mix(mid([0, 1, 2, 3][n] - (n == 1) * .5), mid(n), u), blend(col, GREEN, u), st.travel(t, a + .1, a + .5) if n == 1 else 1, k); row(cv, n, SEARCH[n], k, blend(DEEP, PAPER, min(1, d)), min(1, d), tc=GREEN)
    text(cv, "Should be", LX + 40, 858, 44, DEEP, k, "s"); text(cv, "$0.020", LX + LW - 30, 858, 48, DEEP, k, "n", 1.0); totals(cv, k)

def mark(cv, x, y, s, a=1.0):
    """The logo: a paper bill with a tick."""
    cv.save(); cv.translate(x, y); cv.scale(s, s); p = sk.Path(); p.moveTo(24, 10); p.lineTo(104, 10); p.lineTo(104, 112)
    for i in range(5): p.lineTo(96 - i * 16, 100); p.lineTo(88 - i * 16, 112)
    p.close(); cv.drawPath(p, paint(PAPER, a)); rect(cv, 38, 28, 52, 8, 0xB9D9CE, a, 4); rect(cv, 38, 44, 34, 8, 0xB9D9CE, a, 4); q = sk.Path(); q.moveTo(42, 73); q.lineTo(57, 87); q.lineTo(87, 58); cv.drawPath(q, pen(GREEN, 11, a)); cv.restore()
def ending(cv, t):
    if t < END - .02: return
    k = pop(t, END, .5); a = min(1, k); size = 150; full = 210 + wide("Revenue Assurance", size, "d"); x = (W - full) / 2; mark(cv, x - 24, 330 + (1 - k) * 60, 1.75, a); text(cv, "Revenue Assurance", x + 210, 482 + (1 - k) * 60, size, DEEP, a, "d")
    b = inn(t, END + .3); text(cv, "Every request billed once, at the right price.", W / 2, 652 + (1 - b) * 20, 66, GREEN, b, "s", .5)

surf = sk.Surface(W, H)
def scene(t, i):
    cv = surf.getCanvas(); cv.clear(rgba(MINT)); d = darkness(t)
    if d > 0:
        if t < A("g1"): cv.drawCircle(LX + LW / 2, mid(2), 1900 * d, paint(0x0A2B26))
        else: cv.drawRect(sk.Rect.MakeXYWH(0, 0, W, H * d), paint(0x0A2B26))
    for f in (opening, charge, three, tangle, check): 
        if d < 1 or t > A("g1"): f(cv, t)
    if 0 < d < 1 and t < A("g1"): cv.drawCircle(LX + LW / 2, mid(2), 1900 * d, paint(0x0A2B26))
    for f in (many, race, same, written, fair, ending, steps): f(cv, t)
    return cv2.cvtColor(np.asarray(surf.makeImageSnapshot().toarray(colorType=sk.kRGBA_8888_ColorType)), cv2.COLOR_RGBA2RGB)

if __name__ == "__main__":
    o = ROOT / "film/out"; o.mkdir(exist_ok=True)
    for s in map(float, sys.argv[2:]): cv2.imwrite(str(o / f"s{s:05.2f}.jpg"), cv2.cvtColor(scene(s, round(s * FPS)), cv2.COLOR_RGB2BGR), [1, 90])
