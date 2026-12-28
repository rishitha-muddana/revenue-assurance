"""Records the narration with Kokoro, an open voice model (Apache 2.0). Usage: python film/narrate.py MODEL.onnx VOICES.bin"""
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
from kokoro_onnx import Kokoro
from script import LEAD, SCRIPT
k = Kokoro(sys.argv[1], sys.argv[2]); t = LEAD; parts, marks, SR = [np.zeros(int(LEAD * 24000))], {}, 24000
for key, line, gap, speed in SCRIPT:
    a, SR = k.create(line, voice="af_heart", speed=speed, lang="en-us")
    loud = np.where(np.abs(a) > .012)[0]; a = a[max(0, loud[0] - 500): loud[-1] + 1300]
    marks[key] = [round(t, 3), round(t + len(a) / SR, 3)]; parts += [a, np.zeros(int(gap * SR))]; t += len(a) / SR + int(gap * SR) / SR
D = Path(__file__).parent / "voice"
sf.write(D / "narration.flac", np.concatenate(parts), SR); json.dump(marks, open(D / "marks.json", "w"), indent=0); print(round(t, 2), "seconds"); print(marks)
