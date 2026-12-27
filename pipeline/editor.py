"""Hand edits of single shorts: change text, captions or cut points, or swap in a spare moment. Only what depends
on the change is marked for redo; all other shorts stay finished."""
from .project import STEPS, short_name
from .subtitles import align_text, in_range, source_words
from .transcribe import load as load_transcript

MIN_LEN, MAX_LEN = 3.0, 180.0
STATE = {"cut", "subtitles", "render", "plan", "reels", "reels_text", "yt_title", "yt_description", "cover",
         "cover_key", "yt_url", "discord_posted", "index"}  # belongs to the slot, not the moment


def find(p, index):
    s = next((x for x in p.data["shorts"] if x["index"] == index), None)
    if s is None:
        raise ValueError("Unknown short")
    return s


def _remove(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:  # open in a player (Windows): it is overwritten by the next render
        pass


def redo(p, s, step):
    """Mark one short as unfinished from `step` on and reopen those pipeline steps."""
    name = short_name(s["index"])
    i = STEPS.index(step)
    if i <= STEPS.index("cut"):
        s.pop("plan", None)
        for ext in (".mp4", ".pre.wav"):
            _remove(p.step_dir("cut") / (name + ext))
    for k in ("cut", "subtitles", "render"):
        if STEPS.index(k) >= i:
            s[k] = "pending"
    if i <= STEPS.index("render"):
        _remove(p.step_dir("render") / f"{name}.mp4")
    if s.get("reels"):
        _remove(p.step_dir("export") / s["reels"])
        _remove(p.step_dir("export") / s["reels"].replace(".mp4", ".txt"))
        s.pop("reels")
    for k in STEPS[i:]:
        p.data["steps"][k] = {"status": "pending", "message": "", "progress": 0}
    if p.data["state"] in ("done", "error", "cancelled", "interrupted"):
        p.data["state"] = "created"


def details(p, index):
    s = find(p, index)
    words = source_words(p, load_transcript(p), s)
    return {"short": s, "captions": " ".join(w["w"] for w in in_range(words, s["start"], s["end"]))}


def edit(p, index, body):
    """Apply edited fields; returns the first pipeline step that must run again (None = text only)."""
    with p.lock:
        s = find(p, index)
        steps = []
        a, b = float(s["start"]), float(s["end"])
        na, nb = float(body.get("start", a)), float(body.get("end", b))
        total = float(p.data["source"]["duration"])
        if not (0 <= na < nb <= total + 0.05):
            raise ValueError("Start and end must be inside the video, with the end after the start")
        if not MIN_LEN <= nb - na <= MAX_LEN:
            raise ValueError(f"A short must be {MIN_LEN:.0f} to {MAX_LEN:.0f} seconds long")
        if isinstance(body.get("captions"), str):  # typed for the old range, so apply it before moving the cut
            src = [w for w in source_words(p, load_transcript(p), s) if w["start"] >= a - 0.05 and w["end"] <= b + 0.05]
            text = " ".join(body["captions"].split())
            if text != " ".join(w["w"] for w in src):
                s["captions"] = {"start": a, "end": b, "words": align_text(src, text, a, b)}
                steps.append("subtitles")
        if abs(na - a) > 0.01 or abs(nb - b) > 0.01:
            s["start"], s["end"] = round(na, 2), round(nb, 2)
            if s.get("cover_t") is not None and not na <= s["cover_t"] <= nb:
                s["cover_t"] = None
            steps.append("cut")
        for key, limit in (("title", 80), ("hook", 60), ("description", 500), ("question", 120)):
            if not isinstance(body.get(key), str):
                continue
            v = " ".join(body[key].split())[:limit]
            if v == s.get(key, "") or (key == "title" and not v):
                continue
            s[key] = v
            if key == "hook" or (key == "title" and not s.get("hook")):
                steps.append("subtitles")
            else:
                steps.append("export")  # new Reels caption, video stays
        if "cover_t" in body:
            t = body["cover_t"]
            t = None if t is None else round(max(s["start"], min(s["end"] - 0.1, float(t))), 2)
            if t != s.get("cover_t"):
                s["cover_t"] = t
                steps.append("export")
        first = min(steps, key=STEPS.index) if steps else None
        if first:
            redo(p, s, first)
        p.save()
        return first


def _moment(s):
    return {k: v for k, v in s.items() if k not in STATE}


def use_spare(p, spare, index=None):
    """Put a spare moment into slot `index` (the old one becomes a spare) or add it as a new short."""
    with p.lock:
        spares = p.data["spares"]
        if not isinstance(spare, int) or not 0 <= spare < len(spares):
            raise ValueError("Unknown spare moment")
        if index is None:
            s = add_shorts(p, [spares.pop(spare)])[0]
        else:
            s = find(p, index)
            old, new = _moment(s), spares.pop(spare)
            redo(p, s, "cut")
            for k in list(s):
                if k not in ("index", "cut", "subtitles", "render"):
                    s.pop(k)
            s.update(new)
            spares.insert(spare, old)
        redo(p, s, "cut")
        p.save()
        return s["index"]


def add_shorts(p, moments):
    """Append moments as new shorts (numbers count on)."""
    n = max([s["index"] for s in p.data["shorts"]] + [0])
    new = [{"index": n + i + 1, **m, "cut": "pending", "subtitles": "pending", "render": "pending"}
           for i, m in enumerate(moments)]
    p.data["shorts"] += new
    return new
