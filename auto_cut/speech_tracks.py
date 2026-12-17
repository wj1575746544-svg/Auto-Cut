"""Phrase layout, word timing and speech-aware location sound."""
from functools import lru_cache
import html
import math
import re
import unicodedata
import wave

from PIL import ImageFont

from . import draft_defaults as cfg, media


@lru_cache(maxsize=8)
def font_for(path, pixels):
    return ImageFont.truetype(str(path), pixels) if path else None


def phrases(line, canvas):
    # Estimate layout at the project's design resolution. Reserve room for bold glyphs.
    pixels = math.ceil(canvas.get("height", 1920) * cfg.CAPTION_SIZE / 360)
    font = font_for(cfg.cached_font(), pixels)
    limit = canvas.get("width", 1080) * cfg.CAPTION_WIDTH

    def width(s):
        if font and s.isascii():
            return font.getlength(s) * 1.06
        return sum(pixels * (1 if unicodedata.east_asian_width(c) in "FW" else
                              .9 if c.isupper() else .62) for c in s)

    if line.strip() != line:
        raise ValueError("Remove outer whitespace from spoken lines")
    tokens = re.finditer(r"[\u3400-\u9fff][，。！？、；：]*\s*|[^\s\u3400-\u9fff]+\s*", line)
    boundaries = [0]
    for word in tokens:
        start = word.start()
        # Only split a word when it cannot fit even on its own.
        while width(line[start:word.end()].strip()) > limit:
            end = start + 1
            if width(line[start:end]) > limit:
                raise ValueError("Canvas too narrow for 10-point text")
            while end < word.end() and width(line[start:end+1].strip()) <= limit:
                end += 1
            boundaries.append(end)
            start = end
        boundaries.append(word.end())

    # Minimize raggedness across the entire utterance, avoiding dangling articles and orphan words.
    cost, following = {len(line): 0}, {}
    for i in range(len(boundaries)-2, -1, -1):
        a = boundaries[i]
        for b in boundaries[i+1:]:
            part = line[a:b].strip()
            ratio = width(part) / limit
            if ratio > 1:
                break
            penalty = 1 + (1 - ratio) ** 2
            if a and len(part.split()) == 1 and part.isascii():
                penalty += .65
            if b < len(line):
                if re.search(r"[,;.!?，。！？；：]$", part):
                    penalty -= .45
                if re.search(r"\b(?:the|a|an|and|to|of|with|for|in|our|your|or|while)$", part, re.I):
                    penalty += .75
                if re.match(r"(?:and|or|but|with|for|to|when|while|if|so)\b", line[b:], re.I):
                    penalty -= .28
            total = cost[b] + penalty
            if total < cost.get(a, math.inf):
                cost[a], following[a] = total, b
    a = 0
    while a < len(line):
        yield a, following[a]
        a = following[a]


def read_pcm(path):
    import numpy as np
    with wave.open(str(path), "rb") as stream:
        return np.frombuffer(stream.readframes(stream.getnframes()), "<i2").astype(float)


def caption_cuts(line, canvas, wav, frames, fps, words):
    import numpy as np
    ranges = list(phrases(line, canvas))
    if frames < len(ranges):
        raise ValueError("Too little audio for single-line captions")
    offsets, cursor = {}, 0
    for word in words:
        token = html.unescape(word["text"])
        found = line.casefold().find(token.casefold(), cursor)
        if found >= 0:
            offsets[found] = round(word["offset"] * fps / 10_000_000)
            cursor = found + len(token)
    energy = None
    start = 0
    for i, (a, b) in enumerate(ranges):
        method = "end"
        end = frames
        if b < len(line):
            end = offsets.get(b)
            method = "word"
            if end is None:
                if energy is None:
                    energy = np.abs(read_pcm(wav).reshape(frames, -1)).mean(axis=1)
                target = frames * b / len(line)
                radius = max(1, round(.16 * fps))
                nearby = range(max(0, round(target) - radius), min(frames, round(target) + radius + 1))
                end = min(nearby, key=lambda t: energy[t] + abs(t - target) * energy.mean() / radius)
                method = "waveform_estimate"
            end = max(start + 1, min(frames - len(ranges) + i + 1, end))
        raw = line[a:b]
        yield start, end, {"text": raw.strip(), "suffix": raw[len(raw.rstrip()):], "timing": method}
        start = end


def mix_scene(clip, voice, offset, path):
    import numpy as np
    rate = cfg.SAMPLE_RATE
    count = round(clip["duration"] * rate)
    media.run("ffmpeg", ["-nostdin", "-v", "error", "-ss", clip["source_start"], "-i", clip["path"],
                         "-map", "0:a:0", "-t", clip["duration"], "-ac", 1, "-ar", rate,
                         "-c:a", "pcm_s16le", path])
    sound = read_pcm(path)[:count]
    if not sound.any():
        raise ValueError(f"{clip['shot_id']}: silent sound_duty window")
    sound = np.pad(sound, (0, count - len(sound)))
    speech = voice[offset:offset + count]
    block = rate // 50

    def rms(samples):
        padded = np.pad(samples, (0, -count % block))
        return np.sqrt(np.mean(padded.reshape(-1, block) ** 2, axis=1))

    levels = rms(speech)
    # Hold across short intra-word gaps so the scene does not pump between syllables.
    held = np.maximum.reduce([np.pad(levels, 3)[i:i+len(levels)] for i in range(7)])
    gain = cfg.SCENE_GAIN[clip["sound_level"]]
    ducked = np.minimum(gain, .40 * held / np.maximum(1, rms(sound)))
    gains = np.where(held < 160, cfg.SCENE_GAIN["pause"], ducked)
    t = np.arange(count)
    curve = np.interp(t, (np.arange(len(gains)) + .5) * block, gains)
    fade = rate * cfg.FADE_MS / 1000
    curve *= np.minimum(1, np.minimum(t, count - 1 - t) / fade)
    headroom = np.maximum(0, 32112 - np.abs(speech))
    mixed = np.clip(sound * curve, -headroom, headroom)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "NONE"))
        stream.writeframes(mixed.astype("<i2").tobytes())
    return {"path": str(path), "start": clip["start"], "duration": clip["duration"],
            "volume": 1, "sound_duty": clip["sound_duty"], "shot_id": clip["shot_id"],
            "speech_gain": gain, "pause_gain": cfg.SCENE_GAIN["pause"], "fade_ms": cfg.FADE_MS}


def sidecars(job, work):
    with wave.open(str(work / "narration.wav"), "wb") as output:
        output.setparams((1, 2, cfg.SAMPLE_RATE, 0, "NONE", "NONE"))
        for row in job["voice"]:
            with wave.open(row["path"], "rb") as source:
                output.writeframes(source.readframes(source.getnframes()))

    def timecode(t):
        minutes, ms = divmod(round(t * 1000), 60000)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02}:{minutes:02}:{ms // 1000:02},{ms % 1000:03}"

    with (work / "captions.srt").open("x", encoding="utf-8") as out:
        for i, row in enumerate(job["captions"], 1):
            out.write(f"{i}\n{timecode(row['start'])} --> {timecode(row['start'] + row['duration'])}\n"
                      f"{row['text']}\n\n")
