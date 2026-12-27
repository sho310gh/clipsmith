"""Step 3: Gemini picks the most viral segments; results are validated and snapped to word boundaries."""
import bisect
import json
import time

from .edit import loud_marks, rms_windows
from .editor import add_shorts
from .glossary import gemini_block
from .media import Cancelled
from .transcribe import load as load_transcript

MAX_CHARS = 350_000  # transcript chars per Gemini call; longer videos are split into windows

# ---------------------------------------------------------------------------
# HARDCODED PROMPT - edit here to change what "viral" means.
# Tokens replaced at runtime: <<COUNT>> <<MIN>> <<MAX>> <<GLOSSARY>> <<USED>> <<TRANSCRIPT>>
# ---------------------------------------------------------------------------
VIRAL_PROMPT = """You are an expert short-form video editor who turns long Minecraft videos (survival, SMP/multiplayer, challenges, hardcore, speedruns, builds, redstone, PvP) into viral YouTube Shorts.

Below is a timestamped transcript of one video. Each line is "[start-end] text" with times in seconds.
The audio was measured too: (LOUD) and (VERY LOUD) mark lines with shouting, laughter, explosions or other sudden noise, and "[start-end] ... (very loud, no speech)" is a loud moment without words. They often sit on the best reactions, so check what is said right before and after them. Loudness alone is not a reason to pick a moment, and the marks are not part of the speech.
Select the <<COUNT>> best moments to turn into standalone Shorts.

How YouTube judges a Short: viewers decide in under 2 seconds whether to swipe away, then the share of the Short they watch and whether it loops decide how far it is pushed. So:
- The FIRST spoken words must already grab: a reaction, a bold claim, a question, shouting, or the problem itself. Start the Short exactly there. Skip warm-up talk and setup that the moment still makes sense without.
- Keep it as short as the payoff allows. Funny moments usually work at 15-28 seconds; a mini-story can use up to <<MAX>> seconds. Never pad.
- End right after the payoff lands (the punchline, the reaction, the reveal). Prefer an ending that flows back into the opening line, so a replay feels seamless. Never end on filler ("anyway", "so yeah", "let's go to...") or an outro.

What makes a Minecraft moment viral (prefer these):
- Clutch saves, near-death escapes, last-second wins, impossible-looking luck.
- Funny fails, deaths, trolling, pranks, betrayals, and chaotic banter between players.
- Big payoffs: rare finds, boss fights, raids, huge builds or redstone contraptions being revealed, successful gambles.
- Strong emotional reactions: screaming, laughing, disbelief, rage, celebration.
- Quotable one-liners and punchlines. A clear mini-story: setup, tension, payoff.
- Moments that make viewers want to comment (a choice, a debate, "who was right?").

Avoid:
- Silence, menus, inventory management, long travelling, idle mining or farming without commentary.
- Moments that need outside context to understand, and rambling explanations without action.
- Starting or ending mid-sentence.

Rules:
- Every Short must be between <<MIN>> and <<MAX>> seconds long (end minus start). Never exceed <<MAX>> seconds.
- Shorts must not overlap each other.
- Use the exact second values from the transcript timestamps for start and end.
- "title": catchy, max 8 words, makes people curious (no clickbait that the Short does not deliver).
- "score": viral potential from 1 to 100. "hook_strength": 1 to 10, how strongly the first 2 seconds stop the scroll.
- "hook": 3 to 6 words of bold on-screen text shown from the first frame that creates curiosity or states the stakes (e.g. "HE SURVIVED THIS?!"). No hashtags, no emojis.
- "options": exactly 2 alternatives for title and hook, each with a different angle than the main one (for example curiosity, stakes, or a funny quote).
- "peaks": up to 3 timestamps in seconds (inside start and end, at least 3 seconds apart, not in the first 2 seconds) of the funniest or most intense moments, where a quick zoom would land.
- "description": one or two sentences for the YouTube description. "hashtags": 3 to 6 relevant hashtags starting with # (always include #minecraft and #shorts).
- "keywords": up to 8 single words that are spoken in the Short and carry the meaning (names, numbers, items, mobs, the punchline word); they get highlighted in the captions.
- "question": one short, specific question (max 100 characters) that viewers want to answer in the comments, about this exact moment (e.g. "Would you have trusted him with the diamonds?"). Used as the pinned comment and in Discord.
- "teaser": the single most shocking 2 to 3 second moment of the Short as {"start": s, "end": e} (seconds, inside the Short, at least 8 seconds after its start). It may be replayed as a cold open before the Short begins.

Return ONLY a JSON array, no prose, in this format:
[{"start": 123.4, "end": 151.0, "title": "...", "score": 92, "hook_strength": 8, "reason": "one sentence why it works", "hook": "...", "options": [{"title": "...", "hook": "..."}, {"title": "...", "hook": "..."}], "peaks": [131.2, 140.8], "description": "...", "hashtags": ["#minecraft", "#shorts"], "keywords": ["creeper", "diamond"], "question": "...", "teaser": {"start": 140.0, "end": 142.6}}]

<<GLOSSARY>><<USED>>TRANSCRIPT:
<<TRANSCRIPT>>
"""


def list_models(api_key):
    from google import genai
    client = genai.Client(api_key=api_key)
    names = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" in actions and "gemini" in m.name:
            names.append(m.name.replace("models/", ""))
    return sorted(set(names), reverse=True)


def _windows(lines):
    chunks, cur, size = [], [], 0
    for ln in lines:
        if size + len(ln) > MAX_CHARS and cur:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    return chunks


RETRY_WAITS = [5, 15, 30, 60, 90]  # seconds to wait between tries while Google is overloaded
FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
TEMPORARY = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "INTERNAL", "502", "504", "DEADLINE",
             "overloaded", "timed out", "Connection")


class _Overloaded(Exception):
    pass


def _temporary(e):
    """Worth retrying: overload, rate limit, network trouble, or a malformed JSON reply."""
    return isinstance(e, ValueError) or any(k in str(e) for k in TEMPORARY)


def _wait(ctx, seconds, msg):
    for left in range(int(seconds), 0, -1):
        ctx.check()
        if left % 5 == 0 or left == int(seconds):
            ctx.project.set_step("analyze", "running", f"{msg} - retrying in {left}s")
        time.sleep(1)


def _call(ctx, client, types, prompt, model, raw_path, waits):
    last = None
    for i in range(len(waits) + 1):
        ctx.check()
        try:
            resp = client.models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3))
            raw_path.write_text(resp.text or "", encoding="utf-8")
            data = json.loads(resp.text)
            if isinstance(data, dict):
                data = next((v for v in data.values() if isinstance(v, list)), [])
            return data
        except Exception as e:
            last = e
            if not _temporary(e):  # e.g. invalid key or unknown model: waiting will not help
                raise RuntimeError(f"Gemini error with {model}: {str(e)[:300]}")
            if i < len(waits):
                _wait(ctx, waits[i], f"Gemini busy ({model})")
    raise _Overloaded(str(last))


def _ask(ctx, prompt, model, raw_path):
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=ctx.api_key)
    try:
        return _call(ctx, client, types, prompt, model, raw_path, RETRY_WAITS)
    except _Overloaded as e:
        last = e
    try:
        available = set(list_models(ctx.api_key))
    except Exception:
        available = set()
    for alt in FALLBACK_MODELS:  # the chosen model stays overloaded: try another one
        if alt == model or (available and alt not in available):
            continue
        ctx.project.set_step("analyze", "running", f"{model} is overloaded - trying {alt}")
        try:
            return _call(ctx, client, types, prompt, alt, raw_path, RETRY_WAITS[:2])
        except _Overloaded as e:
            last = e
    raise RuntimeError("Gemini is overloaded right now (503). Wait a few minutes and press Resume - finished steps "
                       "are kept. Last error: " + str(last)[:200])


def _nearest(values, target, tol):
    i = bisect.bisect_left(values, target)
    best = min((values[j] for j in (i - 1, i) if 0 <= j < len(values)),
               key=lambda v: abs(v - target), default=None)
    return best if best is not None and abs(best - target) <= tol else target


def _options(c):
    out = []
    for o in c.get("options") if isinstance(c.get("options"), list) else []:
        if isinstance(o, dict) and (o.get("title") or o.get("hook")):
            out.append({"title": str(o.get("title") or c.get("title", ""))[:80],
                        "hook": str(o.get("hook") or c.get("hook", ""))[:60]})
    return out[:2]


def transcript_lines(tr, rms):
    """Transcript for the prompt, with loudness marks (see edit.loud_marks)."""
    marks, extra = loud_marks(rms, tr["segments"])
    rows = [(s["start"], f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}{m}") for s, m in zip(tr["segments"], marks)]
    rows += [(a, f"[{a:.1f}-{b:.1f}] ... (very loud, no speech)") for a, b in extra]
    return [r[1] for r in sorted(rows)]


def snap_and_select(cands, words, count, min_len, max_len, total, used=()):
    """Best `count` moments that overlap neither each other nor the `used` (start, end) ranges, best first."""
    starts = sorted(w["start"] for w in words)
    ends = sorted(w["end"] for w in words)
    limit = max_len - 0.5  # room for padding
    ok = []
    for c in cands:
        try:
            s, e = float(c["start"]), float(c["end"])
            score = float(c.get("score", 0))
            hs = c.get("hook_strength")
            hook_strength = max(0.0, min(10.0, float(5 if hs is None else hs)))
        except (KeyError, TypeError, ValueError):
            continue
        if e <= s:
            continue
        if starts:
            s = _nearest(starts, s, 4.0)
            e = _nearest(ends, e, 4.0)
            if e - s > limit:  # trim to last word end that fits
                i = bisect.bisect_right(ends, s + limit) - 1
                e = ends[i] if i >= 0 and ends[i] > s else s + limit
            if e - s < min_len:  # extend to the first word end that reaches min length
                i = bisect.bisect_left(ends, s + min_len)
                if i < len(ends) and ends[i] - s <= limit:
                    e = ends[i]
        s, e = max(0.0, s - 0.15), min(total, e + 0.35)
        if e - s < min_len - 0.5 or e - s > max_len:
            continue
        peaks = []
        for x in (c.get("peaks") or []) if isinstance(c.get("peaks"), list) else []:
            try:
                if s + 1.5 <= float(x) <= e - 1.5:
                    peaks.append(round(float(x), 2))
            except (TypeError, ValueError):
                pass
        tags = [str(t).strip() for t in (c.get("hashtags") or []) if str(t).strip()] if isinstance(c.get("hashtags"), list) else []
        kws = []
        for k in (c.get("keywords") or []) if isinstance(c.get("keywords"), list) else []:
            k = str(k).strip().lower()
            if k and k not in kws:
                kws.append(k[:30])
        teaser = None
        tz = c.get("teaser")
        if isinstance(tz, dict):
            try:
                a, b = float(tz["start"]), float(tz["end"])
                if a >= s + 8 and b <= e - 0.5 and 1.2 <= b - a <= 5:
                    teaser = {"start": round(a, 2), "end": round(b, 2)}
            except (KeyError, TypeError, ValueError):
                pass
        ok.append({"start": round(s, 2), "end": round(e, 2), "title": str(c.get("title", "Untitled"))[:80],
                   "score": score, "hook_strength": hook_strength, "rank": round(0.7 * score + 3 * hook_strength, 1),
                   "reason": str(c.get("reason", ""))[:300], "hook": str(c.get("hook", ""))[:60],
                   "options": _options(c),
                   "peaks": peaks[:3], "description": str(c.get("description", ""))[:500], "hashtags": tags[:10],
                   "keywords": kws[:8], "teaser": teaser, "question": str(c.get("question", "")).strip()[:120]})
    ok.sort(key=lambda x: -x["rank"])  # viral score, weighted towards a strong first 2 seconds
    chosen, taken = [], [{"start": a, "end": b} for a, b in used]
    for c in ok:  # greedy: best rank first, skip overlaps
        if all(min(c["end"], o["end"]) - max(c["start"], o["start"]) <= 0 for o in chosen + taken):
            chosen.append(c)
        if len(chosen) == count:
            break
    return chosen


MAX_SPARES = 20


def run(ctx):
    """First run: pick the shorts. With shorts already there it only looks for more of them and never fails the
    project: finished shorts stay usable whatever Gemini answers."""
    p = ctx.project
    if not p.data["shorts"]:
        return _run(ctx, 0)
    more = int(p.data.get("more") or 0)
    if more:
        try:
            _run(ctx, more)
        except Cancelled:
            raise
        except Exception as e:
            p.set_step("analyze", "running", f"No new moments: {str(e)[:300]}", 1)
        with p.lock:
            p.data.pop("more", None)
            p.save()


def _run(ctx, more):
    p = ctx.project
    st = p.settings
    if not ctx.api_key:
        raise RuntimeError("Gemini API key missing - enter it in the settings and press Start/Resume")
    if not st["gemini_model"]:
        raise RuntimeError("No Gemini model selected - load the model list and pick one")

    tr = load_transcript(p)
    out_dir = p.step_dir("analyze")
    if not tr["segments"]:
        raise RuntimeError("Transcript is empty - nothing to analyze")
    p.set_step("analyze", "running", "Measuring loudness", 0)
    rms = rms_windows(p.source_path(), check=ctx.check) if p.data["source"].get("has_audio", True) else None
    lines = transcript_lines(tr, rms)
    count = more or st["count"]
    used = [(s["start"], s["end"]) for s in p.data["shorts"] + (p.data["spares"] if more else [])]
    used_text = ("Already used, pick different moments that do not overlap these (seconds): "
                 + ", ".join(f"{a:.0f}-{b:.0f}" for a, b in used) + "\n") if used else ""

    chunks = _windows(lines)
    want = min(40, max(count * 2, count + 3))  # over-ask, then filter
    per = -(-want // len(chunks))
    cands = []
    for i, chunk in enumerate(chunks):
        p.set_step("analyze", "running", f"Asking Gemini ({i + 1}/{len(chunks)})", i / len(chunks))
        prompt = (VIRAL_PROMPT.replace("<<COUNT>>", str(per)).replace("<<MIN>>", str(st["min_len"]))
                  .replace("<<MAX>>", str(st["max_len"])).replace("<<GLOSSARY>>", gemini_block(st.get("glossary", "")))
                  .replace("<<USED>>", used_text)
                  .replace("<<TRANSCRIPT>>", "\n".join(chunk)))
        cands += _ask(ctx, prompt, st["gemini_model"], out_dir / f"gemini_raw_{'more_' if more else ''}{i + 1}.json")

    words = [w for s in tr["segments"] for w in s["words"]]
    found = snap_and_select(cands, words, count + MAX_SPARES, st["min_len"], st["max_len"], tr["duration"], used)
    chosen, spares = found[:count], found[count:]
    if not chosen:
        raise RuntimeError("Gemini returned no usable segments (check length limits or try again)")

    with p.lock:
        shorts = add_shorts(p, chosen)
        p.data["spares"] = (spares + p.data["spares"])[:MAX_SPARES]
        for k in ("cut", "subtitles", "render", "export"):
            p.data["steps"][k] = {"status": "pending", "message": "", "progress": 0}
        p.save()
    if more:
        p.set_step("analyze", "running", f"Added {len(shorts)} more", 1)
        return
    (out_dir / "segments.json").write_text(
        json.dumps({"model": st["gemini_model"], "candidates": len(cands), "shorts": shorts,
                    "spares": spares}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    msg = f"Selected {len(shorts)} of {st['count']} requested"
    if len(shorts) < st["count"]:
        msg += " (not enough non-overlapping segments in the length range)"
    if spares:
        msg += f", {len(spares)} spare"
    p.set_step("analyze", "running", msg, 1)
