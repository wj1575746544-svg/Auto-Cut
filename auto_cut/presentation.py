"""Draft identity, approved on-screen copy and frame selection."""
from datetime import date
from pathlib import Path
import re

from PIL import Image, ImageFilter, ImageStat

from . import draft_defaults as cfg


def audience(plan, script):
    value = str(plan.get("audience", script.get("audience", ""))).strip().upper()
    if re.match(r"^(?:B(?:端|2B|$)|TOB|经销商|工程商|采购商)", value):
        return "B"
    if re.match(r"^(?:C(?:端|$)|B2C|TOC|消费者|业主|个人用户)", value):
        return "C"
    match = re.match(r"([BC])\d", str(plan.get("number") or script.get("video_id") or
                                          plan.get("draft_name", "")).upper())
    if match:
        return match[1]
    return "C" if str(plan.get("speaker", "")).lower() in ("jenny", "female", "en-us-jennyneural") else "B"


def project_name(plan, script, group, index):
    def field(value):
        return re.sub(r'[<>:"/\\|?*\x00-\x1f_]+', "-", str(value)).strip(" .-")[:45]

    number = str(plan.get("number") or script.get("video_id") or index)
    number = re.sub(r"^[BCV](?=\d+$)", "", number, flags=re.I).zfill(2)
    topic = plan.get("topic") or script.get("title") or plan.get("draft_name") or "未命名"
    fields = [date.today().strftime("%Y%m%d"), plan.get("client") or "未指定客户", group, number, topic]
    if not all(field(v) for v in fields):
        raise ValueError("Empty project name field")
    return "_".join(map(field, fields)) + "_V01"


def next_version(name, root):
    prefix = name.rsplit("_V", 1)[0]
    pattern = re.compile(re.escape(prefix) + r"_V(\d+)$", re.I)
    highest = max((int(m[1]) for p in root.iterdir() if (m := pattern.fullmatch(p.name))),
                  default=0) if root.is_dir() else 0
    return f"{prefix}_V{highest + 1:02}"


def marketing_options(plan):
    overrides = plan.get("marketing", {})
    if not isinstance(overrides, dict) or any(
        key not in cfg.MARKETING_ENABLED or not isinstance(value, bool)
        for key, value in overrides.items()
    ):
        raise ValueError("marketing must map hook, selling_points or cta to true or false")
    return {**cfg.MARKETING_ENABLED, **overrides}


def marketing(job, plan, parts, frames, fps, span):
    enabled = job["marketing"]
    script = job.get("script", {})
    lines = [p["spoken"] for p in parts]

    def checked(text):
        if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
            raise ValueError("Expected non-empty single-paragraph marketing text")
        return text

    if enabled["hook"]:
        hook = checked(script.get("hook") or plan.get("hook") or lines[0])
        if script and hook not in lines and hook != script.get("hook"):
            raise ValueError("Hook differs from the approved script")
        job["hook"] = [{"text": hook, **span(0, min(frames, fps * 3), fps)}]

    if enabled["cta"]:
        cta = plan.get("cta")
        if not cta and (parts[-1].get("kind") == "cta" or
                        re.search(r"\b(?:contact|ask|send|message|call|book|request|visit|DM|click|"
                                  r"get in touch|learn more)\b|联系|咨询|留言|私信|预约", lines[-1], re.I)):
            cta = lines[-1]
        if not cta:
            job["warnings"].append("缺少已确认的行动引导")
        else:
            cta = checked(cta)
            if script and cta not in lines[-1]:
                raise ValueError("CTA differs from the approved script")
            start = max(0, frames - 3 * fps, round(job["voice"][-1]["start"] * fps))
            job["cta"] = [{"text": cta, **span(start, frames, fps)}]

    if not enabled["selling_points"]:
        return
    points = plan.get("selling_points")
    if points is None:
        points = [p["spoken"] for p in parts if p.get("kind") == "fact" or p.get("fact_ids")][:3]
    if not isinstance(points, list) or len(points) > 3:
        raise ValueError("Provide two or three approved selling points")
    if len(points) < 2:
        job["warnings"].append("缺少两条可核准的卖点，请补充定稿")
    used = set()
    for point in points:
        point = checked(point)
        index = next((i for i, line in enumerate(lines) if i not in used and point in line
                      and (not script or parts[i].get("kind") == "fact" or parts[i].get("fact_ids"))), None)
        if index is None:
            raise ValueError(f"Selling point must come from a distinct approved factual line: {point}")
        used.add(index)
        line = job["voice"][index]
        job.setdefault("selling_points", []).append({"text": point, "start": line["start"],
                                                    "duration": line["duration"]})


def select_cover(job, copied, destination, render):
    """Choose only among frames inside the final edit, using reviewed product flags."""
    best, winner = None, None
    scratch = destination.with_name("cover_candidate.jpg")
    try:
        for clip in job["visuals"]:
            for fraction in (.5, .25, .75):
                offset = clip["source_start"] + clip["duration"] * fraction
                render(Path(copied[clip["path"]]), scratch, offset)
                if not scratch.exists():
                    continue
                with Image.open(scratch) as image:
                    gray = image.convert("L").resize((180, 320))
                    stats = ImageStat.Stat(gray)
                    edge = gray.filter(ImageFilter.FIND_EDGES).crop((2, 2, 178, 318))
                    quality = (ImageStat.Stat(edge).mean[0] + .3 * stats.stddev[0]
                               - .2 * abs(stats.mean[0] - 128))
                score = (clip["product_complete"], quality + .35 * clip["scores"]["quality"]
                         + .25 * clip["scores"]["subject"])
                if best is None or score > best:
                    best = score
                    scratch.replace(destination)
                    winner = {"shot_id": clip["shot_id"], "source_start": offset,
                              "product_complete": clip["product_complete"]}
                else:
                    scratch.unlink()
    finally:
        scratch.unlink(missing_ok=True)
    if winner is None:
        raise ValueError("No decodable cover frame in the edit")
    return winner
