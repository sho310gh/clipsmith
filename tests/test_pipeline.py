import subprocess

import numpy as np
import pytest
from conftest import moment

from pipeline import analyze, editor
from pipeline.media import Context, probe
from pipeline.project import merge_settings
from pipeline.runner import run_pipeline

QUIET = {"effects": {"intro": {"whoosh": False}, "zoom": {"sfx": False}, "audio": {"normalize": False}}}


def sound(path, start, dur):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                       capture_output=True, check=True)
    x = np.frombuffer(r.stdout, np.float32)
    return x[int(start * 8000): int((start + dur) * 8000)]


def similarity(a, b):
    """Highest correlation with up to 30 ms of codec delay."""
    n = min(len(a), len(b)) - 480
    ref = a[240: 240 + n]
    return max(abs(np.corrcoef(ref, b[k: k + n])[0, 1]) for k in range(0, 480))


@pytest.fixture
def gemini(monkeypatch):
    answers, prompts = [], []

    def ask(ctx, prompt, model, raw):
        prompts.append(prompt)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(analyze, "_ask", ask)
    return answers, prompts


def run(p):
    run_pipeline(Context(p, "key"))
    err = p.dir / "error.log"
    assert p.data["state"] == "done", err.read_text() if err.exists() else p.data
    return p


def test_full_run_edit_swap_and_more(make_project, gemini, video):
    answers, prompts = gemini
    p = make_project(**QUIET)
    answers.append([moment(5, 16, 90), moment(20, 31, 80), moment(35, 46, 70)])
    run(p)
    assert len(p.data["shorts"]) == 2 and len(p.data["spares"]) == 1
    out = p.step_dir("render")
    s1 = p.data["shorts"][0]
    info = probe(out / "short_01.mp4")
    assert (info["width"], info["height"]) == (1080, 1920)
    assert abs(info["duration"] - s1["plan"]["out_dur"]) < 0.15
    cover = probe(out / s1["cover"])
    assert (cover["width"], cover["height"]) == (1080, 1920)

    # the last sound of the loop is what comes right before the first frame, not the opening itself
    d = s1["plan"]["out_dur"]
    end = sound(out / "short_01.mp4", d - 0.15, 0.15)
    assert similarity(sound(video, s1["start"] - 0.15, 0.15), end) > 0.8
    assert similarity(sound(video, s1["start"] + 0.2, 0.15), end) < 0.5

    # editing one short leaves the other one alone
    other = (out / "short_02.mp4").stat().st_mtime_ns
    first = (out / "short_01.mp4").stat().st_mtime_ns
    caps = editor.details(p, 1)["captions"].split()
    caps[0] = "EDITED"
    assert editor.edit(p, 1, {"captions": " ".join(caps), "hook": "NEW HOOK"}) == "subtitles"
    run(p)
    ass = (p.step_dir("subtitles") / "short_01.ass").read_text(encoding="utf-8")
    assert "NEW HOOK" in ass and "EDITED" in ass
    assert (out / "short_02.mp4").stat().st_mtime_ns == other
    assert (out / "short_01.mp4").stat().st_mtime_ns != first

    # moving the cut keeps the edited caption
    assert editor.edit(p, 1, {"end": s1["end"] - 2}) == "cut"
    assert editor.details(p, 1)["captions"].startswith("EDITED")
    assert editor.edit(p, 1, {"title": "Only the title"}) == "export"
    for bad in ({"start": 50, "end": 40}, {"end": 500}, {"end": s1["start"] + 1}):
        with pytest.raises(ValueError):
            editor.edit(p, 1, bad)

    # swap a spare in, the old moment becomes a spare
    assert editor.use_spare(p, 0, index=2) == 2
    assert round(p.data["shorts"][1]["start"]) == 35 and round(p.data["spares"][0]["start"]) == 20
    run(p)

    # find more: used ranges are named in the prompt, new shorts are added, old ones stay
    answers.append([moment(5, 16, 99), moment(55, 66, 60)])
    p.data["more"] = 1
    p.set_step("analyze", "pending")
    run(p)
    assert "Already used" in prompts[-1]
    assert [s["index"] for s in p.data["shorts"]] == [1, 2, 3] and round(p.data["shorts"][2]["start"]) == 55
    assert (out / "short_03.mp4").is_file()

    # a failing search never costs finished shorts
    answers.append(RuntimeError("overloaded"))
    p.data["more"] = 1
    p.set_step("analyze", "pending")
    run(p)
    assert len(p.data["shorts"]) == 3 and "overloaded" in p.data["steps"]["analyze"]["message"]


@pytest.mark.parametrize("settings", [
    {"format": "square", "crop_x": 20}, {"format": "fill"}, {"layout": {"mode": "split"}},
    {"effects": {"loop": {"enabled": False}, "intro": {"style": "flash"}, "reels": {"enabled": True}}},
    {"effects": {"teaser": {"min_short": 8}, "cta": {"enabled": True}}, "series": {"enabled": True, "name": "WYRD"}},
])
def test_other_layouts_and_effects(make_project, gemini, settings):
    base = merge_settings({"count": 1, "format": "fit", "crop_x": 50, "layout": {"mode": "single"}, "series": {}, "effects": {}}, {})
    p = make_project(**{**base, **settings, "count": 1})
    gemini[0].append([moment(0.2, 13, 90, teaser={"start": 9.5, "end": 11.5})])
    run(p)
    s = p.data["shorts"][0]
    info = probe(p.step_dir("render") / "short_01.mp4")
    assert (info["width"], info["height"]) == (1080, 1920) and info["has_audio"]
    assert abs(info["duration"] - s["plan"]["out_dur"]) < 0.15
    if settings.get("effects", {}).get("reels"):
        assert (p.step_dir("export") / s["reels"]).is_file()
    if settings.get("effects", {}).get("teaser"):
        assert s["plan"]["teaser"]


def test_silent_video(make_project, gemini, tmp_path):
    src = tmp_path / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=30", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    p = make_project(count=1)
    p.data["source"] = {"path": str(src), **probe(src)}
    gemini[0].append([moment(2, 12, 90)])
    run(p)
    assert not probe(p.step_dir("render") / "short_01.mp4")["has_audio"]
