"""Upload text for every finished short: YouTube title, description (with episode + Discord links and hashtags),
pinned-comment question and a short checklist. Stored on each short and saved as short_XX.txt."""
from .project import format_title, merged_tags, short_name


def description(settings, s):
    parts = [(s.get("description") or s.get("reason") or "").strip()]
    links = []
    if settings.get("episode_url", "").strip():
        links.append(f"Full episode: {settings['episode_url'].strip()}")
    if settings.get("discord_url", "").strip():
        links.append(f"Join the Discord: {settings['discord_url'].strip()}")
    if links:
        parts.append("\n".join(links))
    tags = " ".join(merged_tags(settings, s))
    if tags:
        parts.append(tags)
    return "\n\n".join(p for p in parts if p)


def checklist(settings):
    items = []
    if settings.get("episode_url", "").strip():
        items.append("Set 'Related video' to the full episode (YouTube Studio > Details).")
    else:
        items.append("Set 'Related video' to the full episode (add its link in ClipSmith to put it in the description).")
    if settings["effects"]["cover"]["enabled"]:
        items.append("Upload the cover image (short_XX_cover.jpg).")
    items.append("Pin the question below as the first comment.")
    if settings.get("discord_url", "").strip():
        items.append("Share the short in Discord (Post to Discord button in ClipSmith).")
    return items


def write(p):
    """Refresh title/description/question of every rendered short; write the .txt files if enabled."""
    st = p.settings
    out_dir = p.step_dir("render")
    with p.lock:
        for s in p.data["shorts"]:
            s["yt_title"] = format_title(st, s)
            s["yt_description"] = description(st, s)
        p.save()
    if not st["effects"]["metadata"]["enabled"]:
        return
    for s in p.data["shorts"]:
        if s.get("render") != "done":
            continue
        text = f"TITLE\n{s['yt_title']}\n\nDESCRIPTION\n{s['yt_description']}\n"
        if s.get("question"):
            text += f"\nPINNED COMMENT\n{s['question']}\n"
        text += "\nCHECKLIST\n" + "\n".join(f"- {c}" for c in checklist(st)) + "\n"
        (out_dir / f"{short_name(s['index'])}.txt").write_text(text, encoding="utf-8")
