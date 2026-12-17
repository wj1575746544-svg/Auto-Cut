"""Build shot boundaries from decoded speech, never from a target runtime."""

import asyncio
from pathlib import Path
import wave

from . import draft_defaults as cfg, media, presentation, speech_tracks
from .draft_defaults import MAX_SHOT_SECONDS, RATE, SAMPLE_RATE, VOICES
from .shot_rules import Usage, choose_shots, reviewed_candidates, sound_settings, score_candidate


def speaker(value):
    if not isinstance(value, str):
        raise ValueError("Choose male/Brian or female/Jenny")
    for key, voice in VOICES.items():
        name = voice.removeprefix("en-US-").removesuffix("Neural")
        if value.strip().lower() in (key, voice.lower(), name.lower()):
            return voice
    raise ValueError("Choose male/Brian or female/Jenny")


async def synthesize(text, voice, target):
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError("Install auto-cut with the draft dependencies for Edge-TTS") from exc
    try:
        words = []
        with target.open("xb") as audio:
            async for event in edge_tts.Communicate(text, voice, rate=RATE, boundary="WordBoundary").stream():
                if event["type"] == "audio":
                    audio.write(event["data"])
                elif event["type"] == "WordBoundary":
                    words.append(event)
        return words
    except Exception as exc:
        status = getattr(exc, "status", type(exc).__name__)
        raise RuntimeError(f"Edge-TTS failed for {voice} ({status}). Check connectivity or supply audio.") from None


def render_audio(part, base, wav, fps, default_speaker):
    if SAMPLE_RATE % fps:
        raise ValueError("Narrated drafts need a frame rate dividing 48000")
    if "audio" in part:
        source = (base / part["audio"]).resolve(strict=True)
        metadata = {"engine": "file", "source": str(source)}
    else:
        voice = speaker(part.get("speaker", default_speaker))
        source = wav.with_suffix(".mp3")
        words = asyncio.run(synthesize(part["spoken"], voice, source))
        metadata = {"engine": "edge-tts", "voice": voice, "rate": RATE, "words": words}
    # The only padding is the remainder of the last frame. No speech is cut or stretched.
    media.run("ffmpeg", ["-nostdin", "-v", "error", "-i", source, "-map", "0:a:0",
                         "-ac", 1, "-ar", SAMPLE_RATE, "-c:a", "pcm_s16le", wav])
    with wave.open(str(wav), "rb") as stream:
        count = stream.getnframes()
        pcm = stream.readframes(count)
    if not count or not any(pcm):
        raise ValueError(f"Empty or silent narration: {wav.name}")
    per_frame = SAMPLE_RATE // fps
    padding = -count % per_frame
    if padding:
        with wave.open(str(wav), "wb") as stream:
            stream.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "NONE"))
            stream.writeframes(pcm + bytes(2 * padding))
    return (count + padding) // per_frame, {**metadata, "samples": count, "pad_samples": padding}


def span(first, last, fps):
    start = round(first * 1_000_000 / fps)
    end = round(last * 1_000_000 / fps)
    return {"start": start / 1_000_000, "duration": (end - start) / 1_000_000}


def check_timing(job, probes):
    """Apply the ceiling and coverage checks also to manually supplied job files."""
    def bounds(item):
        start = round(item["start"] * 1_000_000)
        return start, start + round(item["duration"] * 1_000_000)

    pictures = sorted(job["visuals"], key=bounds)
    usage = Usage()
    if job.get("standard_version") == cfg.STANDARD:
        keys = [c["shot_key"] for c in pictures]
        if len(keys) != len(set(keys)):
            raise ValueError("Repeated shot in one video")
        if any(c.get("volume") for c in pictures) or any(v.get("volume", 1) != 1 for v in job["voice"]):
            raise ValueError("Expected muted pictures and 100% voice")
        scenes = [(c["shot_id"], bounds(c)) for c in pictures if c.get("sound_duty")]
        if scenes != [(c["shot_id"], bounds(c)) for c in job.get("scene", [])]:
            raise ValueError("Incorrect location sound timing")
        for clip in pictures:
            if usage.identity(clip["path"]) != clip["source_sha256"]:
                raise ValueError("Approved source content changed")
            review = score_candidate(clip, clip, {}, not clip["recent"] and not clip["prior_shot_uses"])
            if clip["score"] != review["score"] or clip["match"] != review["match"]:
                raise ValueError("Incorrect shot score")
    for clip in pictures:
        if clip.get("sound_duty") and (not probes[clip["path"]]["has_audio"] or
                                       not job.get("scene") and clip.get("volume", 0) <= 0):
            raise ValueError(f"Missing audio for sound_duty: {clip['sound_duty']}")
    if not job["voice"]:
        return
    index = cursor = 0
    voice = sorted(job["voice"], key=bounds)
    if job.get("standard_version") == cfg.STANDARD:
        captions = iter(job["captions"])
        for part in voice:
            first, last = bounds(part)
            original = ""
            while first < last:
                cap = next(captions, None)
                if (not cap or bounds(cap)[0] != first or not first < bounds(cap)[1] <= last
                        or cap["script_segment"] != part["script_segment"]):
                    raise ValueError("Caption boundaries differ from narration")
                original += cap["text"] + cap.get("suffix", "")
                first = bounds(cap)[1]
            if original != part["spoken"]:
                raise ValueError("Caption text differs from narration")
        if next(captions, None):
            raise ValueError("Extra caption")
    elif job.get("narration_timing") and list(map(bounds, job["captions"])) != list(map(bounds, voice)):
        raise ValueError("Caption boundaries differ from narration")
    for part in voice:
        begin, end = bounds(part)
        if begin != cursor or begin >= end:
            raise ValueError("Narration must be continuous and start at zero")
        if job.get("narration_timing"):
            with wave.open(part["path"], "rb") as audio:
                if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (SAMPLE_RATE, 1, 2):
                    raise ValueError("Expected 48 kHz mono PCM16 narration")
                samples = audio.getnframes()
                if samples != part["samples"] + part["pad_samples"] or abs(samples * 1e6 / SAMPLE_RATE - (end - begin)) > 1:
                    raise ValueError("Narration samples differ from the timeline")
        identities = set()
        while cursor < end:
            if index == len(pictures):
                raise ValueError("Missing visuals for narration")
            clip = pictures[index]
            start, stop = bounds(clip)
            if start != cursor or stop > end or stop <= start:
                raise ValueError("Visuals must cover each narration segment exactly")
            if (job.get("standard_version") == cfg.STANDARD and
                    stop - start < min(end - begin, cfg.MIN_SHOT_SECONDS * 1e6) - 1):
                raise ValueError("A narrated shot must last at least 1.5 seconds")
            if stop - start > MAX_SHOT_SECONDS * 1_000_000:
                raise ValueError("A narrated shot cannot exceed 4 seconds")
            if end - begin > MAX_SHOT_SECONDS * 1_000_000:
                source = usage.identity(clip["path"])
                if source in identities:
                    raise ValueError("Long narration needs different sources")
                identities.add(source)
            cursor = stop
            index += 1
        if end - begin > MAX_SHOT_SECONDS * 1_000_000:
            maximum = MAX_SHOT_SECONDS * 1_000_000
            required = (end - begin + maximum - 1) // maximum
            if len(identities) != required:
                raise ValueError(f"Expected {required} different sources for this narration segment")
    if index != len(pictures) or any(bounds(t)[1] > cursor for key in ("titles", "captions", *cfg.EXTRA_TRACKS) for t in job.get(key, [])):
        raise ValueError("Timeline extends past narration")


def arrange(job, plan, selected, base, work, usage):
    parts = plan["segments"]
    if not isinstance(parts, list) or not parts or any(not isinstance(p, dict) for p in parts):
        raise ValueError("segments must be a non-empty list of narration and shot candidates")
    if any(plan.get(k) for k in ("voice", "captions", "visuals")):
        raise ValueError("Use either segments or a manually timed timeline")
    locked = job.get("script", {}).get("segments")
    if locked and len(parts) != len(locked):
        raise ValueError("One set of shot candidates is required per approved segment")
    fps = job.get("canvas", {}).get("fps", 30)
    if not isinstance(fps, int) or fps < 1 or SAMPLE_RATE % fps:
        raise ValueError("Invalid frame rate for 48 kHz speech")
    job["marketing"] = presentation.marketing_options(plan)
    usage.video += 1
    group = presentation.audience(plan, job.get("script", {}))
    default = cfg.AUDIENCE_VOICES[group]
    if plan.get("dialogue") is not True and speaker(plan.get("speaker", default)) != speaker(default):
        raise ValueError("Conflicting audience and speaker")
    job.update(voice=[], captions=[], narration_timing=True, standard_version=cfg.STANDARD, audience=group,
               draft_name=presentation.project_name(plan, job.get("script", {}), group, usage.video))
    job.setdefault("style", {})["caption_size"] = cfg.CAPTION_SIZE
    approved = []
    cursor = 0
    for i, data in enumerate(parts):
        part = dict(data)
        if locked:
            for key in ("id", "spoken"):
                if key in part and part[key] != locked[i][key]:
                    raise ValueError(f"Segment {i+1} differs from the approved script")
                part[key] = locked[i][key]
            part.update(locked[i])
        part.setdefault("id", f"S{i+1}")
        line = part.get("spoken")
        if not isinstance(line, str) or not line.strip() or line != line.strip() or "\n" in line or "\r" in line:
            raise ValueError("Each spoken line must be non-empty and contain no manual line breaks")
        if plan.get("dialogue") is not True and speaker(part.get("speaker", default)) != speaker(default):
            raise ValueError("Speaker changes require dialogue=true")
        approved.append(part)
        reviewed = reviewed_candidates(part, selected, 1, fps, usage)
        if not reviewed[0]:
            raise ValueError(f"{part['id']}: 缺素材，" + ", ".join(reviewed[1]))
        wav = work / f"{i+1:03}.wav"
        frames, metadata = render_audio(part, base, wav, fps, plan.get("speaker", default))
        timing = span(cursor, cursor + frames, fps)
        words = metadata.pop("words", [])
        job["voice"].append({"path": str(wav), "script_segment": part["id"], "spoken": line,
                             "volume": 1, **timing, **metadata})
        cuts = []
        for first, last, caption in speech_tracks.caption_cuts(line, job.get("canvas", {}), wav, frames, fps, words):
            job["captions"].append({**caption, "script_segment": part["id"],
                                    **span(cursor + first, cursor + last, fps)})
            cuts.append(last)
        start = cursor
        chosen = choose_shots(part, selected, frames, fps, usage, cuts, reviewed)
        for sid, point, size, info, repeats, source_repeats in chosen:
            clip = {"path": selected[sid][0], "source_start": point, "shot_id": sid,
                    "script_segment": part["id"], "prior_shot_uses": repeats, "prior_source_uses": source_repeats,
                    **info, **span(cursor, cursor + size, fps), "volume": 0}
            job["visuals"].append(clip)
            if clip.get("sound_duty"):
                scene = work / f"scene_{len(job['visuals']):03}.wav"
                offset = (cursor - start) * (SAMPLE_RATE // fps)
                job.setdefault("scene", []).append(speech_tracks.mix_scene(
                    clip, speech_tracks.read_pcm(wav), offset, scene))
            cursor += size
    job["warnings"] = []
    if not plan.get("client"):
        job["warnings"].append("客户名缺失，工程名称使用占位符")
    if not any(clip["product_complete"] for clip in job["visuals"]):
        job["warnings"].append("未标注完整产品镜头，封面按主体评分与画质选取")
    if any(job["marketing"].values()):
        presentation.marketing(job, plan, approved, cursor, fps, span)
    speech_tracks.sidecars(job, work)
