"""Cover image (1080x1920 JPG) per short: a strong frame in the short's own layout with the hook in big letters."""
import json
import subprocess
import tempfile
from pathlib import Path

from .project import safe_replace, short_name
from .render import ass_filter, build_filter
from .subtitles import build_ass

TW, TH = 160, 90


def cover_name(index):
    return f"{short_name(index)}_cover.jpg"


def _candidates(s):
    a, b = float(s["start"]), float(s["end"])
    times = []
    for x in s.get("peaks") or []:
        times += [float(x), float(x) + 0.5]
    times += [a + (b - a) * f for f in (0.05, 0.3, 0.5, 0.7, 0.9)]
    return [t for t in times if a <= t <= b - 0.1]


def best_time(src, s):
    """Pick the frame with the most contrast, color and detail (skips dark caves, menus and flat sky)."""
    times = _candidates(s) or [float(s["start"])]
    try:
        import numpy as np
    except ImportError:
        return times[0]
    best, score = times[0], -1.0
    for i, t in enumerate(times):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(src),
                            "-frames:v", "1", "-vf", f"scale={TW}:{TH}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                           capture_output=True)
        if len(r.stdout) != TW * TH * 3:
            continue
        x = np.frombuffer(r.stdout, np.uint8).reshape(TH, TW, 3).astype(np.float32)
        gray = x.mean(axis=2)
        color = float((x.max(axis=2) - x.min(axis=2)).mean())
        detail = float(np.abs(np.diff(gray, axis=1)).mean() + np.abs(np.diff(gray, axis=0)).mean())
        v = float(gray.std()) + 0.6 * color + 1.5 * detail
        if gray.mean() < 35:
            v *= 0.4
        if i < 2 * len(s.get("peaks") or []):  # the AI's own highlight moments win ties
            v *= 1.15
        if v > score:
            best, score = t, v
    return best


def make(p, s):
    """Write the cover of one short; does nothing if it is already up to date."""
    st = p.settings
    cfg, hook = st["effects"]["cover"], st["effects"]["hook"]
    out = p.step_dir("render") / cover_name(s["index"])
    text = (s.get("hook") or " ".join(s["title"].split()[:5])) if cfg["text"] else ""
    key = json.dumps([s["start"], s["end"], s.get("cover_t"), text, cfg, hook["color"], st["style"]["font"],
                      st["format"], st["crop_x"], st["layout"]], sort_keys=True)
    if out.is_file() and s.get("cover_key") == key:
        return
    src = p.source_path()
    t = s.get("cover_t")
    t = best_time(src, s) if t is None else float(t)
    with tempfile.TemporaryDirectory() as tmp:
        card = {"text": text, "duration": 10, "size": cfg["size"], "color": hook["color"], "y": 32} if text else None
        (Path(tmp) / "c.ass").write_text(build_ass([], st["style"], card), encoding="utf-8")
        graph = build_filter(st["format"], st["crop_x"], f"setpts=PTS-STARTPTS+1/TB,{ass_filter('c.ass')}", st.get("layout"))
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(src.resolve()),
                            "-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-q:v", "3", "-y", "c.jpg"],
                           cwd=tmp, capture_output=True, text=True)
        if r.returncode != 0 or not (Path(tmp) / "c.jpg").is_file():
            raise RuntimeError("Cover failed: " + r.stderr[-500:])
        part = out.with_suffix(".part")
        part.write_bytes((Path(tmp) / "c.jpg").read_bytes())
        safe_replace(part, out)
    p.set_short(s["index"], cover=out.name, cover_key=key)
