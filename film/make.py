"""Render the picture, add the soundtrack, and write the web copy, the poster and the README clip."""
import subprocess as sp, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import film as F, score
from script import SCRIPT
O, P = F.ROOT / "film/out", F.ROOT / "site"; O.mkdir(exist_ok=True)
if "--sound" not in sys.argv:
    (O / "picture.mp4").unlink(missing_ok=True); F.st.render(F.scene, str(O / "picture.mp4"), F.SECONDS, fps=F.FPS, crf=18, threads=2)
for f in ("master.mp4", "cues.json"): (O / f).unlink(missing_ok=True)
F.st.finish(str(O / "picture.mp4"), str(O / "master.mp4"), F.SECONDS, F.FPS, bed=score.MIX, log=str(O / "cues.json"))
ff = ["ffmpeg", "-y", "-v", "error"]
sp.run(ff + ["-i", O / "master.mp4", "-c", "copy", "-movflags", "+faststart", P / "revenue-assurance.mp4"], check=True)
sp.run(ff + ["-ss", str(F.A("e1") - .3), "-i", O / "master.mp4", "-frames:v", "1", "-q:v", "3", P / "poster.jpg"], check=True)
clip = "[0:v]fps=12,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=none"
sp.run(ff + ["-ss", str(F.A("d1") + .3), "-t", str(F.A("e1") - F.A("d1") - .5), "-i", O / "master.mp4", "-filter_complex", clip, F.ROOT / "docs/images/demo.gif"], check=True)
f = lambda s: f"{int(s // 60):02}:{s % 60:06.3f}"; starts = [F.A(k) for k, *_ in SCRIPT] + [F.SECONDS]
(P / "revenue-assurance.vtt").write_text("WEBVTT\n\n" + "\n".join(f"{f(F.A(k))} --> {f(min(F.Z(k) + .3, starts[n + 1] - .01))}\n{line}\n" for n, (k, line, *_) in enumerate(SCRIPT)))
