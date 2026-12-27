# Changelog

## v0.7.0 (2026-12-27)

Fix a weak Short instead of living with it: every Short can now be edited, swapped or extended with more moments.

## New
- **Short editor:** change start, end, title, hook, captions, description, question and cover frame of one Short. Only that Short is rendered again.
- **Three title + hook options** per Short from Gemini, one click to use.
- **Spare moments:** good moments that did not make the cut are kept. Add one or swap it with a weak Short.
- **Find more moments:** asks Gemini again and skips everything already used. Finished Shorts are never touched.
- **Loudness marks:** shouting and loud moments are measured locally and marked in the transcript for Gemini. No audio or video is uploaded.
- **Square + blurred format:** gameplay fills 56% of the height instead of 32%.
- **Cover image** per Short (best frame + hook), saved as `short_XX_cover.jpg`.
- **Series numbers across episodes:** set the first number or press *Continue from my last project*.
- **Safe zone view** in the preview, and a **projects folder** you can choose.
- **NVIDIA encoding** when available, with automatic fallback to the processor.
- **Post to Discord** can send only the question, for servers where a bot already announces uploads.
- Automated tests.

## Changed
- Text positions moved into the area YouTube leaves free: captions 61%, hook and end text 24%, series tag 16.5%. Positions you chose yourself are kept.
- Silence trimming: default pause is now 0.7 s and never removes more than 40% of a clip.

## Fixed
- Seamless loop repeated the first syllable on replay. The end now blends into the sound right before the start.
- Trim silences did nothing when game sound or music was in the background.
- `project.json` was rewritten at every progress update, which kept cloud sync clients busy.
- `run.bat` and `run.sh` now install new requirements after an update.
- The app refuses requests from other websites.

## Upgrade
Run `git pull` (or download the ZIP below), then start ClipSmith as usual. The first start checks the requirements again, which can take a few minutes. Existing projects keep their settings. The loop fix needs a new cut, so it applies to new projects and to Shorts whose start or end you change.

## v0.6.0 (2026-12-05)

YouTube-first update: built around how Shorts are ranked (swipe-away in the first seconds, watch percentage, loops), plus tools to turn viewers into subscribers and Discord members. TikTok support is removed.

## New
- **Instant start:** Shorts begin on frame 1 with a whoosh and a quick zoom settle (no fade from black); the hook text is readable from the first frame.
- **Smarter picks:** the AI starts each Short on its strongest line, fits the length to the moment, prefers endings that flow back into the start and ranks moments by viral score + hook strength.
- **Seamless loop:** the last moment blends into the first frame, picture and sound.
- **Channel and links:** full-episode and Discord links in every description, plus a checklist reminding you to set the full episode as the Short's *Related video*.
- **Pinned-comment question:** Gemini writes one question per Short for the comments and Discord.
- **Post to Discord:** paste a Short's YouTube link and post it to your server through a webhook.
- **Series tag + title format:** e.g. `WYRD EP8 #3` at the top and `{title} | {series} #{n}` as the title.
- **"Full episode" end text** (optional) pointing at the Related video link.
- **Instagram + Facebook Reels export** (`07_reels/`): same videos, no watermark, Reels captions with 3-5 hashtags.
- The version number is shown in the app header.

## Changed
- New defaults: 15-40 s Shorts, silence trimming on (pauses over 0.5 s), seamless loop on, cold-open teaser only for Shorts of 30 s and longer. Last-used settings from older versions switch to these defaults for new projects; your other choices are kept.

## Removed
- TikTok export and TikTok captions/hook variant.

## Fixed
- Colors reported by the browser in lower case no longer trigger an unnecessary re-render.

## Upgrade
Run `git pull` (or download the ZIP below), then start ClipSmith as usual. Existing projects keep their settings; create a new project to use the new defaults.

## v0.5 (2026-11-23)

Glossary, presets, keyword emphasis, TikTok export, cold-open teaser, gameplay + facecam layout, custom hashtags.

## v0.1 (2026-11-06)

Initial release.
