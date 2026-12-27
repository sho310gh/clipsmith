"""Step 5: build styled ASS subtitles (and a plain SRT) for each short from the transcript words."""
import difflib
import re

from .edit import remap
from .glossary import fix_words
from .project import short_name, short_number
from .transcribe import load as load_transcript

W, H = 1080, 1920


def ass_color(hex_color, alpha=0):
    h = hex_color.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _t(sec):  # ASS time h:mm:ss.cc
    sec = max(0.0, sec)
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _srt_t(sec):
    ms = int(round(max(0.0, sec) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def in_range(words, start, end):
    """Words (source times) that lie inside [start, end], moved to clip time."""
    return [{"w": w["w"], "start": max(0.0, w["start"] - start), "end": min(end - start, w["end"] - start)}
            for w in words if w["start"] >= start - 0.05 and w["end"] <= end + 0.05]


def source_words(p, tr, s):
    """Caption words of a short in source time: transcript + glossary fix, with hand-edited captions on top."""
    a, b = float(s["start"]), float(s["end"])
    words = [w for seg in tr["segments"] if seg["end"] >= a and seg["start"] <= b for w in seg["words"]]
    words = fix_words(words, p.settings.get("glossary", ""))
    cap = s.get("captions")
    if cap:
        words = [w for w in words if not cap["start"] <= (w["start"] + w["end"]) / 2 <= cap["end"]] + cap["words"]
        words.sort(key=lambda w: w["start"])
    return words


def align_text(words, text, start, end):
    """Put an edited caption text onto the timing of the original words. Unchanged words keep their exact time,
    changed or added ones share the time of the words they replace."""
    tokens = text.split()
    if not tokens:
        return []

    def spread(toks, a, b):
        total, out, t = sum(len(x) + 1 for x in toks), [], a
        for x in toks:
            d = (b - a) * (len(x) + 1) / total
            out.append({"w": x, "start": round(t, 3), "end": round(t + d, 3)})
            t += d
        return out

    if not words:
        return spread(tokens, start, end)
    old = [w["w"].lower() for w in words]
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, [t.lower() for t in tokens], False).get_opcodes():
        if op == "equal":
            out += [{**words[i], "w": tokens[j]} for i, j in zip(range(i1, i2), range(j1, j2))]
        elif op == "replace" and i2 - i1 == j2 - j1:
            out += [{**words[i], "w": tokens[j]} for i, j in zip(range(i1, i2), range(j1, j2))]
        elif op == "replace":
            out += spread(tokens[j1:j2], words[i1]["start"], words[i2 - 1]["end"])
        elif op == "insert":
            prev_end = out[-1]["end"] if out else start
            nxt = words[i1]["start"] if i1 < len(words) else end
            if nxt - prev_end >= 0.15 * (j2 - j1):
                out += spread(tokens[j1:j2], prev_end, nxt)
            elif out:  # no gap: share the time of the word before
                last = out.pop()
                out += spread([last["w"]] + tokens[j1:j2], last["start"], max(last["end"], nxt))
            else:
                w = words[i1]
                half = (w["start"] + w["end"]) / 2
                out += spread(tokens[j1:j2], w["start"], half)
                words = words[:i1] + [{**w, "start": half}] + words[i1 + 1:]
    return out


def group_lines(words, per_line):
    """Split words into display lines: max N words, break after a pause or sentence end."""
    lines, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        pause = i + 1 < len(words) and words[i + 1]["start"] - w["end"] > 0.7
        sentence = w["w"].endswith((".", "!", "?"))
        if len(cur) >= per_line or pause or sentence:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    return lines


def _esc(text, upper):
    text = text.replace("{", "(").replace("}", ")").replace("\\", "")
    return text.upper() if upper else text


def _kw_key(word):
    return re.sub(r"[^\w']+", "", word.lower())


def build_ass(words, style, hook=None, keywords=None, overlays=None):
    primary = ass_color(style["primary"])
    hl = ass_color(style["highlight"])
    back = ass_color(style["shadow_color"], int(round(255 * (1 - style["shadow_opacity"] / 100))))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style['font']},{int(style['size'])},{primary},{primary},{ass_color(style['outline_color'])},{back},{-1 if style['bold'] else 0},0,0,0,100,100,0,0,1,{style['outline']},{style['shadow']},5,140,140,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    kws = {_kw_key(k) for k in (keywords or [])} if style.get("emphasis") else set()
    emph = ass_color(style.get("emphasis_color", "#39FF14"))
    escale = int(style.get("emphasis_scale", 118))

    def mark(w, active):
        t = _esc(w["w"], style["uppercase"])
        is_kw = _kw_key(w["w"]) in kws
        if is_kw:
            return f"{{\\1c{emph}\\fscx{escale}\\fscy{escale}}}{t}{{\\1c{primary}\\fscx100\\fscy100}}"
        if active:
            return f"{{\\1c{hl}\\fscx108\\fscy108}}{t}{{\\1c{primary}\\fscx100\\fscy100}}"
        return t

    y = int(H * style["y_percent"] / 100)
    pos = f"{{\\an5\\pos({W // 2},{y})}}"
    up = style["uppercase"]
    lines = group_lines(words, max(1, int(style["words_per_line"])))
    events = []
    for li, line in enumerate(lines):
        nxt = lines[li + 1][0]["start"] if li + 1 < len(lines) else None
        line_end = line[-1]["end"] + 0.25
        if nxt is not None:
            line_end = min(line_end, nxt)
        if not style["highlight_words"]:
            text = " ".join(mark(w, False) for w in line)
            events.append(f"Dialogue: 0,{_t(line[0]['start'])},{_t(line_end)},Default,,0,0,0,,{pos}{text}")
            continue
        for wi, active in enumerate(line):
            start = active["start"] if wi else line[0]["start"]
            end = line[wi + 1]["start"] if wi + 1 < len(line) else line_end
            if end <= start:
                continue
            parts = [mark(w, j == wi) for j, w in enumerate(line)]
            events.append(f"Dialogue: 0,{_t(start)},{_t(end)},Default,,0,0,0,,{pos}{' '.join(parts)}")
    if hook and hook.get("text"):  # bold title card that pops in at the start
        hy = int(H * hook["y"] / 100)
        # readable on the very first frame (85 %), settles to full size within 0.15 s
        tags = (f"{{\\an5\\pos({W // 2},{hy})\\fs{int(hook['size'])}\\b1\\1c{ass_color(hook['color'])}\\3c&H000000&"
                f"\\bord8\\fad(0,250)\\fscx85\\fscy85\\t(0,150,\\fscx100\\fscy100)}}")
        events.append(f"Dialogue: 1,{_t(0)},{_t(float(hook['duration']))},Default,,0,0,0,,{tags}{_esc(hook['text'], True)}")
    for o in overlays or []:  # series tag, "full episode" end text
        oy = int(H * o["y"] / 100)
        tags = (f"{{\\an5\\pos({W // 2},{oy})\\fs{int(o['size'])}\\b1\\1c{ass_color(o['color'])}"
                f"\\1a&H{o.get('alpha', 0):02X}&\\3c&H000000&\\bord{o.get('bord', 5)}\\shad0\\fad({o.get('fade', 0)},0)}}")
        events.append(f"Dialogue: 2,{_t(o['start'])},{_t(o['end'])},Default,,0,0,0,,{tags}{_esc(o['text'], True)}")
    return header + "\n".join(events) + "\n"


def build_srt(words, style):
    out = []
    for i, line in enumerate(group_lines(words, max(1, int(style["words_per_line"]))), 1):
        text = " ".join(_esc(w["w"], style["uppercase"]) for w in line)
        out.append(f"{i}\n{_srt_t(line[0]['start'])} --> {_srt_t(line[-1]['end'])}\n{text}\n")
    return "\n".join(out)


def sample_words():
    """Fake words for the style preview; the preview frame is rendered at t=0.8s (2nd word active)."""
    text = "THIS IS INSANE LOOK AT YOUR SUBTITLES".split()
    return [{"w": w, "start": i * 0.5, "end": i * 0.5 + 0.5} for i, w in enumerate(text)]


def effective_style(settings):
    """Style actually used: in split layout the captions sit on the seam between gameplay and facecam."""
    st = dict(settings["style"])
    lay = settings.get("layout") or {}
    if lay.get("mode") == "split":
        st["y_percent"] = float(lay.get("split_ratio", 62))
    return st


def short_words(p, tr, s):
    """Final caption words of a short on the output timeline (glossary fix, silence trim, cold-open teaser)."""
    plan = s.get("plan") or {}
    segs = plan.get("segments") or []
    src = source_words(p, tr, s)
    words = in_range(src, s["start"], s["end"])
    if len(segs) > 1 or (segs and segs[0][0] > 0):  # silences were trimmed: move the words onto the shortened timeline
        moved = [{"w": w["w"], "start": remap(w["start"], segs), "end": remap(w["end"], segs)} for w in words]
        words = [w for w in moved if w["end"] - w["start"] > 0.01]
    tz = plan.get("teaser")
    if tz:
        lead = in_range(src, s["start"] + tz["a"], s["start"] + tz["b"])
        shift = tz["dur"]
        words = lead + [{**w, "start": w["start"] + shift, "end": w["end"] + shift} for w in words]
    return words


def hook_for(p, s, text=None, duration=None):
    hk = p.settings["effects"]["hook"]
    if not hk["enabled"]:
        return None
    return {"text": text or s.get("hook") or " ".join(s["title"].split()[:5]),
            "duration": duration or hk["duration"], "size": hk["size"], "color": hk["color"], "y": hk["y_percent"]}


def overlays_for(settings, index, duration):
    """Extra on-screen texts of a short: series tag (whole short) and the "full episode" end text."""
    out = []
    ser = settings.get("series") or {}
    if ser.get("enabled") and ser.get("name", "").strip():
        out.append({"text": f"{ser['name'].strip()} #{short_number(settings, {'index': index})}",
                    "start": 0, "end": duration, "y": 16.5,
                    "size": int(ser.get("size", 40)), "color": "#FFFFFF", "alpha": 0x30, "bord": 3})
    cta = settings["effects"].get("cta") or {}
    if cta.get("enabled") and cta.get("text", "").strip():
        d = min(float(cta.get("duration", 2)), duration / 3)
        out.append({"text": cta["text"].strip(), "start": max(0.0, duration - d), "end": duration,
                    "y": float(cta.get("y_percent", 24)), "size": int(cta.get("size", 64)),
                    "color": cta.get("color", "#FFFFFF"), "fade": 150})
    return out


def short_duration(s):
    plan = s.get("plan") or {}
    return float(plan.get("out_dur") or (s["end"] - s["start"]))


def run(ctx):
    p = ctx.project
    tr = load_transcript(p)
    out_dir = p.step_dir("subtitles")
    shorts = p.data["shorts"]
    style = effective_style(p.settings)
    for n, s in enumerate(shorts):
        ctx.check()
        name = short_name(s["index"])
        words = short_words(p, tr, s)
        ov = overlays_for(p.settings, s["index"], short_duration(s))
        (out_dir / f"{name}.ass").write_text(build_ass(words, style, hook_for(p, s), s.get("keywords"), ov),
                                             encoding="utf-8")
        (out_dir / f"{name}.srt").write_text(build_srt(words, style), encoding="utf-8")
        p.set_short(s["index"], subtitles="done")
        p.set_step("subtitles", "running", f"Subtitles {n + 1}/{len(shorts)}", (n + 1) / len(shorts))
