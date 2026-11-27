#!/usr/bin/env python3
"""Create a non-destructive media inventory with corruption and duplicate checks."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List


VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
SUPPORTED = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS | IMAGE_EXTENSIONS


def iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            yield path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def media_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    return "unsupported"


def probe(path: Path) -> Dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("缺少 ffprobe")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe 无法读取")
    return json.loads(result.stdout)


def numeric(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def inspect(root: Path, output: Path) -> Dict[str, Any]:
    records: List[Dict[str, Any]] = []
    hashes: Dict[str, List[str]] = {}
    for path in iter_files(root):
        relative = str(path.relative_to(root))
        size = path.stat().st_size
        kind = media_kind(path)
        record: Dict[str, Any] = {
            "path": str(path.resolve()),
            "relative_path": relative,
            "extension": path.suffix.lower(),
            "kind": kind,
            "bytes": size,
            "status": "unsupported" if kind == "unsupported" else "pending",
        }
        if size == 0:
            record.update({"status": "empty", "error": "zero-byte file"})
            records.append(record)
            continue
        file_hash = sha256(path)
        record["sha256"] = file_hash
        hashes.setdefault(file_hash, []).append(str(path.resolve()))
        if kind == "unsupported":
            records.append(record)
            continue
        try:
            metadata = probe(path)
            streams = metadata.get("streams", [])
            stream = next((item for item in streams if item.get("codec_type") == kind), None)
            if kind == "image":
                stream = next((item for item in streams if item.get("codec_type") == "video"), None)
            if not stream:
                raise RuntimeError(f"未发现 {kind} 流")
            duration = numeric(metadata.get("format", {}).get("duration"))
            if duration is None:
                duration = numeric(stream.get("duration"))
            record.update(
                {
                    "status": "valid",
                    "codec": stream.get("codec_name"),
                    "duration": duration,
                    "width": stream.get("width"),
                    "height": stream.get("height"),
                    "sample_rate": stream.get("sample_rate"),
                    "channels": stream.get("channels"),
                }
            )
        except Exception as exc:  # Keep the inventory going after one damaged file.
            record.update({"status": "unreadable", "error": str(exc)})
        records.append(record)

    duplicates = [paths for paths in hashes.values() if len(paths) > 1]
    counts: Dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    report = {
        "version": 1,
        "root": str(root),
        "non_destructive": True,
        "summary": {
            "files": len(records),
            "bytes": sum(record["bytes"] for record in records),
            "by_status": counts,
            "duplicate_groups": len(duplicates),
        },
        "duplicates": duplicates,
        "files": records,
        "cleanup_policy": "仅报告，不删除、不移动；需要清理时由用户明确确认目标。",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="无损盘点短视频素材库")
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"素材目录不存在：{root}")
    report = inspect(root, output)
    print(json.dumps({"output": str(output), "summary": report["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
