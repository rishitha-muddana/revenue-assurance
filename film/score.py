"""Soundtrack: the narration in front, light music that dips under it, and small paper and till sounds on the picture's own times.
Everything is made here from sine waves and noise. Nothing is sampled or licensed."""
import sys, numpy as np, soundfile as sf
from pathlib import Path
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt
sys.path.insert(0, str(Path(__file__).parent))
import film as F
A, Z = F.A, F.Z
SR, N = 48000, 48000 * F.SECONDS
rng = np.random.default_rng(11); T = lambda d: np.arange(int(d * SR)) / SR; hz = lambda m: 440 * 2 ** ((m - 69) / 12)
class Bus:
    def __init__(s): s.dry, s.wet = np.zeros((N, 2)), np.zeros((N, 2))
    def put(s, x, t, g=1.0, pan=0.0, send=.3):
        i = int(t * SR); x = x[: max(0, N - i)]
        if i < 0 or not len(x): return
        lr = np.stack([x * np.cos((pan + 1) * np.pi / 4), x * np.sin((pan + 1) * np.pi / 4)], 1) * g; s.dry[i:i + len(x)] += lr; s.wet[i:i + len(x)] += lr * send
def band(x, lo, hi): return sosfilt(butter(2, [lo, hi], "band", fs=SR, output="sos"), x)
def keys(m, d=1.1): t, f = T(d), hz(m); return (np.sin(2 * np.pi * f * t + 1.3 * np.exp(-t * 9) * np.sin(2 * np.pi * 2 * f * t)) * np.exp(-t * 3.6)) * np.minimum(1, t * 500)
def bass(m, d=.8): t, f = T(d), hz(m); return (np.sin(2 * np.pi * f * t) + .25 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 4) * np.minimum(1, t * 300)
def pad(ms, d): t = T(d); e = np.minimum(1, t / .8) * np.minimum(1, (d - t) / 1.0); return sum(np.sin(2 * np.pi * hz(m) * t + .4 * np.sin(2 * np.pi * .23 * t + m)) for m in ms) * e / len(ms)
def shaker(): t = T(.06); return band(rng.standard_normal(len(t)), 5000, 11000) * np.exp(-t * 90)
def tap(f=1900): t = T(.05); return (band(rng.standard_normal(len(t)), 900, 6000) + .6 * np.sin(2 * np.pi * f * t)) * np.exp(-t * 120)
def paper(d=.5): t = T(d); n = band(rng.standard_normal(len(t)), 900, 7500); return n * (np.sin(np.pi * t / d) ** 1.2) * (.6 + .4 * np.sign(np.sin(2 * np.pi * 27 * t)))
def thud(): t = T(.24); return band(rng.standard_normal(len(t)), 120, 1200) * np.exp(-t * 32) + .9 * np.sin(2 * np.pi * 84 * t) * np.exp(-t * 20)
def whoosh(d=.6): t = T(d); return band(rng.standard_normal(len(t)), 500, 3800) * np.sin(np.pi * t / d) ** 2
def wrong(): t = T(.3); return (np.sin(2 * np.pi * 196 * t) + .7 * np.sin(2 * np.pi * 207 * t)) * np.exp(-t * 11) * np.minimum(1, t * 400)
mu, fx = Bus(), Bus()
B = 60 / 108; CH = [(45, [61, 64, 69, 73]), (42, [61, 66, 69, 73]), (38, [62, 66, 69, 74]), (40, [59, 64, 68, 71])]
stop = F.END - .15; quiet = (A("d1"), A("e1")); push = (A("f1"), A("g3"))
for n in range(int(stop / B * 2)):
    t = n * B / 2; root, ns = CH[int(t // (4 * B)) % 4]; s = n % 8; calm = quiet[0] <= t < quiet[1]; fast = push[0] <= t < push[1]
    if s in (0, 3, 6) or (fast and s in (2, 5, 7)): mu.put(keys(ns[(n * 3) % 4] + 12 * (s == 6)), t, .20 if calm else .30, .35 * (-1) ** n)
    if s in (0, 5) and not calm: mu.put(bass(root), t, .55, 0, .05)
    if not calm and s % 2 == 1: mu.put(shaker(), t, .10 if not fast else .16, .25)
for k in range(int(stop / (4 * B)) + 1): mu.put(pad(CH[k % 4][1], 4 * B + .9), k * 4 * B, .26, 0, .5)
for i, m in enumerate((57, 61, 64, 69, 73, 76)): mu.put(keys(m, 2.6), F.END + i * .055, .36, -.4 + i * .16, .7)
mu.put(bass(45, 1.6), F.END, .6)
P = fx.put
P(paper(.9), .05, .5, .4); P(thud(), .55, .35, .4)
for x in (.75, 1.05, 1.35): P(wrong(), A("a1") + x, .28, .4)
for i, x in enumerate((.55, .83, 1.11)): P(tap(2300 + 300 * i), A("a2") + x, .5, .4); P(keys(76 + 2 * i, .6), A("a2") + x, .22, .4, .5)
for i in range(14): P(tap(1500 + 90 * (i % 4)), A("b1") + .33 + i * .075, .16, -.5)
P(whoosh(.4), A("b2") + .0, .35); P(thud(), A("b2") + .36, .4, .5); P(paper(.25), A("b2") + .34, .3, .5)
for i in range(3): P(tap(), A("b2") + .75 + i * .18, .35, -.5); P(thud(), A("b2") + 1.16 + i * .18, .3, .5)
P(tap(2600), A("b2") + 1.45, .3, .5)
for i, k in enumerate(("c1", "c2", "c3")): P(thud(), A(k), .45, -.5 + i * .5); P(wrong(), A(k) + .3, .26, -.5 + i * .5)
P(keys(81, .9), A("d1") + 1.78, .3, 0, .6); P(keys(85, .9), A("d1") + 1.88, .3, 0, .6)
P(whoosh(.4), A("d2") + .2, .26, -.2); P(wrong(), A("d2") + .6, .42, -.2); P(whoosh(.35), A("d3") + .05, .22); P(wrong(), A("d3") + .4, .36, .4); P(wrong(), A("d3") + .56, .36, .4)
P(whoosh(.5), A("e1") - .05, .3, .5)
for i in range(4): P(tap(1700 + 150 * i), A("e1") + [.2, .72, 1.18, 1.64][i], .32, -.5)
for i, x in enumerate((0, 1.0, 1.72)): P(thud(), A("e2") + x, .32, .4); (P(wrong(), A("e2") + x + .47, .28, -.3) if i < 2 else P(keys(80, .7), A("e2") + x + .47, .26, -.3, .5))
P(whoosh(.7), A("f1") - .2, .5)
for i in range(70): P(tap(1200 + 22 * i), A("f1") + .15 + 1.75 * i / 70, .10, rng.uniform(-.7, .7))
P(whoosh(1.3), A("f2") + .02, .34)
for cx, _, _ in F.BAD[::3]: P(tap(2400), A("f2") + .05 + 1.2 * cx / F.COLS, .13, -.8 + 1.6 * cx / F.COLS)
for i in range(3): P(tap(2000), A("f2") + .92 + i * .18, .3, -.4 + .4 * i)
P(whoosh(.6), A("g1") - .1, .42)
for i in range(25): P(keys(69 + [0, 2, 4, 7, 9][i % 5] + 12 * (i // 13), .3), A("g1") + .76 + i * .016, .08, -.6 + i * .05, .4)
P(thud(), A("g2") + .58, .45, -.5); P(whoosh(1.9), A("g2") + .4, .16, .2); P(thud(), A("g2") + 2.5, .5, .4); P(keys(81, 1), A("g2") + 2.52, .3, .4, .6)
for i in range(13): P(tap(1800 + 60 * i), A("g3") + .3 + i * .06, .24, -.3 + i * .05)
P(keys(76, .9), A("g3") + 1.18, .28, .4, .6); P(keys(81, .9), A("g3") + 1.28, .28, .4, .6)
P(paper(.75), A("h1") - .02, .5)
for i in range(5): P(tap(1500), A("h1") + .36 + i * .17, .3)
P(whoosh(.6), A("i1") + .3, .3)
for i in range(4): P(keys([69, 73, 76, 81][i], .8), A("i1") + .77 + i * .1, .24, -.4 + i * .27, .5)
t = T(1.5); ir = np.stack([rng.standard_normal(len(t)), rng.standard_normal(len(t))], 1) * np.exp(-t * 5)[:, None]; ir = sosfilt(butter(2, [250, 6000], "band", fs=SR, output="sos"), ir, axis=0); ir /= np.sqrt((ir ** 2).sum(0))
room = lambda b: b.dry + np.stack([fftconvolve(b.wet[:, c], ir[:, c])[:N] for c in (0, 1)], 1) * .9
v, vr = sf.read(Path(__file__).parent / "voice/narration.flac"); v = resample_poly(v, SR, vr)[:N]; v = np.pad(v, (0, N - len(v)))
v = sosfilt(butter(2, 75, "high", fs=SR, output="sos"), v); rms = lambda x: np.sqrt(np.mean(x[np.abs(x) > .01] ** 2)); v *= .16 / rms(v)
talk = gaussian_filter1d(maximum_filter1d((np.abs(v[::480]) > .012).astype(float), 34), 9); talk = np.interp(np.arange(N), np.arange(len(talk)) * 480, talk)[:, None]
m, e = room(mu), room(fx); m *= .048 / np.sqrt((m ** 2).mean()); e *= .17 / np.abs(e).max()
MUSIC = m * (1 - .60 * talk) + e * (1 - .40 * talk)
mix = MUSIC + v[:, None]; k = int(.9 * SR); mix[-k:] *= np.linspace(1, 0, k)[:, None] ** 1.5
MIX = (np.tanh(mix * 1.1) / 1.1).astype(np.float32); MIX /= max(1, np.abs(MIX).max() / .9)
if __name__ == "__main__":
    d = talk[:, 0] > .9; print("voice over music while talking: %.1f dB" % (20 * np.log10(np.sqrt((v[d] ** 2).mean()) / np.sqrt((MUSIC[d] ** 2).mean()))), "length", F.SECONDS)
