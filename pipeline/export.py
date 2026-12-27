"""Step 7: cover images, and (optional) a ready-to-upload folder for Instagram and Facebook Reels - numbered videos,
a caption file per video and one combined captions.txt. The videos are the finished shorts (no re-render, no watermark)."""
import re
import shutil

from . import covers, metadata
from .project import custom_tags, merged_tags, short_name

YT_ONLY = ("#shorts", "#youtubeshorts", "#ytshorts")


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32] or "short"


def reels_tags(settings, s):
    """3-5 focused hashtags work best on Reels: yours first, then the AI ones, without YouTube-only tags."""
    mine = custom_tags(settings.get("custom_hashtags", ""))
    ai = [t for t in merged_tags(settings, s)
          if t.lower() not in [m.lower() for m in mine] and t.lower() not in YT_ONLY]
    tags = mine + ai
    if "#minecraft" not in [t.lower() for t in tags]:
        tags.append("#minecraft")
    return tags[:5]


def caption(settings, s):
    lines = [s["title"].strip()]
    if s.get("question"):
        lines.append(s["question"].strip())
    if settings.get("episode_url", "").strip():
        lines.append("Full episode on YouTube (link in bio)")
    lines.append(" ".join(reels_tags(settings, s)))
    return "\n\n".join(lines)


def run(ctx):
    p = ctx.project
    metadata.write(p)  # titles and texts may have been edited since the last render
    msg = ""
    if p.settings["effects"]["cover"]["enabled"]:
        for n, s in enumerate(p.data["shorts"]):
            ctx.check()
            p.set_step("export", "running", f"Cover {n + 1}/{len(p.data['shorts'])}", n / len(p.data["shorts"]) / 2)
            covers.make(p, s)
        msg = f"{len(p.data['shorts'])} covers ready"
    if not p.settings["effects"]["reels"]["enabled"]:
        p.set_step("export", "running", msg or "Covers and Reels export are off (enable them in Effects)", 1)
        return
    out_dir = p.step_dir("export")
    render_dir = p.step_dir("render")
    shorts = [s for s in p.data["shorts"] if s.get("render") == "done"]
    lines = []
    for n, s in enumerate(shorts):
        ctx.check()
        stem = f"{s['index']:02d}_{_slug(s['title'])}"
        out = out_dir / f"{stem}.mp4"
        p.set_step("export", "running", f"Reels {n + 1}/{len(shorts)}", n / max(1, len(shorts)))
        if not out.is_file():
            shutil.copy2(render_dir / f"{short_name(s['index'])}.mp4", out)
        text = caption(p.settings, s)
        (out_dir / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
        p.set_short(s["index"], reels=f"{stem}.mp4", reels_text=text)
        lines.append(f"{stem}.mp4\n{text}\n")
    (out_dir / "captions.txt").write_text("\n".join(lines), encoding="utf-8")
    p.set_step("export", "running", (msg + ", " if msg else "") + f"{len(shorts)} videos ready in 07_reels", 1)
