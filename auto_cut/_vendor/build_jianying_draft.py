#!/usr/bin/env python3
"""Build a self-contained editable Jianying Pro 11.2 draft from job.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, List, Tuple

if __package__:
    from .. import draft_defaults as defaults, presentation
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from auto_cut import draft_defaults as defaults, presentation


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
SAFE_NAME_RE = re.compile(r"[^0-9A-Za-z._\-\u4e00-\u9fff]+")


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def require_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"缺少依赖：{name}")
    return path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_media(path: Path) -> Dict[str, Any]:
    result = subprocess.run(
        [
            require_binary("ffprobe"),
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe 无法读取")
    payload = json.loads(result.stdout)
    streams = payload.get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    duration_raw = payload.get("format", {}).get("duration")
    if duration_raw in (None, "N/A"):
        duration_raw = (video or audio or {}).get("duration")
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        duration = None
    return {
        "duration": duration,
        "width": int((video or {}).get("width") or 0),
        "height": int((video or {}).get("height") or 0),
        "has_video": bool(video),
        "has_audio": bool(audio),
    }


def media_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    return "unsupported"


def require_number(item: Dict[str, Any], field: str, context: str, errors: List[str]) -> float:
    value = item.get(field)
    try:
        number = float(value)
    except (TypeError, ValueError):
        errors.append(f"{context}.{field} 必须是数字")
        return 0.0
    return number


def validate_timeline(items: List[Dict[str, Any]], label: str, errors: List[str]) -> None:
    previous_end = -1.0
    for index, item in enumerate(sorted(items, key=lambda value: float(value.get("start", 0.0)))):
        context = f"{label}[{index}]"
        start = require_number(item, "start", context, errors)
        duration = require_number(item, "duration", context, errors)
        if start < 0:
            errors.append(f"{context}.start 不能小于 0")
        if duration <= 0:
            errors.append(f"{context}.duration 必须大于 0")
        if start + 1e-6 < previous_end:
            errors.append(f"{label} 单轨片段重叠：{context} 从 {start:.3f}s 开始，上一片段到 {previous_end:.3f}s")
        previous_end = max(previous_end, start + duration)


def validate_job(job: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str], Dict[str, Dict[str, Any]]]:
    errors: List[str] = []
    if int(job.get("version", 1)) != 1:
        errors.append("只支持 job.json version=1")
    draft_name = str(job.get("draft_name", "")).strip()
    if not draft_name:
        errors.append("draft_name 不能为空")
    canvas = job.setdefault("canvas", {})
    for field, default in (("width", 1080), ("height", 1920), ("fps", 30)):
        try:
            canvas[field] = int(canvas.get(field, default))
        except (TypeError, ValueError):
            errors.append(f"canvas.{field} 必须是整数")
            canvas[field] = default
        if canvas[field] <= 0:
            errors.append(f"canvas.{field} 必须大于 0")

    for key in ("visuals", "voice", "captions", "titles", *defaults.EXTRA_TRACKS):
        value = job.setdefault(key, [])
        if not isinstance(value, list):
            errors.append(f"{key} 必须是数组")
            job[key] = []
    if not job["visuals"]:
        errors.append("visuals 至少需要一个片段")

    probes: Dict[str, Dict[str, Any]] = {}
    for label in ("visuals", "voice", "scene"):
        for index, item in enumerate(job[label]):
            context = f"{label}[{index}]"
            raw_path = item.get("path")
            if not raw_path:
                errors.append(f"{context}.path 不能为空")
                continue
            path = Path(str(raw_path)).expanduser()
            if not path.is_absolute():
                errors.append(f"{context}.path 必须是绝对路径：{raw_path}")
                continue
            path = path.resolve()
            item["path"] = str(path)
            if not path.is_file():
                errors.append(f"{context}.path 不存在：{path}")
                continue
            kind = media_kind(path)
            expected = {"visuals": {"image", "video"}, "voice": {"audio"}, "scene": {"audio"}}[label]
            if kind not in expected:
                errors.append(f"{context}.path 类型不支持：{path.suffix}")
                continue
            try:
                probes[str(path)] = probe_media(path)
            except Exception as exc:
                errors.append(f"{context}.path 不可读：{exc}")
                continue

            if label == "voice" and item.get("duration") is None and probes[str(path)]["duration"]:
                item["duration"] = probes[str(path)]["duration"]
            if label == "visuals" and kind == "video" and item.get("duration") is None:
                source_start = float(item.get("source_start", 0.0))
                source_duration = probes[str(path)]["duration"]
                if source_duration is not None:
                    item["duration"] = max(0.0, source_duration - source_start)

    for label in ("visuals", "voice", "captions", "titles", *defaults.EXTRA_TRACKS):
        validate_timeline(job[label], label, errors)

    for index, item in enumerate(job["visuals"]):
        path_text = item.get("path")
        if not path_text or path_text not in probes:
            continue
        path = Path(path_text)
        if media_kind(path) == "image":
            if "source_start" in item and float(item.get("source_start") or 0.0) != 0.0:
                errors.append(f"visuals[{index}] 图片不应设置 source_start")
            continue
        source_start = float(item.get("source_start", 0.0))
        duration = float(item.get("duration", 0.0))
        if source_start < 0:
            errors.append(f"visuals[{index}].source_start 不能小于 0")
        source_duration = probes[path_text]["duration"]
        if source_duration is not None and source_start + duration > source_duration + 0.10:
            errors.append(
                f"visuals[{index}] 越过源视频结尾：需要 {source_start + duration:.3f}s，源时长 {source_duration:.3f}s"
            )

    for index, item in enumerate(job["voice"] + job["scene"]):
        path_text = item.get("path")
        if not path_text or path_text not in probes:
            continue
        duration = float(item.get("duration", 0.0))
        source_duration = probes[path_text]["duration"]
        if source_duration is not None and duration > source_duration + 0.10:
            errors.append(
                f"voice[{index}] 目标时长 {duration:.3f}s 超过音频真实时长 {source_duration:.3f}s"
            )

    for label in ("captions", "titles", *defaults.MARKETING):
        for index, item in enumerate(job[label]):
            if not str(item.get("text", "")).strip():
                errors.append(f"{label}[{index}].text 不能为空")

    cover_source = job.get("cover_source")
    if cover_source:
        cover_path = Path(str(cover_source)).expanduser()
        if not cover_path.is_absolute() or not cover_path.is_file():
            errors.append("cover_source 必须是存在的绝对媒体路径")
        else:
            job["cover_source"] = str(cover_path.resolve())
    return job, errors, probes


def safe_name(path: Path) -> str:
    stem = SAFE_NAME_RE.sub("_", path.stem).strip("._") or "asset"
    suffix = path.suffix.lower()
    return f"{stem[:60]}_{sha256(path)[:10]}{suffix}"


def copy_asset(source: Path, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / safe_name(source)
    if destination.exists():
        if sha256(destination) != sha256(source):
            raise RuntimeError(f"素材目标冲突：{destination}")
        return destination
    shutil.copy2(source, destination)
    return destination


def seconds_range(draft_module: Any, start: float, duration: float) -> Any:
    return draft_module.Timerange(round(start * 1_000_000), round(duration * 1_000_000))


def cover_crop(draft_module: Any, material: Any, width: int, height: int) -> Any:
    if not material.width or not material.height:
        return draft_module.CropSettings()
    source_ratio = material.width / material.height
    target_ratio = width / height
    if math.isclose(source_ratio, target_ratio, rel_tol=1e-4):
        return draft_module.CropSettings()
    if source_ratio > target_ratio:
        kept = target_ratio / source_ratio
        left = (1.0 - kept) / 2.0
        right = 1.0 - left
        return draft_module.CropSettings(
            upper_left_x=left,
            upper_right_x=right,
            lower_left_x=left,
            lower_right_x=right,
        )
    kept = source_ratio / target_ratio
    top = (1.0 - kept) / 2.0
    bottom = 1.0 - top
    return draft_module.CropSettings(
        upper_left_y=top,
        upper_right_y=top,
        lower_left_y=bottom,
        lower_right_y=bottom,
    )


def make_cover(source: Path, destination: Path, source_start: float = 0.0) -> None:
    command = [require_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y"]
    if media_kind(source) == "video":
        command.extend(["-ss", f"{source_start:.6f}"])
    command.extend(
        [
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280",
            str(destination),
        ]
    )
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "封面生成失败")


def build(job: Dict[str, Any], output_root: Path) -> Path:
    try:
        import pyJianYingDraft as draft
    except ImportError as exc:
        raise RuntimeError("缺少 pyJianYingDraft==0.3.1；请在独立虚拟环境安装后重试") from exc

    width = int(job["canvas"]["width"])
    height = int(job["canvas"]["height"])
    fps = int(job["canvas"]["fps"])
    output_root.mkdir(parents=True, exist_ok=True)
    draft_folder = draft.DraftFolder(str(output_root))
    script = draft_folder.create_draft(
        job["draft_name"],
        width=width,
        height=height,
        fps=fps,
        allow_replace=False,
    )
    draft_id = str(uuid.uuid4()).upper()
    script.content["id"] = draft_id
    draft_path = Path(script.save_path).parent

    visual_dir = draft_path / "assets" / "visual"
    audio_dir = draft_path / "assets" / "audio"
    copied: Dict[str, str] = {}
    for item in job["visuals"]:
        source = Path(item["path"])
        copied[str(source)] = str(copy_asset(source, visual_dir))
    for item in job["voice"] + job.get("scene", []):
        source = Path(item["path"])
        copied[str(source)] = str(copy_asset(source, audio_dir))

    track_specs = [draft.TrackSpec(draft.TrackType.video, "主画面")]
    if job["voice"]:
        track_specs.append(draft.TrackSpec(draft.TrackType.audio, "旁白"))
    embedded_font = None
    if job["captions"]:
        track_specs.append(draft.TrackSpec(draft.TrackType.text, "基础字幕"))
    if job["titles"]:
        track_specs.append(draft.TrackSpec(draft.TrackType.text, "段落标题"))
    for key, label in defaults.EXTRA_TRACKS.items():
        if job.get(key):
            kind = draft.TrackType.audio if key == "scene" else draft.TrackType.text
            track_specs.append(draft.TrackSpec(kind, label))
    script.append_tracks(track_specs)

    material_cache: Dict[str, Any] = {}
    for item in sorted(job["visuals"], key=lambda value: float(value["start"])):
        embedded = Path(copied[item["path"]])
        key = str(embedded)
        if key not in material_cache:
            material = draft.VideoMaterial(key)
            material.crop_settings = cover_crop(draft, material, width, height)
            material_cache[key] = material
        material = material_cache[key]
        start = float(item["start"])
        duration = float(item["duration"])
        kwargs: Dict[str, Any] = {"volume": float(item.get("volume", 0.0))}
        if media_kind(embedded) == "video":
            kwargs["source_timerange"] = seconds_range(
                draft, float(item.get("source_start", 0.0)), duration
            )
        script.add_segment(
            draft.VideoSegment(material, seconds_range(draft, start, duration), **kwargs),
            "主画面",
        )

    for group, label in (("voice", "旁白"), ("scene", "现场声")):
        for item in sorted(job.get(group, []), key=lambda value: float(value["start"])):
            embedded = Path(copied[item["path"]])
            audio = draft.AudioMaterial(str(embedded))
            if embedded.suffix.lower() == ".wav" and job.get("narration_timing"):
                # MediaInfo rounds WAV duration to milliseconds. Preserve fractional frames.
                with wave.open(str(embedded), "rb") as stream:
                    audio.duration = math.ceil(stream.getnframes() * 1_000_000 / stream.getframerate())
            script.add_segment(
                draft.AudioSegment(
                    audio,
                    seconds_range(draft, float(item["start"]), float(item["duration"])),
                    volume=float(item.get("volume", 1.0)),
                ),
                label,
            )

    style = job.get("style", {})
    if job["captions"]:
        caption_style = draft.TextStyle(
            size=float(style.get("caption_size", defaults.CAPTION_SIZE)),
            bold=True,
            color=(1.0, 1.0, 1.0),
            align=1,
            auto_wrapping=False,
            max_line_width=defaults.CAPTION_WIDTH,
        )
        caption_clip = draft.ClipSettings(transform_y=float(style.get("caption_y", defaults.CAPTION_Y)))
        for item in sorted(job["captions"], key=lambda value: float(value["start"])):
            script.add_segment(
                draft.TextSegment(
                    str(item["text"]),
                    seconds_range(draft, float(item["start"]), float(item["duration"])),
                    style=caption_style,
                    clip_settings=caption_clip,
                    shadow=draft.TextShadow(),
                ),
                "基础字幕",
            )

    if job["titles"]:
        title_style = draft.TextStyle(
            size=float(style.get("title_size", 14.0)),
            bold=True,
            color=(0.0, 0.0, 0.0),
            align=1,
            auto_wrapping=True,
            max_line_width=0.82,
        )
        title_clip = draft.ClipSettings(transform_y=float(style.get("title_y", 0.78)))
        title_background = draft.TextBackground(
            color=str(style.get("title_background", "#FFE000")),
            style=1,
            alpha=1.0,
            round_radius=0.16,
            height=0.16,
            width=0.08,
        )
        for item in sorted(job["titles"], key=lambda value: float(value["start"])):
            script.add_segment(
                draft.TextSegment(
                    str(item["text"]),
                    seconds_range(draft, float(item["start"]), float(item["duration"])),
                    style=title_style,
                    clip_settings=title_clip,
                    background=title_background,
                    shadow=draft.TextShadow(alpha=0.25, diffuse=22.0, distance=2.0, angle=-45.0),
                ),
                "段落标题",
            )

    for group, preset in defaults.MARKETING.items():
        if not job.get(group):
            continue
        look = {**preset, **style.get(group, {})}
        for item in job.get(group, []):
            script.add_segment(
                draft.TextSegment(
                    item["text"], seconds_range(draft, item["start"], item["duration"]),
                    style=draft.TextStyle(size=float(look["size"]), bold=True, color=(0., 0., 0.),
                                          align=1, auto_wrapping=True, max_line_width=.82),
                    clip_settings=draft.ClipSettings(transform_y=float(look["y"])),
                    background=draft.TextBackground(color=look["background"], style=1, alpha=1.,
                                                    round_radius=.45 if group == "cta" else .16,
                                                    height=.16, width=.08)),
                defaults.EXTRA_TRACKS[group],
            )

    script.save()
    content_path = draft_path / "draft_content.json"
    info_path = draft_path / "draft_info.json"
    content = load_json(content_path)
    if job["captions"]:
        font = defaults.cached_font()
        embedded_font = copy_asset(font, draft_path / "assets" / "fonts") if font else None
        font_ref = {"id": defaults.FONT_ID, "path": str(embedded_font) if embedded_font else ""}
        track = next(t for t in content["tracks"] if t["name"] == "基础字幕")
        captions = {s["material_id"] for s in track["segments"]}
        ids = {m["id"] for group in content["materials"].values() if isinstance(group, list)
               for m in group if isinstance(m, dict) and "id" in m}
        for segment in track["segments"]:
            segment["extra_material_refs"] = [ref for ref in segment["extra_material_refs"] if ref in ids]
        for material in content["materials"]["texts"]:
            if material["id"] not in captions:
                material["type"] = "text"
                continue
            body = json.loads(material["content"])
            for run in body["styles"]:
                # Jianying 12.1 reads 0.15 as 15% blur. Avoid library-specific conversions.
                run.update(font=font_ref, strokes=[], shadows=[defaults.SHADOW])
            material.update(type="subtitle", font_name=defaults.FONT, font_path=font_ref["path"],
                            line_feed=0, force_apply_line_max_width=False, line_spacing=0,
                            content=json.dumps(body, ensure_ascii=False))
        content_path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copy2(content_path, info_path)

    first_visual = min(job["visuals"], key=lambda value: float(value["start"]))
    cover_original = Path(job.get("cover_source") or first_visual["path"])
    cover_embedded = Path(copied.get(str(cover_original), str(cover_original)))
    cover_start = float(first_visual.get("source_start", 0.0)) if str(cover_original) == first_visual["path"] else 0.0
    cover_path = draft_path / "draft_cover.jpg"
    cover_frame = None
    if job.get("standard_version") == defaults.STANDARD:
        cover_frame = presentation.select_cover(job, copied, cover_path, make_cover)
    else:
        make_cover(cover_embedded, cover_path, cover_start)

    duration_us = int(content.get("duration") or 0)
    meta_path = draft_path / "draft_meta_info.json"
    meta = load_json(meta_path)
    now_us = time.time_ns() // 1000
    meta.update(
        {
            "draft_cover": str(cover_path),
            "draft_fold_path": str(draft_path),
            "draft_id": draft_id,
            "draft_name": job["draft_name"],
            "draft_root_path": str(output_root),
            "tm_draft_create": now_us,
            "tm_draft_modified": now_us,
            "tm_duration": duration_us,
        }
    )
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    embedded_files = sorted(path for path in (draft_path / "assets").rglob("*") if path.is_file())
    manifest = {
        "version": 1,
        "caption_font": defaults.FONT if job["captions"] else None,
        "caption_font_embedded": bool(embedded_font),
        "draft_name": job["draft_name"],
        "draft_id": draft_id,
        "draft_dir": str(draft_path),
        "duration_seconds": round(duration_us / 1_000_000, 6),
        "canvas": {"width": width, "height": height, "fps": fps},
        "cover_frame": cover_frame,
        "standard_version": job.get("standard_version"),
        "track_counts": {
            **{key: len(job[key]) for key in defaults.EXTRA_TRACKS if job.get(key)},
            "visuals": len(job["visuals"]),
            "voice": len(job["voice"]),
            "captions": len(job["captions"]),
            "titles": len(job["titles"]),
        },
        "embedded_assets": [
            {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in embedded_files
        ],
        "registration": "not_requested",
        "compatibility": "Jianying Pro 11.2.0",
    }
    manifest_path = draft_path / "generation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return draft_path


def main() -> None:
    parser = argparse.ArgumentParser(description="从 job.json 生成自包含剪映 11.2 草稿")
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()

    job_path = args.job.expanduser().resolve()
    if not job_path.is_file():
        parser.error(f"job.json 不存在：{job_path}")
    job, errors, probes = validate_job(load_json(job_path))
    summary = {
        "valid": not errors,
        "draft_name": job.get("draft_name"),
        "track_counts": {key: len(job.get(key, [])) for key in ("visuals", "voice", "captions", "titles")},
        "media_checked": len(probes),
        "errors": errors,
    }
    if errors:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    if args.validate_only:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    draft_path = build(job, args.output_root.expanduser().resolve())
    print(json.dumps({"draft_dir": str(draft_path), "manifest": str(draft_path / "generation_manifest.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
