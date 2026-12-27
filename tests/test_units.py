import json
import time

import numpy as np
import pytest

import app as web
from pipeline import analyze, edit, project
from pipeline.project import DEFAULT_SETTINGS, Project
from pipeline.subtitles import align_text


def words(*items):
    return [{"w": w, "start": a, "end": b} for w, a, b in items]


def test_pause_is_cut_despite_game_music():
    rms = np.full(100, 1500.0)
    rms[40:60] = 400  # speech stops, music goes on
    w = words(("a", 0.1, 2), ("b", 2, 4), ("c", 6, 8), ("d", 8, 9.9))
    assert edit.speech_pauses(rms, w, 10, 0.7) == [(4, 6)]
    rms[50] = 3000  # an explosion in the pause stays in
    assert all(not (a <= 5.05 <= b) for a, b in edit.speech_pauses(rms, w, 10, 0.7))


def test_pause_cut_has_a_budget():
    rms = np.full(200, 100.0)
    rms[0:20] = rms[180:200] = 1500
    assert edit.speech_pauses(rms, words(("a", 0, 1.9), ("b", 18, 19.9)), 20, 0.7) == []


def test_loud_marks():
    rms = np.full(1000, 1000.0) + np.arange(1000) % 7
    rms[300:310] = 9000
    rms[600:606] = 9000
    segs = [{"start": 0, "end": 20}, {"start": 28, "end": 32}, {"start": 70, "end": 80}]
    marks, extra = edit.loud_marks(rms, segs)
    assert marks[0] == "" and "LOUD" in marks[1] and marks[2] == ""
    assert extra == [(32, 70)]


def test_align_text_keeps_timing():
    w = words(("he", 0, 1), ("lied", 1, 2), ("twice", 2, 3))
    assert [x["start"] for x in align_text(w, "He LIED twice!", 0, 3)] == [0, 1, 2]
    assert [x["w"] for x in align_text(w, "he twice", 0, 3)] == ["he", "twice"]
    more = align_text(w, "well he really lied to me twice now", 0, 3)
    assert [x["w"] for x in more] == "well he really lied to me twice now".split()
    assert all(a["end"] <= b["start"] + 0.01 for a, b in zip(more, more[1:]))
    assert align_text(w, " ", 0, 3) == []


def test_select_skips_used_moments():
    w = [{"w": "x", "start": i, "end": i + 0.9} for i in range(60)]
    c = [{"start": 0, "end": 10, "score": 99}, {"start": 20, "end": 30, "score": 50}]
    got = analyze.snap_and_select(c, w, 5, 8, 14, 60, used=[(5, 12)])
    assert [round(x["start"]) for x in got] == [20]


def test_texts_are_inside_the_safe_zone():
    fx = DEFAULT_SETTINGS["effects"]
    for y in (DEFAULT_SETTINGS["style"]["y_percent"], fx["hook"]["y_percent"], fx["cta"]["y_percent"], 16.5):
        assert 15 <= y <= 63


def test_old_saved_defaults_move_but_own_choices_stay():
    project.save_prefs(defaults_version=2, settings={"style": {"y_percent": 68}, "effects": {"hook": {"y_percent": 33}}})
    st = Project.create("x").settings
    assert st["style"]["y_percent"] == 61 and st["effects"]["hook"]["y_percent"] == 33


def test_numbers_continue_across_episodes():
    a = Project.create("a", {"series": {"name": "WYRD EP8", "start": 5}, "title_format": "{title} #{n}"})
    a.data["shorts"] = [{"index": 1, "title": "T"}, {"index": 2, "title": "T"}]
    a.save()
    assert project.format_title(a.settings, a.data["shorts"][1]) == "T #6"
    assert project.next_number("Wyrd ep 9") == 7
    assert project.next_number("Wyrd ep 9", exclude=a.data["id"]) == 1
    assert project.next_number("Other 1") == 1


def test_progress_is_not_written_every_time():
    p = Project.create("x")
    f = p.dir / "project.json"
    p.set_step("cut", "running", "a", 0)
    before = f.read_text(encoding="utf-8")
    for i in range(50):
        p.set_step("cut", "running", f"m{i}", i / 50)
    assert f.read_text(encoding="utf-8") == before and p.data["steps"]["cut"]["message"] == "m49"
    p.set_step("cut", "done")
    assert json.loads(f.read_text(encoding="utf-8"))["steps"]["cut"]["status"] == "done"


def test_projects_folder_can_move(tmp_path):
    old = Project.create("old")
    c = web.app.test_client()
    assert c.post("/api/prefs", json={"projects_dir": "relative"}).status_code == 400
    assert c.post("/api/prefs", json={"projects_dir": str(tmp_path / "new")}).status_code == 200
    new = Project.create("new")
    assert new.dir.parent == tmp_path / "new"
    assert {p["id"] for p in project.list_projects()} == {old.data["id"], new.data["id"]}
    assert Project.open(old.data["id"]).dir == old.dir


def test_bad_project_ids_and_foreign_pages_are_refused():
    assert project.project_folder("../x") is None
    c = web.app.test_client()
    assert c.get("/api/prefs", headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/api/prefs", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/prefs").status_code == 200


@pytest.mark.parametrize("mode,url,ok", [("full", "", False), ("full", "https://youtu.be/a", True), ("question", "", True)])
def test_discord_modes(monkeypatch, mode, url, ok):
    sent = []

    class R:
        def close(self):
            pass
    monkeypatch.setattr(web.urllib.request, "urlopen", lambda req, timeout: sent.append(json.loads(req.data)) or R())
    project.save_prefs(discord_webhook="https://discord.com/api/webhooks/1/a", discord_mode=mode)
    p = Project.create("x")
    p.data["shorts"] = [{"index": 1, "title": "T", "question": "Why?"}]
    p.save()
    r = web.app.test_client().post(f"/api/projects/{p.data['id']}/discord", json={"index": 1, "url": url})
    assert (r.status_code == 200) == ok and bool(sent) == ok
    if ok:
        assert "Why?" in sent[0]["content"]
