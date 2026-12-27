"""ClipSmith - local web server. Run: python app.py  ->  http://127.0.0.1:5000"""
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory

import urllib.error
import urllib.request

from pipeline import analyze, editor, metadata, render
from pipeline.media import Context, gpu_available, probe
from pipeline.project import (DEFAULT_SETTINGS, DEFAULTS_VERSION, FONTS_DIR, META_KEYS, SETTING_STEP, STEPS,
                              STEP_DIRS, Project, delete_preset, list_projects, load_presets, load_prefs,
                              merge_settings, next_number, project_folder, projects_dir, save_preset, save_prefs,
                              setting_diffs)
from pipeline.subtitles import effective_style, overlays_for
from pipeline.runner import run_pipeline

VERSION = "0.7.0"
ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)

_projects = {}   # id -> Project (shared lock/state)
_workers = {}    # id -> (thread, Context)
_reg_lock = threading.Lock()


def get_project(pid):
    with _reg_lock:
        if pid not in _projects:
            try:
                p = Project.open(pid)
            except FileNotFoundError:
                abort(404, f"Unknown project {pid}")
            if not is_running(pid):
                p.recover()
            _projects[pid] = p
        return _projects[pid]


def is_running(pid):
    w = _workers.get(pid)
    return bool(w and w[0].is_alive())


def err(msg, code=400):
    return jsonify({"error": msg}), code


@app.before_request
def local_only():
    """Other websites must not reach this local app (it knows your API key): check host name and origin."""
    host = request.host.rsplit(":", 1)[0]
    origin = request.headers.get("Origin")
    if host not in ("127.0.0.1", "localhost") or (origin and origin != f"http://{request.host}"):
        return err("ClipSmith only answers to pages opened from http://127.0.0.1", 403)


# ---- static ---------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(ROOT / "web", "index.html")


@app.get("/files/<pid>/<path:rel>")
def files(pid, rel):
    return send_from_directory(get_project(pid).dir.resolve(), rel, conditional=True)


@app.get("/api/projects/<pid>/source")
def source_video(pid):
    """The original video, for the player in the short editor."""
    try:
        return send_file(get_project(pid).source_path().resolve(), conditional=True)
    except (OSError, RuntimeError):
        return err("Source video not found", 404)


# ---- config / fonts -------------------------------------------------------
_font_cache = []


def font_families():
    if _font_cache:
        return _font_cache
    names = set()
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    n = winreg.EnumValue(k, i)[0].split(" (")[0]
                    for suf in (" Bold Italic", " Bold", " Italic", " Regular"):
                        n = n.removesuffix(suf)
                    names.add(n)
        else:
            out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True).stdout
            for line in out.splitlines():
                names.add(line.split(",")[0].strip())
    except Exception:
        pass
    try:  # fonts dropped into ./fonts
        from fontTools.ttLib import TTFont
        for f in FONTS_DIR.glob("*"):
            if f.suffix.lower() in (".ttf", ".otf"):
                names.add(TTFont(str(f), lazy=True)["name"].getBestFamilyName())
    except Exception:
        pass
    names.discard("")
    _font_cache.extend(sorted(names) or ["Arial", "Impact", "Verdana"])
    return _font_cache


@app.get("/api/config")
def config():
    return jsonify({"defaults": DEFAULT_SETTINGS, "steps": STEPS, "fonts": font_families(), "version": VERSION})


@app.get("/api/prefs")
def get_prefs():
    prefs = load_prefs()
    return jsonify({"api_key": prefs.get("api_key", ""), "discord_webhook": prefs.get("discord_webhook", ""),
                    "discord_mode": prefs.get("discord_mode", "full"), "encoder": prefs.get("encoder", "auto"),
                    "projects_dir": prefs.get("projects_dir", ""), "projects_dir_now": str(projects_dir())})


@app.get("/api/gpu")
def gpu():
    return jsonify({"available": gpu_available()})


WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/",
                    "https://ptb.discord.com/api/webhooks/", "https://canary.discord.com/api/webhooks/")


@app.post("/api/prefs")
def set_prefs():
    """Save the Gemini API key / Discord webhook locally (plain text in user_prefs.json); empty string forgets it."""
    body = request.json or {}
    fields = {}
    if "api_key" in body:
        fields["api_key"] = (body.get("api_key") or "").strip()
    if "discord_webhook" in body:
        hook = (body.get("discord_webhook") or "").strip()
        if hook and not hook.startswith(WEBHOOK_PREFIXES):
            return err("That is not a Discord webhook URL (Server Settings > Integrations > Webhooks > Copy URL)")
        fields["discord_webhook"] = hook
    if body.get("discord_mode") in ("full", "question"):
        fields["discord_mode"] = body["discord_mode"]
    if body.get("encoder") in ("auto", "cpu"):
        fields["encoder"] = body["encoder"]
    if "projects_dir" in body:
        folder = (body.get("projects_dir") or "").strip().strip('"')
        if folder:
            path = Path(folder)
            if not path.is_absolute():
                return err("Enter the full path of the folder, e.g. D:\\ClipSmith projects")
            try:
                path.mkdir(parents=True, exist_ok=True)
                test = path / ".clipsmith_test"
                test.write_text("ok", encoding="utf-8")
                test.unlink()
            except OSError as e:
                return err(f"Cannot write to that folder: {e}")
        fields["projects_dir"] = folder
    save_prefs(**fields)
    return jsonify({"ok": True})


@app.post("/api/models")
def models():
    key = ((request.json or {}).get("api_key") or load_prefs().get("api_key", "")).strip()
    if not key:
        return err("API key required")
    try:
        return jsonify({"models": analyze.list_models(key)})
    except Exception as e:
        return err(f"Could not list models: {str(e)[:300]}")


# ---- projects -------------------------------------------------------------
@app.get("/api/projects")
def projects():
    return jsonify(list_projects())


@app.post("/api/projects")
def create_project():
    """multipart: name, (file | path), optional settings JSON."""
    name = (request.form.get("name") or "").strip() or "My project"
    link = (request.form.get("path") or "").strip().strip('"')
    up = request.files.get("file")
    if not up and not link:
        return err("Choose a video file or enter a path")
    if link and not Path(link).is_file():
        return err(f"File not found: {link}")
    p = Project.create(name, json.loads(request.form.get("settings") or "{}"))
    try:
        if up:
            ext = Path(up.filename or "video.mp4").suffix or ".mp4"
            dest = p.step_dir("ingest") / f"source{ext}"
            up.save(dest)
            p.data["source"] = {"mode": "upload", "path": f"{STEP_DIRS['ingest']}/{dest.name}",
                                "original_name": up.filename}
        else:
            p.data["source"] = {"mode": "link", "path": str(Path(link).resolve()), "original_name": Path(link).name}
        p.data["source"].update(probe(p.source_path()))
        p.set_step("ingest", "done", "Source ready", 1)
    except Exception as e:
        shutil.rmtree(p.dir, ignore_errors=True)
        return err(str(e))
    _projects[p.data["id"]] = p
    return jsonify({**p.data, "folder": str(p.dir)})


@app.post("/api/projects/open")
def open_project_file():
    """Resume from an uploaded project.json (matched to its folder in ./projects)."""
    up = request.files.get("file")
    if not up:
        return err("No file")
    try:
        pid = json.loads(up.read().decode("utf-8"))["id"]
    except Exception:
        return err("Not a valid project.json")
    if project_folder(pid) is None:
        return err(f"Project folder '{pid}' not found in the projects folder")
    return project_info(pid)


@app.get("/api/projects/<pid>")
def project_info(pid):
    p = get_project(pid)
    return jsonify({**p.data, "running": is_running(pid), "folder": str(p.dir)})


@app.patch("/api/projects/<pid>/settings")
def update_settings(pid):
    p = get_project(pid)
    if is_running(pid):
        return err("Project is running - cancel it first", 409)
    new = request.json or {}
    with p.lock:
        old = json.loads(json.dumps(p.settings))
        merge_settings(p.settings, new)
        changed_all = setting_diffs(old, p.settings)
        changed = [k for k in changed_all if SETTING_STEP[k]]
        if "series" in changed and not old["series"]["enabled"] and not p.settings["series"]["enabled"]:
            changed.remove("series")  # the tag is not on screen: only titles change
        reset = None
        if changed:
            reset = min((SETTING_STEP[k] for k in changed), key=STEPS.index)
            # only redo a step if it had already produced something
            if p.step_status(reset) == "pending" and not any(
                    p.step_status(s) != "pending" for s in STEPS[STEPS.index(reset):] if s != "ingest"):
                reset = None
            else:
                p.reset_from(reset)
        p.save()
        if any(k in changed_all for k in META_KEYS):
            metadata.write(p)
        save_prefs(settings=p.settings, defaults_version=DEFAULTS_VERSION)  # new projects start from these
    return jsonify({"reset_from": reset, "project": p.data})


@app.post("/api/projects/<pid>/start")
def start(pid):
    p = get_project(pid)
    if is_running(pid):
        return err("Already running", 409)
    api_key = ((request.json or {}).get("api_key") or load_prefs().get("api_key", "")).strip()
    ctx = Context(p, api_key)
    t = threading.Thread(target=run_pipeline, args=(ctx,), daemon=True)
    _workers[pid] = (t, ctx)
    t.start()
    return jsonify({"ok": True})


# ---- single shorts ----------------------------------------------------------
@app.get("/api/projects/<pid>/shorts/<int:index>")
def short_details(pid, index):
    try:
        return jsonify(editor.details(get_project(pid), index))
    except (ValueError, OSError) as e:
        return err(str(e), 404)


@app.patch("/api/projects/<pid>/shorts/<int:index>")
def short_edit(pid, index):
    p = get_project(pid)
    if is_running(pid):
        return err("Project is running - cancel it first", 409)
    try:
        redo = editor.edit(p, index, request.json or {})
    except (ValueError, TypeError, OSError) as e:
        return err(str(e))
    metadata.write(p)
    return jsonify({"redo": redo, "project": p.data})


@app.post("/api/projects/<pid>/spares")
def spare_use(pid):
    """{spare: position, index: slot to replace} - without index the spare is added as a new short."""
    p = get_project(pid)
    if is_running(pid):
        return err("Project is running - cancel it first", 409)
    body = request.json or {}
    try:
        index = editor.use_spare(p, body.get("spare"), body.get("index"))
    except ValueError as e:
        return err(str(e))
    metadata.write(p)
    return jsonify({"index": index, "project": p.data})


@app.post("/api/projects/<pid>/more")
def find_more(pid):
    """Ask Gemini for more moments that skip everything already used, then finish them as new shorts."""
    p = get_project(pid)
    if is_running(pid):
        return err("Already running", 409)
    if not p.data["shorts"]:
        return err("Process the project first")
    try:
        count = max(1, min(20, int((request.json or {}).get("count", 5))))
    except (TypeError, ValueError):
        return err("How many shorts?")
    with p.lock:
        p.data["more"] = count
        p.set_step("analyze", "pending", "", 0)
    return start(pid)


@app.get("/api/next_number")
def series_next():
    return jsonify({"next": next_number(request.args.get("name", ""), request.args.get("exclude"))})


@app.post("/api/projects/<pid>/cancel")
def cancel(pid):
    w = _workers.get(pid)
    if w and w[0].is_alive():
        w[1].stop()
    return jsonify({"ok": True})


@app.post("/api/projects/<pid>/preview")
def preview(pid):
    p = get_project(pid)
    body = request.json or {}
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    merge_settings(merged, {"style": body.get("style", {}), "format": body.get("format"), "crop_x": body.get("crop_x", 50)})
    merge_settings(merged, {"effects": {"hook": body.get("hook") or {}}, "layout": body.get("layout") or {},
                            "series": body.get("series") or {}})
    fmt = body.get("format") if body.get("format") in ("fit", "square", "fill") else p.settings["format"]
    hk = merged["effects"]["hook"]
    hook = {"text": "WAIT FOR IT", "duration": 5, "size": hk["size"], "color": hk["color"],
            "y": hk["y_percent"]} if hk["enabled"] else None
    try:
        ov = [o for o in overlays_for(merged, 1, 10) if o["end"] - o["start"] > 5]  # series tag only
        png = render.preview_png(p, effective_style(merged), fmt, merged["crop_x"], hook, merged["layout"], ov)
    except Exception as e:
        return err(str(e), 500)
    return Response(png, mimetype="image/png")


@app.get("/api/projects/<pid>/frame")
def frame(pid):
    p = get_project(pid)
    try:
        return Response(render.frame_png(p), mimetype="image/png")
    except Exception as e:
        return err(str(e), 500)


@app.post("/api/projects/<pid>/discord")
def post_discord(pid):
    """Post one short to the Discord channel of the saved webhook: title, question and YouTube link, or (mode
    "question", for servers where a bot already announces uploads) only the question."""
    p = get_project(pid)
    body = request.json or {}
    prefs = load_prefs()
    hook, only_question = prefs.get("discord_webhook", ""), prefs.get("discord_mode") == "question"
    if not hook:
        return err("Add your Discord webhook URL in step Shorts > Channel and links first")
    url = (body.get("url") or "").strip()
    if (url or not only_question) and not url.startswith(("https://youtube.com/", "https://www.youtube.com/", "https://youtu.be/",
                           "https://m.youtube.com/")):
        return err("Paste the YouTube link of this short first")
    s = next((x for x in p.data["shorts"] if x["index"] == body.get("index")), None)
    if not s:
        return err("Unknown short", 404)
    text = f"**{s.get('yt_title') or s['title']}**\n"
    if s.get("question"):
        text += f"{s['question']}\n"
    if only_question:
        if not s.get("question"):
            return err("This short has no question yet - add one with Edit")
        text = f"**{s['title']}**\n{s['question']}" + (f"\n<{url}>" if url else "")  # <...> = no second embed
    else:
        text += url
    req = urllib.request.Request(hook, data=json.dumps({"content": text[:1900]}).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "ClipSmith"})
    try:
        urllib.request.urlopen(req, timeout=15).close()
    except urllib.error.HTTPError as e:
        return err(f"Discord refused the post (HTTP {e.code}). Check the webhook URL.", 502)
    except Exception as e:
        return err(f"Could not reach Discord: {str(e)[:200]}", 502)
    p.set_short(s["index"], yt_url=url or s.get("yt_url", ""), discord_posted=True)
    return jsonify({"ok": True, "project": p.data})


@app.get("/api/presets")
def presets_list():
    return jsonify(load_presets())


@app.post("/api/presets")
def presets_save():
    body = request.json or {}
    try:
        save_preset(body.get("name"), body.get("settings") or {})
    except ValueError as e:
        return err(str(e), 400)
    return jsonify(load_presets())


@app.delete("/api/presets/<name>")
def presets_delete(name):
    delete_preset(name)
    return jsonify(load_presets())


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    print(f"ClipSmith {VERSION} running at http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, threaded=True)
