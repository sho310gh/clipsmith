"""Step 7 (optional): a ready-to-upload TikTok folder - numbered videos, a caption file per video and one combined
captions.txt. With "hook variant" the video is re-rendered with a shorter, blunter hook text."""
import re
import shutil

from .project import custom_tags, merged_tags, safe_replace, short_name
from .render import render_short
from .subtitles import build_ass, effective_style, hook_for, short_words
from .transcribe import load as load_transcript


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32] or "short"


def tiktok_tags(settings, s):
    mine = custom_tags(settings.get("custom_hashtags", ""))
    ai = [t for t in merged_tags(settings, s) if t.lower() not in [m.lower() for m in mine]
          and t.lower() not in ("#shorts", "#youtubeshorts")]
    tags = mine + ai[:4]
    for extra in ("#fyp", "#minecraft"):
        if extra not in [t.lower() for t in tags]:
            tags.append(extra)
    return tags[:9]


def caption(settings, s):
    return f"{(s.get('tiktok_caption') or s['title']).strip()} {' '.join(tiktok_tags(settings, s))}".strip()


def run(ctx):
    p = ctx.project
    cfg = p.settings["effects"]["tiktok"]
    if not cfg["enabled"]:
        p.set_step("export", "running", "TikTok export is off (enable it in Effects)", 1)
        return
    out_dir = p.step_dir("export")
    render_dir, sub_dir = p.step_dir("render"), p.step_dir("subtitles")
    shorts = [s for s in p.data["shorts"] if s.get("render") == "done"]
    tr = load_transcript(p) if cfg["hook_variant"] else None
    lines = []
    for n, s in enumerate(shorts):
        ctx.check()
        name = short_name(s["index"])
        stem = f"{s['index']:02d}_{_slug(s['title'])}"
        out = out_dir / f"{stem}.mp4"
        variant = cfg["hook_variant"] and s.get("tiktok_hook") and p.settings["effects"]["hook"]["enabled"]
        if not out.is_file():
            p.set_step("export", "running", f"TikTok {n + 1}/{len(shorts)}", n / len(shorts))
            if variant:
                hk = hook_for(p, s, s["tiktok_hook"], min(1.8, p.settings["effects"]["hook"]["duration"]))
                ass = build_ass(short_words(p, tr, s), effective_style(p.settings), hk, s.get("keywords"))
                (sub_dir / f"{name}_tt.ass").write_text(ass, encoding="utf-8")
                tmp_out = out_dir / f"{stem}.mp4"
                render_short(ctx, p, s, f"{name}_tt.ass", tmp_out, "export", n, len(shorts))
            else:
                shutil.copy2(render_dir / f"{name}.mp4", out)
        (out_dir / f"{stem}.txt").write_text(caption(p.settings, s) + "\n", encoding="utf-8")
        p.set_short(s["index"], tiktok=f"{stem}.mp4", tiktok_text=caption(p.settings, s))
        lines.append(f"{stem}.mp4\n{caption(p.settings, s)}\n")
    (out_dir / "captions.txt").write_text("\n".join(lines), encoding="utf-8")
    p.set_step("export", "running", f"{len(shorts)} videos ready in 07_tiktok", 1)
