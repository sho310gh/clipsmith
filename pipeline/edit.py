"""Edit planning for one short: silence trimming and zoom (peak) moments."""
import re
import subprocess

PAD = 0.18  # seconds of silence kept on each side of a removed pause


def detect_silences(src, start, dur, min_pause):
    """Real silences (no speech AND no game sound) in [start, start+dur], as (a, b) relative to start."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
                        "-vn", "-af", f"silencedetect=noise=-38dB:d={min_pause}", "-f", "null", "-"],
                       capture_output=True, text=True)
    out, a = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            a = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and a is not None:
            out.append((a, float(m.group(1))))
            a = None
    if a is not None:  # silence runs to the end of the clip
        out.append((a, dur))
    return out


def keep_segments(silences, dur):
    """Complement of the (shrunk) silences: the parts of the clip to keep."""
    cuts = [(a + PAD, b - PAD) for a, b in silences if b - a > 2 * PAD + 0.2]
    segs, pos = [], 0.0
    for a, b in cuts:
        if a - pos > 0.3:
            segs.append((round(pos, 3), round(a, 3)))
        pos = b
    if dur - pos > 0.3 or not segs:
        segs.append((round(pos, 3), round(dur, 3)))
    return segs


def remap(t, segs):
    """Time in the original clip -> time in the trimmed clip."""
    acc = 0.0
    for a, b in segs:
        if t <= b:
            return acc + max(0.0, t - a)
        acc += b - a
    return acc


def rms_windows(src, start=0.0, dur=None, check=None):
    """Loudness per 0.1 s (numpy array), decoded in small pieces. None if numpy is missing."""
    try:
        import numpy as np
    except ImportError:
        return None
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}"] + \
        (["-t", f"{dur:.3f}"] if dur else []) + \
        ["-i", str(src), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    win, out, rest = 800, [], b""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while True:
            chunk = proc.stdout.read(win * 2 * 600)  # one minute
            if not chunk:
                break
            if check:
                check()
            rest += chunk
            n = len(rest) // (win * 2)
            x = np.frombuffer(rest[: n * win * 2], dtype=np.int16).astype(np.float32).reshape(n, win)
            out.append(np.sqrt((x ** 2).mean(axis=1)))
            rest = rest[n * win * 2:]
    finally:
        proc.kill()
        proc.wait()
    return np.concatenate(out) if out else np.zeros(0, np.float32)


def speech_pauses(rms, words, dur, min_pause):
    """Pauses between spoken words where nothing loud happens, as (a, b) relative to the clip start.
    The limit follows the speaker's own level, so quiet game music or footsteps do not block a cut."""
    import numpy as np
    words = sorted((w for w in words if w["end"] > w["start"]), key=lambda w: w["start"])
    if len(words) < 2 or rms is None or not len(rms):
        return []
    spoken = np.zeros(len(rms), bool)
    for w in words:
        spoken[int(w["start"] * 10): int(w["end"] * 10) + 1] = True
    if not spoken.any():
        return []
    limit = 0.6 * float(np.median(rms[spoken]))
    out, end = [], words[0]["end"]
    for w in words[1:]:
        if w["start"] - end >= min_pause:
            i0, i1 = int(np.ceil(end * 10)), min(len(rms), int(w["start"] * 10))
            run = None
            for i in range(i0, i1 + 1):
                quiet = i < i1 and rms[i] < limit
                if quiet and run is None:
                    run = i
                elif not quiet and run is not None:
                    a = end if run == i0 else run / 10
                    b = w["start"] if i == i1 else i / 10
                    if b - a >= min_pause:
                        out.append((round(a, 3), round(b, 3)))
                    run = None
        end = max(end, w["end"])
    budget, kept = 0.4 * dur, []  # never remove more than 40 % of a clip; longest pauses first
    for a, b in sorted(out, key=lambda x: x[0] - x[1]):
        if b - a <= budget:
            kept.append((a, b))
            budget -= b - a
    return sorted(kept)


def loud_marks(rms, segments):
    """For Gemini: which transcript lines are shouted / very loud, and loud moments without speech.
    Returns ([mark per segment], [(start, end)])."""
    marks = [""] * len(segments)
    if rms is None or len(rms) < 100:
        return marks, []
    import numpy as np
    sm = np.convolve(rms, np.ones(3) / 3, mode="same")
    active = sm[sm > 30]
    if len(active) < 50:
        return marks, []
    med = float(np.median(active))
    loud = max(1.6 * med, float(np.percentile(active, 96)))
    very = max(2.0 * med, float(np.percentile(active, 99.3)))
    extra, end = [], 0.0

    def peak(a, b):
        part = sm[int(a * 10): max(int(a * 10) + 1, int(b * 10))]
        return float(part.max()) if len(part) else 0.0

    for i, s in enumerate(segments):
        if s["start"] - end > 1.0 and peak(end + 0.3, s["start"] - 0.3) >= very:
            extra.append((round(end, 1), round(s["start"], 1)))
        v = peak(s["start"], s["end"])
        marks[i] = " (VERY LOUD)" if v >= very else " (LOUD)" if v >= loud else ""
        end = max(end, s["end"])
    return marks, extra


def loud_peaks(src, start, dur, limit=5, rms=None):
    """Loudest moments (relative time, score 0-1): shouting, explosions, sudden reactions. [] if numpy is missing."""
    rms = rms_windows(src, start, dur) if rms is None else rms
    if rms is None or len(rms) < 20:
        return []
    import numpy as np
    sm = np.convolve(rms, np.ones(3) / 3, mode="same")
    med, top = float(np.median(sm)), float(sm.max())
    if top < 300 or top < 1.5 * med:
        return []
    peaks = []
    for i in np.argsort(-sm):
        t = i * 0.1
        if sm[i] < 1.4 * med or t < 1.5 or t > dur - 2.0:
            continue
        if all(abs(t - p[0]) >= 3.0 for p in peaks):
            peaks.append((round(float(t), 2), round(float(sm[i] / top), 2)))
        if len(peaks) >= limit:
            break
    return peaks


def zoom_moments(src, start, dur, ai_peaks, segs, limit=5, rms=None):
    """Zoom candidates in trimmed-clip time as [[t, score]]: AI-picked moments first, then loudness peaks."""
    cands = [(float(p) - start, 1.0) for p in (ai_peaks or []) if 1.5 <= float(p) - start <= dur - 2.0]
    for t, sc in loud_peaks(src, start, dur, rms=rms):
        if all(abs(t - c[0]) >= 3.0 for c in cands):
            cands.append((t, sc * 0.9))
    out = []
    for t, sc in cands[: limit]:
        tt = remap(t, segs)
        if tt >= 1.2 and all(abs(tt - o[0]) >= 2.5 for o in out):
            out.append([round(tt, 2), round(sc, 2)])
    return sorted(out)
