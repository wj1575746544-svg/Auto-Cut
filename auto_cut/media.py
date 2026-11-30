"""Read-only media inventory and timestamped visual evidence."""

from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from PIL import Image, ImageDraw

from ._vendor.inspect_assets import media_kind, sha256

EXTRA_VIDEO = {".flv", ".mts", ".m2ts", ".mxf", ".wmv"}


def absolute_path(value):
    return Path(os.path.abspath(Path(value).expanduser()))


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def material_root(value):
    if not value or not str(value).strip() or Path(value) == Path("."):
        raise ValueError("Specify the material folder explicitly")
    root = absolute_path(value)
    if root == Path(root.anchor):
        raise ValueError("Specify a material subfolder, not a filesystem or share root")
    for folder in (*reversed(root.parents[:-1]), root):
        info = folder.lstat()
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Material folder must be a real directory: {folder}")
    return root


def material_file(root, value):
    path = absolute_path(value)
    if path == root or not path.is_relative_to(root):
        raise ValueError(f"Source is outside the material folder: {path}")
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        info = current.lstat()
        if is_link(info):
            raise ValueError(f"Source path contains a link or junction: {current}")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Source must be a regular media file: {path}")
    return path


def material_files(root, excluded):
    folders = [root]
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                if path == excluded:
                    continue
                info = entry.stat(follow_symlinks=False)
                if is_link(info):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    folders.append(path)
                elif stat.S_ISREG(info.st_mode):
                    yield path


def binary(name):
    command = shutil.which(name)
    if not command:
        raise ValueError(f"Missing dependency on PATH: {name}")
    return command


def run(name, args, timeout=90):
    result = subprocess.run([binary(name), *map(str, args)], capture_output=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{name}: exit {result.returncode}")
    return result


def metadata(path, kind):
    result = run("ffprobe", ["-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    info = json.loads(result.stdout)
    streams = info["streams"]
    expected = "video" if kind == "image" else kind
    stream = next((row for row in streams if row["codec_type"] == expected
                   and not row.get("disposition", {}).get("attached_pic")), None)
    if stream is None:
        raise ValueError(f"No {expected} stream")
    values = (stream.get("duration"), info.get("format", {}).get("duration"))
    duration = next((float(item) for item in values if item not in (None, "", "N/A")), None)
    if kind != "image" and (duration is None or not math.isfinite(duration) or duration <= 0):
        raise ValueError("Missing media duration")
    matrix = next((item["rotation"] for item in stream.get("side_data_list", []) if "rotation" in item), None)
    tag = stream.get("tags", {}).get("rotate")
    angle = float(matrix if matrix is not None else tag or 0) % 360
    if not math.isfinite(angle):
        raise ValueError("Invalid rotation")
    w, h = stream.get("width"), stream.get("height")
    if angle in (90, 270):
        display_w, display_h = h, w
    elif angle in (0, 180):
        display_w, display_h = w, h
    else:
        display_w, display_h = None, None
    orientation = ("portrait" if display_w < display_h else
                   "landscape" if display_w > display_h else "square") if display_w and display_h else "unknown"
    return {"duration_sec": duration, "width": w, "height": h, "display_width": display_w,
            "display_height": display_h, "display_orientation": orientation,
            "rotation": angle, "orientation_basis": "display matrix" if matrix is not None else "rotate tag" if tag is not None else "encoded dimensions",
            "fps": stream.get("avg_frame_rate"), "codec": stream.get("codec_name"),
            "has_audio": any(row["codec_type"] == "audio" for row in streams)}


def scan(root, previous, excluded=None):
    historical = {asset["sha256"]: asset for asset in previous.get("assets", []) if asset.get("sha256")}
    assets, by_digest, skipped = [], {}, []
    for path in sorted(material_files(root, excluded)):
        kind = "video" if path.suffix.lower() in EXTRA_VIDEO else media_kind(path)
        if kind == "unsupported":
            skipped.append(str(path))
            continue
        fallback = "AC-PATH-" + hashlib.sha256(str(path).encode()).hexdigest()[:24]
        record = {"source_path": str(path), "original_path": str(path), "kind": kind, "aliases": [],
                  "asset_id": fallback}
        try:
            info = path.stat()
            record.update(bytes=info.st_size, mtime_ns=info.st_mtime_ns)
            if not record["bytes"]:
                raise ValueError("Empty file")
            digest = sha256(path)
            if digest in by_digest:
                by_digest[digest]["aliases"].append(str(path))
                continue
            prior = historical.get(digest, {})
            record.update(sha256=digest, asset_id=prior.get("asset_id", f"AC-{digest[:32]}"),
                          original_path=prior.get("original_path", str(path)))
            by_digest[digest] = record
            record.update(metadata(path, kind), status="probed")
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            record.update(status="unreadable", error=str(exc))
        assets.append(record)
    active = set(by_digest)
    return {"root": str(root), "assets": assets, "skipped": skipped,
            "summary": dict(Counter(asset["status"] for asset in assets)),
            "missing_previous_ids": [asset["asset_id"] for digest, asset in historical.items() if digest not in active]}


def cuts(path, threshold):
    if not 0 < threshold < 1:
        raise ValueError("--scene-threshold must be between 0 and 1")
    result = run("ffmpeg", ["-hide_banner", "-nostdin", "-an", "-i", path, "-map", "0:v:0",
                            "-vf", f"select=gt(scene\\,{threshold}),showinfo", "-f", "null", "-"], timeout=600)
    return [float(value) for value in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", result.stderr)]


def sample(path, output, start, end, count, times, threshold, native=False):
    info = metadata(path, "video")
    duration = info["duration_sec"]
    stop = duration if end is None else end
    if not 0 <= start < stop <= duration or not 1 <= count <= 48:
        raise ValueError("Require 0 <= start < end <= duration and 1–48 sample frames")
    if times is not None and (not times or len(times) > 48 or any(not start <= t < stop for t in times)):
        raise ValueError("--times must contain 1–48 finite offsets within [start, end)")
    points = times if times is not None else [start + (stop - start) * (i + 0.5) / count for i in range(count)]
    changes = [p for p in cuts(path, threshold) if start <= p < stop] if threshold is not None else []
    points = sorted(set(points))
    frames = []
    for index, seconds in enumerate(points):
        name = f"frame-{index + 1:02}.jpg"
        # FFmpeg applies the stream's display rotation. Optional native files retain detail.
        scale = [] if native else ["-vf", "scale=320:180:force_original_aspect_ratio=decrease"]
        run("ffmpeg", ["-nostdin", "-v", "error", "-ss", f"{seconds:.6f}", "-i", path,
                       "-map", "0:v:0", "-frames:v", "1", *scale,
                       "-q:v", "3", output / name])
        if (output / name).is_file():
            frames.append({"requested_seconds": round(seconds, 6), "frame": name})
    if not frames:
        raise ValueError("No sample frames decoded")
    columns = min(4, len(frames))
    rows = (len(frames) + columns - 1) // columns
    with Image.new("RGB", (columns * 332, rows * 212), "#16202a") as sheet:
        draw = ImageDraw.Draw(sheet)
        for index, row in enumerate(frames):
            x, y = index % columns * 332, index // columns * 212
            with Image.open(output / row["frame"]) as picture:
                picture.thumbnail((320, 180))
                sheet.paste(picture, (x + (332 - picture.width) // 2, y + (180 - picture.height) // 2))
            draw.text((x + 8, y + 187), f"{row['requested_seconds']:.3f} s", fill="white")
        sheet.save(output / "contact-sheet.jpg")
    return {"source_path": str(path), "method": "ffmpeg_timestamp_sampling", "status": "sampled",
            "range": {"in": start, "out": stop}, "frames": frames, "scene_candidates_sec": changes,
            "contact_sheet": "contact-sheet.jpg", "duration_sec": duration, "native_frames": native}
