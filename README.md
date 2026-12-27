# ClipSmith

[![Latest release](https://img.shields.io/github/v/release/sho310gh/clipsmith)](https://github.com/sho310gh/clipsmith/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)

**Turn a long Minecraft video into ready-to-upload YouTube Shorts, automatically.**

ClipSmith runs in your browser on your own computer. You give it a long video, an AI (Google Gemini) picks the most
viral moments, and ClipSmith cuts them into vertical 1080x1920 Shorts with animated subtitles, a hook title, a whoosh
intro, punch-in zooms, a seamless loop and more. It also writes the title, description (with your episode and Discord
links), hashtags and a pinned-comment question for each Short.

It is built around how YouTube Shorts are ranked: viewers decide in the first second or two whether to swipe away, and
how much of a Short they watch (and whether it loops) decides how far it is pushed. So ClipSmith starts every Short on
its strongest line, keeps it short, cuts dead air and makes the ending flow back into the start.

![Shorts settings](docs/screenshots/1-shorts.jpg)

## What's new in v0.7

- **Edit any Short:** change its start, end, title, hook or captions and re-render only that one. Gemini suggests three
  title + hook options per Short.
- **Spare moments and Find more:** swap a weak Short for a spare one, or ask for more moments that skip everything used.
- **Better picks:** shouting and loud moments are measured on your computer and marked in the text Gemini reads.
- **Cover images**, a **square layout** with bigger gameplay, and **series numbers** that continue across episodes.
- **Fixed:** the loop no longer repeats the first syllable, silence trimming works with game sound in the background, and
  all texts sit where YouTube does not cover them.

All changes: [CHANGELOG.md](CHANGELOG.md) and [releases](https://github.com/sho310gh/clipsmith/releases).

## What it does

1. **Transcribes** your video locally (word-level timestamps, [faster-whisper](https://github.com/SYSTRAN/faster-whisper)).
2. **Finds the viral moments.** The transcript text is sent to Gemini with a prompt tuned for Minecraft
   (clutch saves, fails, chaotic banter, big reveals, strong reactions). It picks the best N moments that fit your length range,
   starting each one on a line that grabs attention, and ranks them by viral score and hook strength.
3. **Cuts** each moment, optionally trimming dead air.
4. **Styles** it: vertical layout, subtitles, effects.
5. **Renders** the finished Shorts and saves every step in its own folder, so an interrupted run can be resumed.

### Features

| | |
|---|---|
| **Amount and length** | Choose how many Shorts (e.g. 10 or 15) and the min/max length (default 15-40 s). The AI picks the length of each moment inside that range. |
| **Edit any Short** | Change start, end, title, hook, captions, description, question or cover frame of one Short and re-render only that one. Three AI title + hook options to click. |
| **Spare moments** | Extra moments Gemini liked are kept: add one, or swap it with a weak Short. **Find more moments** asks again and skips everything already used. |
| **Three formats** | *Fit + blurred*: video at full width over a zoomed, blurred copy of itself. *Square + blurred*: bigger gameplay (56% of the height instead of 32%). *Fill height*: zoomed so the whole height is filled (with a crop-position slider). |
| **Subtitle styler** | Font, size, bold, uppercase, colors, spoken-word highlight, words per line, outline, drop shadow, position, with a live preview rendered by the same engine as the final video. |
| **Whoosh + instant intro** | The Short starts on frame 1 with a whoosh and a quick zoom settle (no fade). Fade from black or a white flash are optional. |
| **Hook title card** | AI-written 3-6 word text, readable from the very first frame. |
| **Punch-in zooms** | Quick zooms on the funniest or loudest moments (AI picks + loudness peaks) with a thud sound. |
| **Seamless loop** | The last moment blends into the first frame, picture and sound, so the replay has no visible jump. The AI also prefers endings that flow back into the opening line. |
| **Trim silences** | Cuts pauses between words unless something loud happens in them. Quiet game sound or music does not block a cut. |
| **Normalize loudness** | Evens out voice vs game volume. |
| **AI upload text** | Title (with your title format), description with episode link, Discord link and hashtags, a pinned-comment question and a short checklist, shown in the app and saved as a `.txt`. |
| **Episode + Discord links** | Your full-episode link and Discord invite go into every description; the checklist reminds you to set the full episode as the Short's *Related video*. |
| **Post to Discord** | Paste the Short's YouTube link and post it (title, question, link) to your Discord channel through a webhook. If a bot already announces your uploads, switch it to send only the question. |
| **Cover image** | A 1080x1920 picture per Short from its best frame with the hook in big letters. |
| **Safe zone view** | The preview shades the areas YouTube covers with buttons and text. |
| **Series tag** | A small "WYRD EP8 #3" text at the top of every Short, and an optional title format like `{title} \| {series} #{n}`. **Continue from my last project** carries the numbers on to the next episode. |
| **"Full episode" end text** | Optional text in the last seconds that points at the Related video link. |
| **Keyword emphasis** | Gemini picks the key words of each Short; they get their own color and size in the captions. |
| **Glossary** | List player names, servers and mods. Whisper and Gemini get them as hints and near-miss caption words are corrected. |
| **Custom hashtags** | Your own hashtags (e.g. `#wyrdcraft`) are added to every short, the upload text and the Reels caption. |
| **Presets** | Save subtitle style, effects, format and layout under a name (built-in: Clean, Hype, Chill) and reuse it. |
| **Cold-open teaser** | Replays the most shocking 2-3 seconds before longer Shorts start (default: 30 s and up), with a softer whoosh into the real beginning. |
| **Gameplay + facecam layout** | Gameplay on top, your facecam below (drag a box around it), captions on the seam. |
| **Export for Reels** | Ready-to-upload `07_reels/` folder for Instagram and Facebook Reels: the same videos (no watermark) with captions and 3-5 hashtags, without `#shorts`. |
| **Resumable projects** | Every step is saved; reopen a project (or its `project.json`) and continue where it stopped. |
| **Remembers your setup** | Your API key and last-used settings are saved for the next session. |

Every effect is optional and can be switched on or off.

![Effects](docs/screenshots/3-effects.jpg)

## Requirements

- **Python 3.10 or newer** (3.10-3.12 recommended)
- **ffmpeg 4.4 or newer** with libass (standard builds include it)
- **A Gemini API key**, free to create (see below)
- Optional: an NVIDIA GPU for much faster transcription and for video encoding (CPU works, just slower)

Developed and used on Windows; the processing pipeline was also tested on Linux. macOS should work but is untested.

## Get a Gemini API key

ClipSmith uses Google's Gemini AI to decide which moments are worth turning into Shorts, so it needs an API key.

1. Go to **[aistudio.google.com](https://aistudio.google.com)** and sign in with your Google account.
2. Accept the terms and confirm your region if asked (the API is not available in every country).
3. Click **Get API key** in the left sidebar (or open [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)).
4. Click **Create API key**. Use a new project (the default) or an existing one.
5. **Copy the key.** It starts with `AIza`.
6. Paste it into ClipSmith (step *Shorts* -> *Gemini API key*) and click **Load models**.

Good to know:

- **Cost:** creating a key is free, and the Flash-family models have a free tier with rate limits (no billing needed). Limits
  and model availability change, so check your AI Studio dashboard. ClipSmith needs roughly one request per video
  (a few for very long videos). If you link a billing account, the project moves to the paid tier and usage is charged.
- **Privacy:** on the free tier Google may use your prompts to improve its products, and in the EEA, Switzerland and the UK
  free keys may be limited to your own testing. Only the **transcript text** is sent to Gemini; your video and audio never leave your computer.
- **Keep the key secret.** ClipSmith saves it in `user_prefs.json` on your computer (plain text, excluded from Git).
  Never post it or commit it. Use **Forget key** in the app to remove it.
- **Model choice:** a Flash model such as `gemini-3.8-flash` is plenty for this job. Click **Load models** to see what your key can use.
  If a model is overloaded (HTTP 503), ClipSmith waits and retries, then falls back to another model automatically.

## Install and run

Get the code: download the ZIP of the [latest release](https://github.com/sho310gh/clipsmith/releases/latest) and unzip it,
or `git clone https://github.com/sho310gh/clipsmith.git` (update later with `git pull`).

**Install ffmpeg first** and check that `ffmpeg -version` works in a new terminal:

| System | Command |
|---|---|
| Windows | `winget install ffmpeg` |
| macOS | `brew install ffmpeg` |
| Debian/Ubuntu | `sudo apt install ffmpeg` |

**Windows:** double-click `run.bat`. The first run creates a virtual environment and installs everything (a few minutes).

**macOS / Linux:** `bash run.sh`

**Manual:**

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:5000** in your browser.

The first transcription downloads the Whisper model (the default `small` is roughly 0.5 GB; `large-v3` is several GB).

> **Tip:** keep your projects outside Google Drive, OneDrive or Dropbox. Sync clients lock files while uploading and
> would try to sync gigabytes of video. Set another folder in step *Source* > *Projects folder*.

**Optional NVIDIA GPU speed-up:** `pip install -r requirements-gpu.txt` (about 1 GB). Without it, or if the GPU libraries are
missing, ClipSmith automatically falls back to CPU. To skip the GPU attempt, set the environment variable `WHISPER_DEVICE=cpu`.

Video encoding uses the NVIDIA card by itself when ffmpeg supports it, and falls back to the processor. Switch it off in step *Process*.

## How to use it

The app is a five-step wizard.

1. **Source.** Create a project: upload your video, or paste the path of a file on your computer (faster for big videos, nothing is copied).
   Or resume an earlier project from the list, or by choosing its `project.json`.
2. **Shorts.** Enter your Gemini API key, click **Load models** and pick one. Set the number of Shorts, the min/max length, the format, the
   Whisper model and the spoken language.
3. **Style.** Adjust the subtitles. The phone preview updates live.
4. **Effects.** Switch on the effects you want and tune them.
5. **Process.** Click **Start processing**. Progress is shown per step. You can cancel at any time and **Resume** later.
   When it finishes, preview each Short, download it, and copy its title, description and hashtags.

6. **Improve.** Use **Edit this short** to fix a cut, hook or caption, swap in a spare moment, or press **Find more moments**.
   Then press **Render changes**: finished Shorts that you did not touch stay as they are.

![Results](docs/screenshots/4-results.jpg)

![Short editor](docs/screenshots/5-editor.jpg)

Changing settings after a run only redoes what is needed. For example, changing the subtitle style re-renders the Shorts but does not
transcribe or ask Gemini again.

![Subtitle styler](docs/screenshots/2-style.jpg)

## Where your files go

Everything for a project lives in `projects/<name>-<id>/` (or in the projects folder you chose):

```
project.json        settings and progress (open this to resume)
01_source/          your video (only if you uploaded it)
02_transcript/      transcript with word timestamps
03_analysis/        what Gemini picked (segments.json + raw replies)
04_cuts/            the raw cut of each moment
05_subtitles/       .ass (styled) and .srt subtitle files
06_shorts/          the finished Shorts (.mp4), covers (.jpg) and upload texts (.txt)
07_reels/           (optional) videos + captions ready for Instagram / Facebook Reels
```

The finished Shorts are 1080x1920, H.264 video and AAC audio.

## Customize

- **What counts as viral:** edit `VIRAL_PROMPT` in `pipeline/analyze.py`. It is written for Minecraft but works for other gameplay.
- **Sounds:** the whoosh and thud are generated on first use as `sfx/whoosh.wav` and `sfx/pop.wav`. Replace them with your own files.
- **Fonts:** drop `.ttf` or `.otf` files into `fonts/` and restart. They appear in the font box.
- **Presets:** your own presets are saved in `presets.json` (excluded from Git).
- **Defaults:** your last-used settings are stored in `user_prefs.json` and become the defaults for new projects.

## Troubleshooting

| Problem | Fix |
|---|---|
| `503 UNAVAILABLE` / "high demand" from Gemini | Google's servers are busy. ClipSmith retries and switches model automatically; if it still fails, wait a few minutes and press **Resume** (finished steps are kept) or pick another model. |
| `cublas64_12.dll is not found` | Your GPU libraries are missing. ClipSmith falls back to CPU by itself. For GPU speed run `pip install -r requirements-gpu.txt`. |
| `[WinError 5] Access is denied` on `project.json` | A sync client or antivirus is locking the file. Choose a projects folder outside Google Drive/OneDrive/Dropbox. |
| `ffmpeg` not found | Install ffmpeg and open a new terminal so it is on your PATH. |
| Gemini says the key is invalid | Re-copy the key from AI Studio, then click **Forget key** and paste it again. |
| "Cache entry deserialization failed" during install | A harmless pip warning. `pip cache purge` clears it. |
| Trimmed Short is shorter than the minimum | Silence trimming removes time. Turn it off or lower the minimum length. |

## Posting

ClipSmith does not upload for you. YouTube locks videos uploaded through the API to private unless the app has passed
Google's compliance audit, so every user would need their own audited app. Upload the Shorts from `06_shorts/` in YouTube
Studio and copy the title, description and pinned comment from the app (or the `.txt`). Then:

1. Set **Related video** to the full episode (YouTube Studio > Details). It is the clickable link under a Short; links in
   Shorts comments are not clickable.
2. Upload the cover image and pin the question as the first comment.
3. Paste the Short's link into ClipSmith and press **Post to Discord** (needs a webhook: Discord > Server Settings >
   Integrations > Webhooks > New Webhook > Copy URL, then paste it in step *Shorts* > *Channel and links*).

For Instagram and Facebook Reels, enable **Export for Reels** and upload the files from `07_reels/` with the caption from
the matching `.txt`.

## Limitations

- The AI judges moments from **what is said**, plus how loud it is, so quiet moments with no commentary are less likely to be picked.
- Word timing comes from Whisper and can be slightly off on noisy audio. A bigger Whisper model is more accurate but slower.
- The effects are tuned by feel; use the toggles and sliders to match your style.

## Development

`pip install -r requirements-dev.txt`, then `python -m pytest`. The tests need ffmpeg, use generated videos and never touch your
projects or settings.

## Credits and license

Inspired by [ViralCutter](https://github.com/RafaelGodoyEbert/ViralCutter). Built with [Flask](https://flask.palletsprojects.com/),
[faster-whisper](https://github.com/SYSTRAN/faster-whisper), [FFmpeg](https://ffmpeg.org/) and the
[Google Gen AI SDK](https://github.com/googleapis/python-genai).

Released under the [MIT License](LICENSE).

ClipSmith is an independent project. It is not affiliated with or endorsed by Mojang, Microsoft, Google or YouTube.
Minecraft is a trademark of Mojang AB.
