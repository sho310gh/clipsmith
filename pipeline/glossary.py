"""Glossary: names/terms the speaker uses (player names, mods, servers). Used as a Whisper hint,
as context for Gemini and to repair near-miss words in the captions."""
import difflib
import re


def terms(text):
    out = []
    for t in re.split(r"[\n,;]+", text or ""):
        t = t.strip()
        if t and t.lower() not in [o.lower() for o in out]:
            out.append(t[:40])
    return out[:60]


def whisper_prompt(text):
    t = terms(text)
    return ("Names and terms: " + ", ".join(t) + ".") if t else None


def gemini_block(text):
    t = terms(text)
    if not t:
        return ""
    return ("Glossary - correct spellings of names/terms that may be mis-transcribed below; "
            "use them exactly in titles, hooks and keywords: " + ", ".join(t) + "\n")


def _core(word):
    m = re.match(r"^(\W*)(.*?)(\W*)$", word, re.S)
    return m.group(1), m.group(2), m.group(3)


def fix_words(words, glossary_text):
    """Replace words that are a near match of a one-word glossary term (keeps punctuation)."""
    singles = [t for t in terms(glossary_text) if " " not in t and len(t) >= 4]
    if not singles:
        return words
    low = {t.lower(): t for t in singles}
    out = []
    for w in words:
        pre, core, post = _core(w["w"])
        if len(core) >= 4 and core.lower() not in low:
            m = difflib.get_close_matches(core.lower(), list(low), n=1, cutoff=0.84)
            if m:
                w = {**w, "w": pre + low[m[0]] + post}
        out.append(w)
    return out
