"""Import real phone recordings for the eval (the strongest evidence for the >95% claim).

  uv run --project backend python eval/import_real.py /path/to/recordings

File names: <speaker>_<promptid>_<quiet|noisy>.<m4a|wav|mp3|aac>   e.g. abhishek_H03_quiet.m4a (recorded through the /record page)
- converts to 16 kHz mono WAV with macOS `afconvert` (or ffmpeg if installed) into eval/audio/real/
- builds eval/testset/cases_real.jsonl from eval/testset/real_prompts.jsonl (ground truth per prompt id)
- synthesises the follow-up replies (confirm / corrections) with Cloud TTS, labelled synthetic: only the first
  utterance of each case is the real voice
Then:  uv run --project backend python eval/run_eval.py --cases eval/testset/cases_real.jsonl --snr clean,10,5 --label real
(clean = as recorded; 10/5 dB = construction noise added on top of quiet recordings)
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "audio" / "real"
VOICE = {"hi": "hi-IN-Chirp3-HD-Kore", "hinglish": "hi-IN-Chirp3-HD-Kore", "ta": "ta-IN-Chirp3-HD-Kore",
         "tanglish": "ta-IN-Chirp3-HD-Kore", "en": "en-IN-Chirp3-HD-Kore"}


def convert(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("afconvert"):
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(dst)], check=True)
    elif shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
                       check=True)
    else:
        sys.exit("need afconvert (macOS) or ffmpeg to convert recordings")


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src_dir = Path(sys.argv[1]).expanduser()
    truth = {json.loads(x)["prompt_id"]: json.loads(x)
             for x in (ROOT / "testset" / "real_prompts.jsonl").read_text().splitlines() if x}
    from google.cloud import texttospeech as tts

    sys.path.insert(0, str(ROOT))
    from tts_gen import synth

    client = tts.TextToSpeechClient()
    cases, skipped = [], []
    for f in sorted(src_dir.iterdir()):
        m = re.match(r"(?i)([a-z0-9]+)_([HTE]\d{2})_(quiet|noisy)\.(m4a|wav|mp3|aac|caf|ogg)$", f.name)
        if not m:
            skipped.append(f"{f.name} (name)")
            continue
        speaker, pid, env = m.group(1).lower(), m.group(2).upper(), m.group(3).lower()
        if pid not in truth:
            skipped.append(f"{f.name} (not an entry prompt)")
            continue
        t = truth[pid]
        cid = f"real-{speaker}-{pid}-{env}"
        wav = OUT / f"{cid}.wav"
        convert(f, wav)
        for part, text in t["followups"].items():
            synth(client, text, VOICE[t["lang"]], 1.0, ROOT / "audio" / "clean" / f"{cid}__{part}.wav")
        cases.append({"id": cid, "lang": t["lang"], "site": t["site"], "variant": f"real-{env}", "intent": t["intent"],
                      "truth": t["truth"], "followups": t["followups"], "audio": {"main": str(wav)},
                      "source": "real", "speaker": speaker, "env": env})
    p = ROOT / "testset" / "cases_real.jsonl"
    p.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + ("\n" if cases else ""))
    speakers = sorted({c["speaker"] for c in cases})
    print(f"{len(cases)} real cases from {len(speakers)} speakers -> {p}")
    for s in skipped:
        print("  skipped:", s)


if __name__ == "__main__":
    main()
