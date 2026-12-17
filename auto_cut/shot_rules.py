"""Reviewed candidate scoring, source identity and reuse limits."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
import json
import math
from pathlib import Path
import re

from . import draft_defaults as cfg, media


@dataclass
class Usage:
    sources: Counter = field(default_factory=Counter)
    shots: Counter = field(default_factory=Counter)
    hashes: dict = field(default_factory=dict)
    previous: str = ""
    video: int = 0
    last: dict = field(default_factory=dict)
    recent: set = field(default_factory=set)
    reserved: dict = field(default_factory=dict)

    def anticipate(self, plans):
        """Keep the only candidate of a nearby segment free when alternatives exist."""
        for number, plan in enumerate(plans, self.video + 1):
            for segment in plan["segments"]:
                shots = segment.get("shots", []) if isinstance(segment, dict) else []
                if isinstance(shots, list) and len(shots) == 1 and isinstance(shots[0], (str, dict)):
                    sid = shots[0] if isinstance(shots[0], str) else shots[0].get("shot_id")
                    self.reserved.setdefault(sid, []).append(number)

    def identity(self, path):
        path = Path(path).resolve()
        if path not in self.hashes:
            self.hashes[path] = media.sha256(path)
        return self.hashes[path]

    def load_history(self, root):
        for record in root.glob("*/verification.json"):
            try:
                data = json.loads(record.read_text(encoding="utf-8-sig"))
                if data.get("offline_verified") is not True:
                    continue
                age = (date.today() - date.fromisoformat(data["generated_on"])).days
                if 0 <= age < cfg.RECENT_DAYS:
                    self.recent.update(data["shot_keys"])
            except (KeyError, ValueError, OSError, TypeError, AttributeError):
                continue


def sound_settings(window, override):
    duty = override.get("sound_duty", window.get("sound_duty", ""))
    if not isinstance(duty, str):
        raise ValueError("sound_duty must describe an audible event")
    duty = duty.strip()
    if not duty or re.search(r"闲聊|无关对话|背景音乐|环境底噪|chatter|background music|bgm", duty, re.I):
        return {"volume": 0.0}
    level = override.get("sound_level", window.get("sound_level", "normal"))
    if level not in ("normal", "key"):
        raise ValueError("sound_level must be normal or key")
    return {"volume": cfg.SCENE_GAIN[level], "sound_duty": duty, "sound_level": level}


def needs_proof(part):
    return (part.get("requires_evidence") is True or
            part.get("claim_type") in ("performance", "test", "qualification") or
            bool(re.search(r"性能|实测|测试|认证|资质|防水|耐火|隔音|承重|抗风|"
                           r"\b(?:tested|tests?|certifi\w+|rated|rating|waterproof|fireproof|"
                           r"soundproof|performance|compliant|ISO\s*\d+)\b|\d\s*(?:pa|mpa|db|kn|%)",
                           part.get("spoken", ""), re.I)))


def score_candidate(part, row, window, fresh):
    values = dict(row.get("scores", window.get("scores")) or {})
    values["freshness"] = 100 if fresh else 0
    for field in cfg.SHOT_WEIGHTS:
        value = values.get(field)
        if type(value) not in (int, float) or not 0 <= value <= 100:
            raise ValueError(f"missing or invalid scores.{field}")
    score = round(sum(values[k] * weight for k, weight in cfg.SHOT_WEIGHTS.items()) / 100, 6)
    if score < 60:
        raise ValueError(f"score {score:g} below 60")
    proof = row.get("evidence", window.get("evidence"))
    if needs_proof(part):
        if (row.get("evidence_verified", window.get("evidence_verified")) is not True
                or not isinstance(proof, (str, list, dict)) or not proof or not str(proof).strip() or score < 70):
            raise ValueError("verified direct evidence required")
    gap = row.get("difference") or window.get("difference") or window.get("note")
    if score < 70 and not str(gap or "").strip():
        raise ValueError("semantic alternative needs a difference")
    tier = "priority" if score >= 85 else "normal" if score >= 70 else "alternative"
    return {"scores": values, "score": score, "match": tier, "difference": gap,
            "evidence_verified": row.get("evidence_verified", window.get("evidence_verified")) is True,
            "evidence": proof, "requires_evidence": needs_proof(part)}


def reviewed_candidates(part, selected, minimum, fps, usage):
    candidates = part.get("shots")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError(f"{part['id']}: provide approved shot candidates in shots")
    options, rejected = [], []
    maximum = cfg.MAX_SHOT_SECONDS * fps
    for option in candidates:
        row = {"shot_id": option} if isinstance(option, str) else option
        if not isinstance(row, dict) or row.get("shot_id") not in selected:
            raise ValueError(f"{part['id']}: unapproved or missing shot: {option}")
        sid = row["shot_id"]
        path, window = selected[sid]
        point = float(row.get("source_start", window["in"]))
        if not 0 <= float(window["in"]) <= point < float(window["out"]):
            raise ValueError(f"Outside approved window: {sid}")
        capacity = min(maximum, int((float(window["out"]) - point) * fps + 1e-7))
        key = usage.identity(path)
        shot = f"{key}:{float(window['in']):.6f}:{float(window['out']):.6f}"
        if (usage.shots[shot] >= cfg.MAX_BATCH_USES or
                usage.video - usage.last.get(shot, -cfg.MIN_INDEX_GAP) < cfg.MIN_INDEX_GAP):
            rejected.append(f"{sid}: reuse limit")
            continue
        if capacity < minimum:
            rejected.append(f"{sid}: short window")
            continue
        try:
            review = score_candidate(part, row, window, not usage.shots[shot] and shot not in usage.recent)
        except ValueError as exc:
            rejected.append(f"{sid}: {exc}")
            continue
        info = {**review, **sound_settings(window, row), "shot_key": shot, "source_sha256": key,
                "recent": shot in usage.recent, "product_complete": window.get("product_complete") is True}
        action = row.get("action_end", window.get("action_end"))
        preferred = round((float(action) - point) * fps) if action is not None else None
        options.append((sid, key, capacity, point, info, preferred))
    return options, rejected


def choose_shots(part, selected, frames, fps, usage, cuts=(), reviewed=None):
    minimum = min(frames, math.ceil(cfg.MIN_SHOT_SECONDS * fps))
    maximum = cfg.MAX_SHOT_SECONDS * fps
    candidates, rejected = reviewed or reviewed_candidates(part, selected, 1, fps, usage)
    options = []
    for item in candidates:
        if item[2] < minimum:
            rejected.append(f"{item[0]}: short window")
        else:
            options.append(item)

    def available(excluded):
        best = {}
        for _, key, capacity, *_ in options:
            if key not in excluded:
                best[key] = max(best.get(key, 0), capacity)
        return sorted(best.values(), reverse=True)

    count = math.ceil(frames / maximum)
    capacities = available(set())
    if count == 1 and sum(capacities[:1]) < frames and frames >= 2 * minimum:
        count = 2
    if sum(capacities[:count]) < frames or frames < minimum * count:
        raise ValueError(f"{part['id']}: 缺素材，need {count} different approved sources covering "
                         f"{frames / fps:.3f}s. " + ", ".join(rejected))

    def priority(item):
        sid, key, _, _, info, _ = item
        reserved = any(0 <= n - usage.video < cfg.MIN_INDEX_GAP for n in usage.reserved.get(sid, []))
        return (reserved, -info["score"], usage.shots[info["shot_key"]], info["recent"],
                key == usage.previous, usage.sources[key])

    chosen, taken, remaining = [], set(), frames
    for index in range(count):
        slots = count - index
        for sid, key, capacity, point, info, action in sorted(options, key=priority):
            if key in taken:
                continue
            rest = available(taken | {key})[:slots - 1]
            low = max(minimum, remaining - sum(rest))
            high = min(capacity, remaining - minimum * (slots - 1))
            if len(rest) != slots - 1 or high < low:
                continue
            ideal = remaining / slots
            boundaries = [c - (frames - remaining) for c in cuts]
            feasible = [c for c in boundaries if low <= c <= high and abs(c - ideal) <= fps * .6]
            if action is not None and low <= action <= high:
                length = action
            elif feasible:
                length = min(feasible, key=lambda c: abs(c - ideal))
            else:
                length = max(low, min(round(ideal), high))
            shot = info["shot_key"]
            info["excluded_candidates"] = rejected
            chosen.append((sid, point, length, info, usage.shots[shot], usage.sources[key]))
            taken.add(key)
            usage.shots[shot] += 1
            usage.last[shot] = usage.video
            usage.sources[key] += 1
            usage.previous = key
            remaining -= length
            break
        else:
            raise ValueError(f"{part['id']}: no feasible cut")
    return chosen
