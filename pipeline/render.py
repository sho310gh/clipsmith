"""Steps 4 and 6: cut each short from the source (optionally trimming silences), then lay it out
(fill/fit), apply effects (intro, zoom punches, loop fade, loudness) and burn subtitles."""
import subprocess
import tempfile
from pathlib import Path

from . import edit, sfx
from .transcribe import load as load_transcript
from .project import FONTS_DIR, safe_replace, short_name
from .subtitles import build_ass, effective_style, in_range, sample_words, source_words

W, H = 1080, 1920
PRE = 1.0  # seconds of sound before the first frame, kept for the seamless loop


def ass_filter(ass_name):
    f = f"ass=filename={ass_name}"
    if FONTS_DIR.is_dir() and any(p.suffix.lower() in (".ttf", ".otf", ".ttc") for p in FONTS_DIR.iterdir()):
        d = str(FONTS_DIR).replace("\\", "/").replace(":", "\\:")
        f += f":fontsdir='{d}'"
    return f


def build_filter(fmt, crop_x, post, layout=None, out="v"):
    """Return a filter_complex video part ending in [out]. `post` is the chain applied after layout."""
    if layout and layout.get("mode") == "split":
        r = max(0.35, min(0.8, float(layout.get("split_ratio", 62)) / 100))
        ht = int(round(H * r / 2)) * 2
        hc = H - ht
        cam = layout.get("cam") or {}
        cx = max(0, min(100, float(crop_x))) / 100
        x, y = max(0.0, min(0.95, float(cam.get("x", 0.68)))), max(0.0, min(0.95, float(cam.get("y", 0.58))))
        w, h = max(0.05, min(1 - x, float(cam.get("w", 0.3)))), max(0.05, min(1 - y, float(cam.get("h", 0.4))))
        return (f"[0:v]split=2[g][c];"
                f"[g]scale={W}:{ht}:force_original_aspect_ratio=increase,crop={W}:{ht}:(iw-{W})*{cx}:(ih-{ht})/2[gp];"
                f"[c]crop=trunc(iw*{w:.4f}/2)*2:trunc(ih*{h:.4f}/2)*2:trunc(iw*{x:.4f}/2)*2:trunc(ih*{y:.4f}/2)*2,"
                f"scale={W}:{hc}:force_original_aspect_ratio=increase,crop={W}:{hc}[cp];"
                f"[gp][cp]vstack=inputs=2,setsar=1[v0];[v0]{post}[{out}]")
    if fmt == "fill":
        cx = max(0, min(100, float(crop_x))) / 100
        return (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H}:(iw-{W})*{cx}:(ih-{H})/2,setsar=1[v0];[v0]{post}[{out}]")
    if fmt == "square":  # 1:1 gameplay (56 % of the height instead of 32 %) on the same blurred background
        cx = max(0, min(100, float(crop_x))) / 100
        fg = f"scale={W}:{W}:force_original_aspect_ratio=increase,crop={W}:{W}:(iw-{W})*{cx}:(ih-{W})/2"
    else:
        fg = f"scale={W}:-2"
    # fit: sharp video at full width on top of a zoomed, blurred copy of itself
    return (f"[0:v]split=2[a][b];"
            f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=6,"
            f"scale={W}:{H},eq=brightness=-0.08[bg];"
            f"[b]{fg}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v0];[v0]{post}[{out}]")


# ---------------------------------------------------------------- cut
def pick_teaser(s, cfg):
    """Teaser window relative to the short start: Gemini's pick, else the first AI peak. None if neither fits."""
    dur = float(s["end"]) - float(s["start"])
    if dur < float(cfg.get("min_short", 0)):  # short clips get no cold open, they need to start right away
        return None
    want = max(1.5, min(4.5, float(cfg.get("duration", 2.5))))
    tz = s.get("teaser")
    if tz:
        a = float(tz["start"]) - float(s["start"])
        mid = a + (float(tz["end"]) - float(tz["start"])) / 2
    else:
        peaks = [float(x) - float(s["start"]) for x in s.get("peaks") or [] if float(x) - float(s["start"]) >= 8]
        if not peaks:
            return None
        mid = peaks[0]
    a = max(0.0, mid - want * 0.4)
    b = min(dur - 0.3, a + want)
    if b - a < 1.2 or a < 5:
        return None
    return {"a": round(a, 3), "b": round(b, 3), "dur": round(b - a, 3)}


def run_cut(ctx):
    p = ctx.project
    fx = p.settings["effects"]
    out_dir = p.step_dir("cut")
    src = str(p.source_path())
    has_audio = p.data["source"].get("has_audio", True)
    shorts = p.data["shorts"]
    total = len(shorts)
    tr = load_transcript(p)
    for n, s in enumerate(shorts):
        ctx.check()
        name = short_name(s["index"])
        out = out_dir / f"{name}.mp4"
        dur = s["end"] - s["start"]
        ready = out.is_file() and s.get("cut") == "done"
        if ready and s.get("plan"):
            continue
        p.set_step("cut", "running", f"Analyzing {n + 1}/{total}", n / total)
        rms = edit.rms_windows(src, s["start"], dur) if has_audio else None
        if ready:  # clip from an older version: untrimmed
            segs = [(0.0, round(dur, 3))]
        elif fx["trim"]["enabled"] and has_audio:
            words = in_range(source_words(p, tr, s), s["start"], s["end"])
            pause = float(fx["trim"]["min_pause"])
            if len(words) > 1 and rms is not None:
                quiet = edit.speech_pauses(rms, words, dur, pause)
            else:
                quiet = edit.detect_silences(src, s["start"], dur, pause)
            segs = edit.keep_segments(quiet, dur)
        else:
            segs = [(0.0, round(dur, 3))]
        out_dur = round(sum(b - a for a, b in segs), 3)
        try:
            zooms = edit.zoom_moments(src, s["start"], dur, s.get("peaks"), segs, rms=rms)
        except Exception:
            zooms = []
        plan = {"segments": segs, "out_dur": out_dur, "zooms": zooms}
        tz = pick_teaser(s, fx["teaser"]) if fx["teaser"]["enabled"] and not ready else None
        if tz:  # cold open: a replay of the best moment goes in front, everything else moves back
            plan["teaser"] = tz
            plan["zooms"] = [[round(t + tz["dur"], 2), sc] for t, sc in zooms]
            plan["out_dur"] = out_dur = round(out_dur + tz["dur"], 3)
        p.set_short(s["index"], plan=plan)
        if ready:
            continue

        tmp = out_dir / f"{name}.part.mp4"
        pre = ["-ss", f"{s['start']:.3f}", "-t", f"{dur:.3f}", "-i", src]
        all_segs = ([(tz["a"], tz["b"])] if tz else []) + [tuple(x) for x in segs]
        if len(all_segs) == 1 and all_segs[0][0] == 0 and abs(all_segs[0][1] - dur) < 0.01:
            args = pre
        else:  # concatenate the kept parts (teaser first)
            segs = all_segs
            parts, labels = [], ""
            for i, (a, b) in enumerate(segs):
                parts.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
                if has_audio:
                    parts.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]")
                labels += f"[v{i}]" + (f"[a{i}]" if has_audio else "")
            parts.append(f"{labels}concat=n={len(segs)}:v=1:a={1 if has_audio else 0}[v]" + ("[a]" if has_audio else ""))
            args = pre + ["-filter_complex", ";".join(parts), "-map", "[v]"] + (["-map", "[a]"] if has_audio else [])
        ctx.encode(args, 16, ["-c:a", "aac", "-b:a", "192k", str(tmp)], duration=out_dur,
                   on_progress=lambda f, i=n: p.set_step("cut", "running", f"Cutting {i + 1}/{total}", (i + f) / total))
        if has_audio:
            cut_preroll(ctx, src, s["start"] + all_segs[0][0], out_dir / f"{name}.pre.wav")
        safe_replace(tmp, out)
        p.set_short(s["index"], cut="done")
        p.set_step("cut", "running", f"Cutting {n + 1}/{total}", (n + 1) / total)


def cut_preroll(ctx, src, first, out):
    """The PRE seconds of sound right before the first frame. The loop fades into them, so the replay continues
    where they end instead of saying the first word twice. Padded with silence at the start of the video."""
    a = max(0.0, first - PRE)
    have = first - a
    if have < 0.05:
        ctx.ffmpeg(["-f", "lavfi", "-t", str(PRE), "-i", "anullsrc=r=48000:cl=stereo", str(out)])
        return
    pad = int(round((PRE - have) * 1000))
    ctx.ffmpeg(["-ss", f"{a:.3f}", "-t", f"{have:.3f}", "-i", src, "-vn",
                "-af", f"aresample=48000,aformat=channel_layouts=stereo,adelay={pad}|{pad},apad=whole_dur={PRE}",
                "-t", str(PRE), str(out)])


# ---------------------------------------------------------------- render
def build_render(settings, plan, ass_name, has_audio, preroll=None):
    """`preroll`: wav from cut_preroll (None for clips cut by older versions: the loop then only fades out). Return (extra input files, filter_complex string) for one short."""
    fx = settings["effects"]
    D = float(plan["out_dur"])
    intro, zoom, loop = fx["intro"], fx["zoom"], fx["loop"]

    # video: zoom terms (intro settle + punch-ins), subtitles, fades
    terms, zooms = [], []
    if intro["enabled"] and intro["style"] == "zoom":
        terms.append(f"0.12*max(0,1-t/{max(0.2, float(intro['duration']))})")
    if zoom["enabled"] and plan.get("zooms"):
        k = float(zoom["strength"]) / 100
        best = sorted(plan["zooms"], key=lambda z: -z[1])[: int(zoom["max_per_short"])]
        zooms = sorted(z[0] for z in best)
        for tk in zooms:
            terms.append(f"{k}*clip((t-{tk})/0.12,0,1)*clip(1-(t-{tk}-0.12)/0.9,0,1)")
    tz = plan.get("teaser")
    if tz:  # little punch where the teaser hands over to the real start
        terms.append(f"0.07*clip((t-{tz['dur']})/0.1,0,1)*clip(1-(t-{tz['dur']}-0.1)/0.5,0,1)")
    post = []
    if terms:
        f = "(" + "+".join(terms) + ")"
        post.append(f"scale=w='trunc({W}*(1+{f})/2)*2':h='trunc({H}*(1+{f})/2)*2':eval=frame,crop={W}:{H}")
    post.append(ass_filter(ass_name))
    if intro["enabled"]:  # "zoom" starts on frame 1 with no fade: the first second decides the swipe
        d = max(0.2, float(intro["duration"]))
        if intro["style"] == "flash":
            post.append("fade=t=in:st=0:d=0.3:color=white")
        elif intro["style"] == "fade":
            post.append(f"fade=t=in:st=0:d={d}")
    L = min(float(loop.get("blend", 0.35)), D / 4) if loop["enabled"] else 0
    if L >= 0.1:
        # seamless loop: the last moment cross-fades into the very first frame, so the replay has no visible jump
        graph = build_filter(settings["format"], settings["crop_x"], ",".join(post), settings.get("layout"), out="vl")
        graph += (f";[vl]split=2[va][vb];[vb]trim=end_frame=1,setpts=PTS-STARTPTS,"
                  f"tpad=stop_mode=clone:stop_duration={L:.3f}[vs];"
                  f"[va][vs]xfade=transition=fade:duration={L:.3f}:offset={max(0.0, D - L):.3f}[v]")
    else:
        graph = build_filter(settings["format"], settings["crop_x"], ",".join(post), settings.get("layout"))

    # audio: loudness, whoosh at the start, pops on zoom punches, loop fade
    inputs = []
    if has_audio:
        chain = (["loudnorm=I=-14:TP=-1.5:LRA=11"] if fx["audio"]["normalize"] else []) + \
                ["aresample=48000", "aformat=channel_layouts=stereo"]
        head = L >= 0.1 and preroll
        if head:  # put the pre-roll in front, level both together, then split them again
            inputs.append(preroll)
            fmt = "aresample=48000,aformat=channel_layouts=stereo"
            parts = [f"[1:a]{fmt},atrim=0:{PRE},asetpts=PTS-STARTPTS[pr];[0:a]{fmt}[c0];"
                     f"[pr][c0]concat=n=2:v=0:a=1,{','.join(chain)},asplit=2[x1][x2]",
                     f"[x1]atrim={PRE - L:.3f}:{PRE},asetpts=PTS-STARTPTS[head]",
                     f"[x2]atrim=start={PRE},asetpts=PTS-STARTPTS[m]"]
            mix, idx = ["[m]"], 2
        else:
            parts, mix, idx = [f"[0:a]{','.join(chain)}[m]"], ["[m]"], 1
        norm = "aresample=48000,aformat=channel_layouts=stereo"
        if intro["enabled"] and intro["whoosh"]:
            inputs.append(sfx.get("whoosh"))
            parts.append(f"[{idx}:a]{norm},volume={float(intro['whoosh_volume']) / 100:.2f}[w]")
            mix.append("[w]")
            idx += 1
        if tz and intro["whoosh"]:  # softer whoosh into the real start
            inputs.append(sfx.get("whoosh"))
            ms0 = max(0, int((tz["dur"] - 0.25) * 1000))
            parts.append(f"[{idx}:a]{norm},volume={float(intro['whoosh_volume']) / 100 * 0.6:.2f},adelay={ms0}|{ms0}[w2]")
            mix.append("[w2]")
            idx += 1
        if zooms and zoom["sfx"]:
            inputs.append(sfx.get("pop"))
            n = len(zooms)
            ms = [int(t * 1000) for t in zooms]
            if n == 1:
                parts.append(f"[{idx}:a]{norm},volume=0.5,adelay={ms[0]}|{ms[0]}[p0]")
            else:
                parts.append(f"[{idx}:a]{norm},volume=0.5,asplit={n}" + "".join(f"[q{i}]" for i in range(n)))
                parts += [f"[q{i}]adelay={m}|{m}[p{i}]" for i, m in enumerate(ms)]
            mix += [f"[p{i}]" for i in range(n)]
        if len(mix) > 1:
            parts.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[a0]")
        else:
            parts.append("[m]anull[a0]")
        if L >= 0.1 and not head:
            parts.append(f"[a0]afade=t=out:st={D - L:.3f}:d={L:.3f}[a]")
        elif head:  # the end blends into the sound just before the first frame, so the replay carries on from it
            ms = int(round((D - L) * 1000))
            parts.append(f"[a0]atrim=0:{D:.3f},afade=t=out:st={D - L:.3f}:d={L:.3f}[a1];"
                         f"[head]afade=t=in:st=0:d={L:.3f},adelay={ms}|{ms}[a2];"
                         f"[a1][a2]amix=inputs=2:duration=first:normalize=0[a]")
        else:
            parts.append("[a0]anull[a]")
        graph += ";" + ";".join(parts)
    return inputs, graph


def render_short(ctx, p, s, ass_name, out, step, n, total):
    """Render one finished short (layout + effects + burned subtitles) to `out`."""
    cut_dir, sub_dir = p.step_dir("cut"), p.step_dir("subtitles")
    name = short_name(s["index"])
    has_audio = p.data["source"].get("has_audio", True)
    tmp = out.with_name(f"{name}.part.mp4")
    dur = s["end"] - s["start"]
    plan = s.get("plan") or {"segments": [[0, dur]], "out_dur": dur, "zooms": []}
    pre = cut_dir / f"{name}.pre.wav"
    inputs, graph = build_render(p.settings, plan, ass_name, has_audio, pre if pre.is_file() else None)
    args = ["-i", str((cut_dir / f"{name}.mp4").resolve())]
    for f in inputs:
        args += ["-i", str(Path(f).resolve())]
    args += ["-filter_complex", graph, "-map", "[v]"] + (["-map", "[a]"] if has_audio else [])
    ctx.encode(args, 18, ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(tmp.resolve())],
               duration=plan["out_dur"], cwd=str(sub_dir),
               on_progress=lambda f: p.set_step(step, "running", f"Rendering {n + 1}/{total}", (n + f) / total))
    safe_replace(tmp, out)


def run_render(ctx):
    p = ctx.project
    out_dir = p.step_dir("render")
    shorts = p.data["shorts"]
    total = len(shorts)
    for n, s in enumerate(shorts):
        name = short_name(s["index"])
        out = out_dir / f"{name}.mp4"
        if out.is_file() and s.get("render") == "done":
            continue
        render_short(ctx, p, s, f"{name}.ass", out, "render", n, total)
        p.set_short(s["index"], render="done")
        p.set_step("render", "running", f"Rendering {n + 1}/{total}", (n + 1) / total)
    from . import metadata
    metadata.write(p)


# ---------------------------------------------------------------- preview
def preview_png(project, style, fmt, crop_x, hook=None, layout=None, overlays=None):
    """One 540x960 frame with sample subtitles (and hook text) through the same layout and libass as the real render."""
    src = project.source_path()
    t = project.data["source"]["duration"] * 0.3
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        (tmpd / "sample.ass").write_text(build_ass(sample_words(), style, hook, ["insane"], overlays), encoding="utf-8")
        graph = build_filter(fmt, crop_x, f"setpts=PTS+0.8/TB,{ass_filter('sample.ass')},scale=540:960", layout)
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src),
                            "-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-y", "preview.png"],
                           cwd=tmp, capture_output=True, text=True)
        if r.returncode != 0 or not (tmpd / "preview.png").is_file():
            raise RuntimeError("Preview failed: " + r.stderr[-800:])
        return (tmpd / "preview.png").read_bytes()


def frame_png(project, width=960):
    """A wide still of the source (used to draw the facecam box in the UI)."""
    src = project.source_path()
    t = project.data["source"]["duration"] * 0.3
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(src),
                        "-vf", f"scale={width}:-2", "-frames:v", "1", "-f", "image2", "-c:v", "png", "-"],
                       capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("Frame failed: " + r.stderr.decode(errors="ignore")[-500:])
    return r.stdout
