"""Workbench handoff, batch archive, and validated draft assembly."""

from contextlib import contextmanager
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from ._vendor import build_jianying_draft as builder
from ._vendor.inspect_assets import sha256
from . import draft_defaults as defaults, narration, presentation, recognition
from .media import EXTRA_VIDEO, absolute_path, is_link, material_file, material_root
from .output_paths import external_output

OBSERVED = {"inspected", "sampled_and_reviewed", "first_review_complete"}
DECISIONS = {"approved", "pending", "reference", "duplicate", "excluded"}
PHASES = {1: "01_视频初检", 2: "02_正式入库"}
MEDIA_SUFFIXES = builder.VIDEO_EXTENSIONS | builder.AUDIO_EXTENSIONS | EXTRA_VIDEO
SAFE_LABEL = re.compile(r'^[^<>:"/\\|?*\x00-\x1f]+$')


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def write(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(dump(data))


def clean_label(name):
    if (not isinstance(name, str) or not SAFE_LABEL.fullmatch(name) or name != name.strip()
        or name.endswith(".") or name.split(".")[0].upper() in
        {"CON", "PRN", "AUX", "NUL", *("COM" + str(i) for i in range(1, 10)),
         *("LPT" + str(i) for i in range(1, 10))}):
        raise ValueError(f"Unsafe folder name: {name!r}")
    return name


def sampling_output(value, source_root):
    destination = absolute_path(value)
    external_output(destination)
    sampling = next((folder for folder in reversed(destination.parents) if folder.name == "采样"), None)
    if sampling is None:
        raise ValueError("Tagging output must be a new subfolder of the designated 采样 folder")
    for folder in reversed(destination.parents[:-1]):
        try:
            info = folder.lstat()
        except FileNotFoundError:
            break
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Tagging output parent must be a real directory: {folder}")
    # Match the selected media tree even when Windows exposes it through a mapped drive.
    physical_root, physical_sampling = source_root.resolve(), sampling.resolve()
    if physical_root.is_relative_to(physical_sampling):
        raise ValueError("The designated 采样 folder cannot contain the material folder")
    if physical_sampling.is_relative_to(physical_root):
        sampling = source_root / physical_sampling.relative_to(physical_root)
    return destination, sampling


@contextmanager
def new_folder(destination):
    destination = external_output(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".auto-cut-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "result"
        stage.mkdir()
        yield stage
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Output already exists: {destination}")
        stage.rename(destination)


def rows(value, label):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{label} must be a JSON array of objects")
    return value


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be non-empty text")
    return value.strip()


def seconds(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a finite non-negative number") from None
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} must be a finite non-negative number")
    return value


def evidence_path(value, base):
    if not isinstance(value, str) or not value.strip():
        return None
    return str((base / value).resolve())


def observed_rows(assets, reviews, decisions, review_base):
    seen, result = set(), []
    for review in rows(reviews, "review_records"):
        aid = text(review.get("asset_id"), "review asset_id")
        if aid not in assets or aid in seen:
            raise ValueError(f"Unknown or duplicate review asset: {aid}")
        seen.add(aid)
        asset = assets[aid]
        if asset.get("kind") != "video":
            raise ValueError(f"Review requires a video: {aid}")
        description = text(review.get("description"), f"{aid}.description")
        status = text(review.get("inspection_status"), f"{aid}.inspection_status")
        if status not in OBSERVED | {"not_checked", "unreadable", "unreviewed"}:
            raise ValueError(f"Unsupported inspection status: {status}")
        points = review.get("sample_seconds", [])
        if not isinstance(points, list):
            raise ValueError(f"{aid}.sample_seconds must be an array")
        points = sorted({seconds(t, f"{aid}.sample_seconds") for t in points})
        duration = asset.get("duration_sec") or 0
        if points and (not duration or points[-1] >= duration):
            raise ValueError(f"Sample time is outside the source: {aid}")
        if status in OBSERVED and (asset["status"] != "probed" or not points):
            raise ValueError(f"An inspected source needs actual sample timestamps: {aid}")
        row = {**review, **asset, "library": "inspection", "description": description,
               "sample_seconds": points, "status": status, "inspection_status": status}
        if review.get("contact_sheet"):
            row["contact_sheet"] = evidence_path(review["contact_sheet"], review_base)
        disposition = decisions[aid]["decision"] if aid in decisions else None
        if status not in OBSERVED or disposition in {"reference", "duplicate", "excluded"}:
            row["excluded"] = True
            row["blocked_ranges"] = [{"in": 0, "out": duration or 86400}]
        result.append(row)
    return result


def formal_rows(assets, reviewed, shots, decisions, source_root, recognition_index=None):
    seen, grouped, duties = set(), {}, {}
    for shot in rows(shots, "shots"):
        aid, sid = (text(shot.get(field), field) for field in ("asset_id", "shot_id"))
        if sid in seen or aid not in assets:
            raise ValueError(f"Unknown source or duplicate shot ID: {aid}/{sid}")
        seen.add(sid)
        if shot.get("review_status") != "approved" or shot.get("grade") not in {"A", "B"}:
            continue
        if (aid not in reviewed or aid not in decisions or decisions[aid]["decision"] != "approved"
            or decisions[aid].get("excluded")):
            raise ValueError(f"Approved shot needs inspected media and an approved source decision: {sid}")
        asset = assets[aid]
        start, end = (seconds(shot.get(field), field) for field in ("source_in", "source_out"))
        if not start < end <= asset["duration_sec"]:
            raise ValueError(f"Invalid interval: {sid}")
        if aid not in grouped:
            if not grouped:
                source_root = material_root(source_root)
            source = material_file(source_root, asset["source_path"])
            if asset.get("sha256"):
                info = source.stat()
                if (info.st_size, info.st_mtime_ns) != (asset.get("bytes"), asset.get("mtime_ns")) and sha256(source) != asset["sha256"]:
                    raise ValueError(f"Source content changed since initial inspection: {aid}")
        for field in ("description", "duty", "review_method"):
            text(shot.get(field), f"{sid}.{field}")
        limits = shot.get("limits") or ""
        if not isinstance(limits, str):
            raise ValueError(f"{sid}.limits must be text")
        group = grouped.setdefault(aid, {**asset, "library": "official", "review_status": "approved",
                                         "windows": [], "description": [], "duty": [], "flags": [], "grade": "A"})
        if shot["grade"] == "B":
            group["grade"] = "B"
        if any((w["in"], w["out"]) == (start, end) for w in group["windows"]):
            raise ValueError(f"Reuse the shot_id for identical source windows: {sid}")
        window = {"in": start, "out": end, "shot_id": sid, "grade": shot["grade"],
                  "description": shot["description"], "duty": shot["duty"],
                  "note": limits, "review_method": shot["review_method"], "evidence": shot.get("evidence")}
        observations = recognition.observations(shot, recognition_index, window=(start, end))
        if observations:
            window["recognition"] = observations
            window["knowledge_sha256"] = recognition_index["knowledge_sha256"]
        for field in ("scores", "difference", "evidence_verified", "product_complete", "action_end"):
            if field in shot:
                window[field] = shot[field]
        sound = narration.sound_settings({}, shot)
        if sound["volume"]:
            if not asset.get("has_audio"):
                raise ValueError(f"{sid}: sound_duty requires source audio")
            window.update(sound_duty=sound["sound_duty"], sound_level=sound["sound_level"])
        group["windows"].append(window)
        group["description"].append(shot["description"])
        group["duty"].append(shot["duty"])
        if limits:
            group["flags"].append(limits)
        duties.setdefault(shot["duty"], []).append(sid)
    for row in grouped.values():
        row["windows"].sort(key=lambda w: (w["in"], w["out"]))
        row["shot_id"] = row["windows"][0]["shot_id"]
        for field in ("description", "duty", "flags"):
            row[field] = " / ".join(dict.fromkeys(row[field]))
    return grouped, duties


def export(inventory, review_path, shot_path, decision_path, output, project_type):
    output = external_output(output)
    snapshot = read(inventory)
    scanned = rows(snapshot.get("assets"), "inventory assets")
    ids = [asset["asset_id"] for asset in scanned if asset.get("asset_id")]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate asset_id in inventory")
    assets = {asset["asset_id"]: asset for asset in scanned if asset.get("asset_id")}
    decisions = {}
    if decision_path:
        for row in rows(read(decision_path), "asset_decisions"):
            aid = text(row.get("asset_id"), "decision asset_id")
            if aid not in assets or aid in decisions or row.get("decision") not in DECISIONS:
                raise ValueError(f"Unknown, duplicate or invalid source decision: {aid}")
            text(row.get("reason"), f"{aid}.reason")
            decisions[aid] = row
    inspections = observed_rows(assets, read(review_path), decisions, review_path.parent)
    index = snapshot.get("recognition")
    for row in inspections:
        if "recognition" in row:
            samples = row["sample_seconds"] if row["inspection_status"] in OBSERVED else []
            row["recognition"] = recognition.observations(row, index, samples=samples)
    reviewed = {row["asset_id"] for row in inspections if row["inspection_status"] in OBSERVED}
    usable_reviewed = reviewed - {row["asset_id"] for row in inspections if row.get("excluded")}
    official, duties = formal_rows(assets, usable_reviewed, read(shot_path) if shot_path else [],
                                   decisions, snapshot.get("root"), index)
    if not reviewed or project_type == "ads" and not official:
        raise ValueError("launch needs inspected video; ads also needs an approved shot")
    for aid, row in decisions.items():
        if row["decision"] == "approved" and aid not in official:
            raise ValueError(f"Approved source has no approved A/B windows: {aid}")
    for aid, asset in assets.items():
        if asset["kind"] == "video" and aid not in decisions:
            decisions[aid] = {"asset_id": aid, "decision": "pending", "reason": "No source decision supplied"}
    with new_folder(output) as stage:
        if index:
            recognition.save(stage, index)
        write(stage / "asset_inventory.json", {"inventory": {"assets": scanned}})
        write(stage / "review_records.json", inspections)
        write(stage / "shot_library.json", list(official.values()))
        write(stage / "asset_decisions.json", {"ledger": {"records": list(decisions.values())}})
        if duties:
            write(stage / "duty_index.json", {"index": {"records": [
                {"duty": duty, "shot_ids": ids} for duty, ids in sorted(duties.items())
            ]}})
    return {"output": str(output), "inventory": len(scanned), "inspection_rows": len(inspections),
            "inspected_sources": len(reviewed), "formal_sources": len(official),
            "formal_windows": sum(len(row["windows"]) for row in official.values())}


def archive(project, source, phase, label):
    project = external_output(project)
    if not project.is_dir() or not source.is_dir():
        raise ValueError("Archive needs an existing, explicitly selected project and batch directory")
    clean_label(label)
    date.fromisoformat(label[:10])
    if len(label) < 12 or label[10] != "_":
        raise ValueError("Batch label must be YYYY-MM-DD_name")
    output = external_output(project / "历史归档" / PHASES[phase] / label)
    if output.resolve().is_relative_to(source) or source.is_relative_to(project / "历史归档"):
        raise ValueError("Archive output and source batch must be separate")
    files, linked = [], []
    with new_folder(output) as stage:
        package = stage / "证据原件.zip"
        with ZipFile(package, "x", ZIP_DEFLATED) as bundle:
            for path in sorted(source.rglob("*")):
                if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(source):
                    continue
                rel = path.relative_to(source).as_posix()
                if path.suffix.lower() in MEDIA_SUFFIXES:
                    linked.append(rel)
                    continue
                before = path.stat()
                bundle.write(path, rel)
                after = path.stat()
                if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                    raise ValueError(f"Source changed during copy: {rel}")
                info = bundle.getinfo(rel)
                files.append({"path": rel, "bytes": info.file_size, "crc32": f"{info.CRC:08x}"})
        if not files:
            raise ValueError("Batch contains no archivable records or evidence")
        with ZipFile(package) as bundle:
            if error := bundle.testzip():
                raise ValueError(f"Bad archive entry: {error}")
        write(stage / "归档清单.json", {"source": str(source), "phase": phase, "batch": label,
                                      "files": files, "media_at_source": linked, "sha256": sha256(package)})
    return {"output": str(output), "files": len(files), "media_at_source": len(linked)}


def lock_script(binding, base):
    if not isinstance(binding, dict):
        raise ValueError("plan.script must provide file and video_id")
    source = (base / text(binding.get("file"), "script.file")).resolve()
    video = text(binding.get("video_id"), "script.video_id")
    raw = source.read_bytes()
    bundle = json.loads(raw.decode("utf-8-sig"))
    if bundle.get("schema") != "auto-cut.customer-scripts/v1":
        raise ValueError("script.file must be an Auto-Cut 视频脚本.json")
    matches = [entry for entry in rows(bundle.get("scripts"), "scripts") if entry.get("id") == video]
    if len(matches) != 1:
        raise ValueError(f"script.video_id must identify exactly one script: {video}")
    segments = [{key: part[key] for key in ("id", "spoken", "fact_ids", "visual_status", "kind", "requires_evidence", "claim_type") if key in part}
                for part in rows(matches[0].get("segments"), f"{video}.segments")]
    if not segments or len({text(part.get("id"), "script segment ID") for part in segments}) != len(segments):
        raise ValueError(f"{video} has missing or duplicate script segments")
    return {"file": str(source), "sha256": hashlib.sha256(raw).hexdigest(), "video_id": video,
            "standard": bundle.get("standard"), "segments": segments,
            **{k: matches[0][k] for k in ("audience", "title", "hook") if k in matches[0]}}


def verify_script_lock(job):
    binding = job["script"]
    segments = rows(binding["segments"], "script.segments")
    captions = sorted(job.get("captions", []), key=lambda row: seconds(row.get("start"), "caption.start"))
    if job.get("standard_version") == defaults.STANDARD:
        captions = [{"text": p["spoken"], "id": p["script_segment"]} for p in job["voice"]]
        if [c["id"] for c in captions] != [s["id"] for s in segments]:
            raise ValueError("Script segment order changed")
    if len(captions) != len(segments):
        raise ValueError(f"{binding['video_id']} needs one caption per approved script segment")
    for caption, segment in zip(captions, segments):
        if caption.get("text") != text(segment.get("spoken"), "script.spoken"):
            raise ValueError(f"字幕与定稿不一致：{binding['video_id']} / {segment['id']}")
    segment_ids = {part["id"] for part in segments}
    for visual in job["visuals"]:
        if visual.get("script_segment") not in segment_ids:
            raise ValueError(f"配镜缺少有效的 script_segment：{binding['video_id']}")


def approved_shots(library):
    selected = {}
    for group in rows(read(library), "shot_library"):
        if group.get("library") != "official" or group.get("review_status") != "approved" or group.get("excluded"):
            continue
        for window in rows(group.get("windows"), "windows"):
            sid = text(window.get("shot_id"), "window.shot_id")
            if sid in selected:
                raise ValueError(f"Duplicate shot: {sid}")
            if window.get("grade", group.get("grade")) in {"A", "B"}:
                selected[sid] = (group.get("source_path"), window)
    return selected


def compile_plan(library, plan_path, output, *, plan=None, usage=None, selected=None):
    output = external_output(output)
    if output.exists() or output.is_symlink():
        raise ValueError(f"Output already exists: {output}")
    if selected is None:
        selected = approved_shots(library)
    if plan is None:
        plan = read(plan_path)
    if "segments" not in plan or "draft_name" in plan:
        clean_label(plan.get("draft_name"))
    job = {key: plan[key] for key in ("draft_name", "canvas", "voice", "captions", "titles", "style") if key in plan}
    job.update(version=1, visuals=[])
    if "script" in plan:
        job["script"] = lock_script(plan["script"], plan_path.parent)
    if "segments" in plan:
        if usage is None:
            usage = narration.Usage()
            usage.anticipate([plan])
            try:
                history = defaults.draft_root()
            except ValueError:
                history = None
            if history:
                usage.load_history(history)
        audio = output.with_name(output.stem + "_voice")
        with new_folder(audio) as stage:
            narration.arrange(job, plan, selected, plan_path.parent, stage, usage)
            job, probes = validated_job(job)
            for item in job["voice"] + job.get("scene", []):
                item["path"] = str(audio / Path(item["path"]).name)
        write(output, job)
        return {"job": str(output), "visuals": len(job["visuals"]), "media_checked": probes,
                "warnings": job["warnings"],
                "reused_shots": [s["shot_id"] for s in job["visuals"] if s["prior_shot_uses"]]}
    for index, row in enumerate(rows(plan.get("visuals"), "plan.visuals")):
        sid = text(row.get("shot_id"), f"visuals[{index}].shot_id")
        if sid not in selected:
            raise ValueError(f"Timeline has an unapproved or missing shot: {sid}")
        path, window = selected[sid]
        begin = seconds(window["in"], f"{sid}.in")
        end = seconds(window["out"], f"{sid}.out")
        in_point = seconds(row.get("source_start", begin), f"{sid}.source_start")
        duration = seconds(row.get("duration"), f"{sid}.duration")
        if not duration or in_point < begin or in_point + duration > end + 1e-8:
            raise ValueError(f"Timeline exceeds the approved window: {sid}")
        visual = {"path": path, "source_start": in_point, "duration": duration, "shot_id": sid,
                  "start": seconds(row.get("start"), f"{sid}.start"), **narration.sound_settings(window, row)}
        if "script" in job:
            visual["script_segment"] = row.get("script_segment")
        job["visuals"].append(visual)
    for item in job.get("voice", []):
        item["path"] = str((plan_path.parent / item["path"]).resolve())
    job, probes = validated_job(job)
    write(output, job)
    return {"job": str(output), "visuals": len(job["visuals"]), "media_checked": probes}


def batch(library, plan_path, output, root=None, validate_only=False):
    plans = rows(read(plan_path), "batch plans")
    if not plans or any("segments" not in p for p in plans):
        raise ValueError("Provide narrated plans")
    output = external_output(output)
    selected, usage = approved_shots(library), narration.Usage()
    usage.anticipate(plans)
    if root is not None or not validate_only:
        root = external_output(root or defaults.draft_root()).resolve()
        usage.load_history(root)
    else:
        try:
            usage.load_history(defaults.draft_root())
        except ValueError:
            pass
    output.mkdir(parents=True, exist_ok=False)
    jobs = [compile_plan(library, plan_path, output / f"{i:03}.json", plan=p, usage=usage, selected=selected)
            for i, p in enumerate(plans, 1)]
    for entry in jobs:
        entry.update(draft(Path(entry["job"]), root, validate_only))
    write(output / "batch.json", jobs)
    return {"output": str(output), "projects": jobs}


def validated_job(job):
    clean_label(job.get("draft_name"))
    for kind in ("visuals", "voice", "captions", "titles", *defaults.EXTRA_TRACKS):
        for row in rows(job.get(kind, []), kind):
            for field in ("start", "duration", "source_start", "volume"):
                if field in row and row[field] is not None:
                    row[field] = seconds(row[field], f"{kind}.{field}")
    if "script" in job:
        verify_script_lock(job)
    job, errors, probes = builder.validate_job(job)
    if errors:
        raise ValueError("\n".join(errors))
    narration.check_timing(job, probes)
    return job, len(probes)


def verify_draft(job, out):
    manifest_path = out / "generation_manifest.json"
    manifest = read(manifest_path)
    content = read(out / "draft_content.json")
    meta = read(out / "draft_meta_info.json")
    name = job["draft_name"]
    if job.get("standard_version") == defaults.STANDARD:
        if not re.fullmatch(re.escape(name.rsplit("_V", 1)[0]) + r"_V\d{2,}", out.name):
            raise ValueError("Wrong versioned project name")
        name = out.name
    if (not content["id"] or content["id"] != meta["draft_id"] or content["id"] != manifest["draft_id"]
        or name != meta["draft_name"] or name != manifest["draft_name"] or name != out.name):
        raise ValueError("Draft name or ID does not match")
    cover = out / "draft_cover.jpg"
    for declared, actual in ((manifest["draft_dir"], out), (meta["draft_fold_path"], out),
                              (meta["draft_root_path"], out.parent), (meta["draft_cover"], cover)):
        if not Path(declared).is_absolute() or Path(declared).resolve() != actual:
            raise ValueError(f"Draft path does not match: {declared}")
    if content != read(out / "draft_info.json"):
        raise ValueError("Draft content and draft_info.json differ")
    canvas = {key: content["canvas_config"][key] for key in ("width", "height")}
    canvas["fps"] = content["fps"]
    if canvas != {key: job["canvas"][key] for key in canvas} or canvas != manifest["canvas"]:
        raise ValueError("Draft canvas or frame rate does not match")
    with Image.open(cover) as picture:
        picture.verify()

    assets = {}
    for item in rows(manifest["embedded_assets"], "embedded_assets"):
        path = Path(item["path"])
        if not path.is_absolute() or not path.resolve().is_relative_to(out / "assets"):
            raise ValueError(f"Embedded media is outside the draft: {path}")
        path = path.resolve()
        if path in assets or path.stat().st_size != item["bytes"] or sha256(path) != item["sha256"]:
            raise ValueError(f"Embedded asset verification failed: {path}")
        assets[path] = item["sha256"]

    specs = {"visuals": ("主画面", "video", "videos"), "voice": ("旁白", "audio", "audios"),
             "captions": ("基础字幕", "text", "texts"), "titles": ("段落标题", "text", "texts")}
    for key, label in defaults.EXTRA_TRACKS.items():
        if job.get(key):
            specs[key] = (label, "audio", "audios") if key == "scene" else (label, "text", "texts")
    tracks = rows(content["tracks"], "draft tracks")
    by_name = {track["name"]: track for track in tracks}
    if len(tracks) != len(by_name) or by_name.keys() != {spec[0] for key, spec in specs.items() if job[key]}:
        raise ValueError("Draft tracks do not match the job")
    counts = {key: len(job[key]) for key in specs}
    if manifest["track_counts"] != counts:
        raise ValueError("Draft segment counts do not match the job")

    end, fingerprints = 0, {}
    for key, (label, kind, group) in specs.items():
        if not job[key]:
            continue
        track = by_name[label]
        items = rows(track["segments"], f"{label} segments")
        if track["type"] != kind or len(items) != counts[key]:
            raise ValueError(f"Incorrect track type or segment count: {label}")
        entries = rows(content["materials"][group], group)
        materials = {row["id"]: row for row in entries}
        if len(materials) != len(entries):
            raise ValueError(f"Duplicate material ID: {group}")
        planned = sorted(job[key], key=lambda row: float(row["start"]))
        actual = sorted(items, key=lambda row: row["target_timerange"]["start"])
        for index, (expected, segment) in enumerate(zip(planned, actual), start=1):
            context = f"{label}[{index}]"
            start = round(float(expected["start"]) * 1_000_000)
            duration = round(float(expected["duration"]) * 1_000_000)
            if duration <= 0 or segment["target_timerange"] != {"start": start, "duration": duration}:
                raise ValueError(f"Draft timeline does not match: {context}")
            end = max(end, start + duration)
            material = materials.get(segment["material_id"])
            if material is None:
                raise ValueError(f"Draft material ID is missing: {context}")
            if kind == "text":
                body = json.loads(material["content"])
                if body["text"] != str(expected["text"]):
                    raise ValueError(f"Draft text does not match: {context}")
                if job.get("standard_version") == defaults.STANDARD:
                    if key == "captions" and material.get("line_max_width") != defaults.CAPTION_WIDTH:
                        raise ValueError(f"Incorrect caption width: {context}")
                    if key in defaults.MARKETING and (material["type"] != "text" or
                                                      not material.get("background_color")):
                        raise ValueError(f"Missing editable marketing label: {context}")
                if key == "captions" and manifest.get("caption_font"):
                    size = job.get("style", {}).get("caption_size", defaults.CAPTION_SIZE)
                    if (material.get("font_name") != defaults.FONT or material["type"] != "subtitle"
                            or material["line_feed"] or material["force_apply_line_max_width"] or not body["styles"]):
                        raise ValueError(f"Draft subtitle layout mismatch: {context}")
                    for run in body["styles"]:
                        font = run.get("font", {})
                        if (font.get("id") != defaults.FONT_ID or run["size"] != float(size)
                                or run.get("strokes")
                                or font.get("path") != material["font_path"]
                                or (manifest["caption_font_embedded"] and Path(font["path"]) not in assets)):
                            raise ValueError(f"Draft subtitle style mismatch: {context}")
                continue
            source = Path(expected["path"])
            if source not in fingerprints:
                fingerprints[source] = sha256(source)
            reference = Path(material["path"])
            if not reference.is_absolute() or assets.get(reference.resolve()) != fingerprints[source]:
                raise ValueError(f"Draft media reference does not match: {context}")
            source_start = round(float(expected.get("source_start", 0) if kind == "video" else 0) * 1_000_000)
            volume = float(expected.get("volume", 0 if kind == "video" else 1))
            if segment["source_timerange"] != {"start": source_start, "duration": duration} or segment["volume"] != volume:
                raise ValueError(f"Draft source timing or volume does not match: {context}")

    if content["duration"] != end or meta["tm_duration"] != end or round(manifest["duration_seconds"] * 1_000_000) != end:
        raise ValueError("Draft total duration does not match")
    result = {"valid": True, "draft_name": name, "draft_dir": str(out), "manifest": str(manifest_path),
              "duration_us": end, "track_counts": counts, "embedded_assets_checked": len(assets),
              "verification": "structure_passed_editor_not_opened", "offline_verified": True}
    if binding := job.get("script"):
        result["script"] = {key: binding[key] for key in ("video_id", "sha256", "standard")}
    return result


def draft(job_path, root=None, validate_only=False):
    if root is not None:
        root = external_output(root).resolve()
    job, probes = validated_job(read(job_path))
    result = {"valid": True, "draft_name": job["draft_name"], "media_checked": probes}
    if validate_only:
        return result
    if root is None:
        root = defaults.draft_root()
    if job.get("standard_version") == defaults.STANDARD:
        job["draft_name"] = presentation.next_version(job["draft_name"], root)
    out = external_output(root / job["draft_name"])
    if out.exists() or out.is_symlink():
        raise ValueError(f"Draft already exists: {out}")
    out = builder.build(job, root)
    result.update(verify_draft(job, out))
    if job.get("standard_version") == defaults.STANDARD:
        result.update(generated_on=date.today().isoformat(), shot_keys=[c["shot_key"] for c in job["visuals"]],
                      warnings=job["warnings"])
    write(out / "verification.json", result)
    return result
