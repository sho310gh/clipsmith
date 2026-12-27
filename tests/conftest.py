"""All tests run in a temporary folder: your real projects and settings are never touched."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import project, sfx  # noqa: E402
from pipeline.media import probe  # noqa: E402
from pipeline.project import Project  # noqa: E402

SPEECH = "wait what is that creeper oh no he blew up all the diamonds I cannot believe this".split()


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(project, "PREFS_FILE", tmp_path / "prefs.json")
    monkeypatch.setattr(project, "PRESETS_FILE", tmp_path / "presets.json")
    monkeypatch.setenv("CLIPSMITH_ENCODER", "cpu")


@pytest.fixture(scope="session")
def video(tmp_path_factory):
    """80 s of moving picture; the sound is a different noise in every moment, so positions can be compared."""
    out = tmp_path_factory.mktemp("src") / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=80", "-f", "lavfi",
                    "-i", "anoisesrc=d=80:a=0.2:r=48000:seed=7", "-c:v", "libx264", "-preset", "ultrafast", "-g", "30",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def transcript(total=80):
    segs, t, n = [], 0.2, 0
    while t < total - 4:
        words = []
        for _ in range(6):
            words.append({"w": SPEECH[n % len(SPEECH)], "start": round(t, 2), "end": round(t + 0.4, 2)})
            t += 0.45
            n += 1
        segs.append({"start": words[0]["start"], "end": words[-1]["end"], "text": " ".join(w["w"] for w in words),
                     "words": words})
        t += 0.2
    return {"language": "en", "duration": total, "segments": segs}


@pytest.fixture
def make_project(video):
    def make(name="test", **settings):
        p = Project.create(name, {"count": 2, "min_len": 8, "max_len": 14, "gemini_model": "fake", **settings})
        p.data["source"] = {"mode": "link", "path": str(video), "original_name": "video.mp4", **probe(video)}
        (p.step_dir("transcribe") / "transcript.json").write_text(json.dumps(transcript()), encoding="utf-8")
        for s in ("ingest", "transcribe"):
            p.data["steps"][s]["status"] = "done"
        p.save()
        return p
    return make


def moment(start, end, score, **extra):
    return {"start": start, "end": end, "title": f"Moment {start}", "score": score, "hook_strength": 6,
            "hook": f"HOOK {start}", "peaks": [start + 4], "keywords": ["creeper"], "question": "Who was right?",
            "hashtags": ["#minecraft", "#shorts"], "options": [{"title": "Other", "hook": "OTHER"}], **extra}
