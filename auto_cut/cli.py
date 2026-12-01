"""Command-line entry point for Auto-Cut."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from . import media, workflow


def path(value):
    return Path(value).expanduser().resolve()


def inspect(args):
    root = media.material_root(args.source)
    output, sampling = workflow.sampling_output(args.output, root)
    media.binary("ffprobe")
    previous = workflow.read(args.previous) if args.previous else {}
    with workflow.new_folder(output) as stage:
        inventory = media.scan(root, previous, sampling)
        workflow.write(stage / "inventory.json", inventory)
        skeleton = [
            {"asset_id": row["asset_id"], "inspection_status": "not_checked",
             "description": "待判读", "sample_seconds": []}
            for row in inventory["assets"] if row["kind"] == "video" and row["status"] == "probed"
        ]
        workflow.write(stage / "reviews.template.json", skeleton)
    return {"output": str(output), **inventory["summary"]}


def sample(args):
    root = media.material_root(args.source_root)
    source = media.material_file(root, args.source)
    output, sampling = workflow.sampling_output(args.output, root)
    if source.is_relative_to(sampling):
        raise ValueError(f"Source is inside the sampling folder: {source}")
    with workflow.new_folder(output) as stage:
        result = media.sample(source, stage, args.start, args.end, args.count, args.times,
                              args.scene_threshold, args.native)
        workflow.write(stage / "evidence.json", result)
    return {"output": str(output), "sampled_frames": len(result["frames"]), "inspection_status": "not_checked"}


def archive(args):
    if not args.project.is_dir() or not args.source.is_dir():
        raise ValueError("Archive needs an existing, explicitly selected project and batch directory")
    return workflow.archive(args.project, args.source, args.phase, args.batch)


def export(args):
    return workflow.export(args.inventory, args.reviews, args.shots, args.decisions, args.output, args.project_type)


def compile_timeline(args):
    return workflow.compile_plan(args.library, args.plan, args.output)


def build(args):
    return workflow.draft(args.job, args.output_root, args.validate_only)


def verify(args):
    job, _ = workflow.validated_job(workflow.read(args.job))
    return workflow.verify_draft(job, args.draft_dir)


def doctor(_args):
    result = {name: media.binary(name) for name in ("ffmpeg", "ffprobe")}
    for name in result:
        media.run(name, ["-version"], timeout=10)
    return result


def parser():
    options = argparse.ArgumentParser(prog="auto-cut", description="Local video tagging and Jianying draft workflow")
    commands = options.add_subparsers(required=True, dest="command")
    commands.add_parser("doctor", help="Check FFmpeg and FFprobe").set_defaults(action=doctor)
    command = commands.add_parser("scan", help="Make a read-only media inventory")
    command.add_argument("source", help="Explicit material subfolder for this batch")
    command.add_argument("--output", required=True, help="New output subfolder inside the designated 采样 folder")
    command.add_argument("--previous", type=path, help="Earlier inventory.json, to preserve source IDs")
    command.set_defaults(action=inspect)
    command = commands.add_parser("sample", help="Extract a contact sheet and timestamped evidence")
    command.add_argument("source")
    command.add_argument("--source-root", required=True, help="Same material subfolder used for scan")
    command.add_argument("--output", required=True, help="New output subfolder inside the designated 采样 folder")
    command.add_argument("--start", type=float, default=0)
    command.add_argument("--end", type=float)
    command.add_argument("--count", type=int, default=9)
    command.add_argument("--times", nargs="+", type=float)
    command.add_argument("--scene-threshold", type=float)
    command.add_argument("--native", action="store_true", help="Keep full-size frames as well as a contact sheet")
    command.set_defaults(action=sample)
    command = commands.add_parser("archive", help="Store one explicitly selected historical batch")
    command.add_argument("--project", type=path, required=True)
    command.add_argument("--source", type=path, required=True)
    command.add_argument("--phase", type=int, choices=(1, 2), required=True)
    command.add_argument("--batch", required=True, help="YYYY-MM-DD_name")
    command.set_defaults(action=archive)
    command = commands.add_parser("export", help="Write and validate a Workbench import directory")
    command.add_argument("--inventory", type=path, required=True)
    command.add_argument("--reviews", type=path, required=True)
    command.add_argument("--shots", type=path)
    command.add_argument("--decisions", type=path)
    command.add_argument("--output", type=path, required=True)
    command.add_argument("--project-type", choices=("launch", "ads"), required=True)
    command.set_defaults(action=export)
    command = commands.add_parser("compile", help="Convert a reviewed edit plan to job.json")
    command.add_argument("--library", type=path, required=True)
    command.add_argument("--plan", type=path, required=True)
    command.add_argument("--output", type=path, required=True)
    command.set_defaults(action=compile_timeline)
    command = commands.add_parser("draft", help="Validate or generate a local Jianying draft")
    command.add_argument("--job", type=path, required=True)
    command.add_argument("--output-root", type=path, required=True)
    command.add_argument("--validate-only", action="store_true")
    command.set_defaults(action=build)
    command = commands.add_parser("verify", help="Check a generated Jianying draft against its job offline")
    command.add_argument("--job", type=path, required=True)
    command.add_argument("--draft-dir", type=path, required=True)
    command.set_defaults(action=verify)
    return options


def main():
    args = parser().parse_args()
    try:
        if sys.platform == "win32" and sys.prefix != sys.base_prefix:
            media_dir = Path(sys.prefix).parent / ".autocut-tools" / "ffmpeg" / "bin"
            if all((media_dir / name).is_file() for name in ("ffmpeg.exe", "ffprobe.exe")):
                os.environ["PATH"] = str(media_dir) + os.pathsep + os.environ.get("PATH", "")
        print(json.dumps(args.action(args), ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, RuntimeError, OSError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"auto-cut {args.command}: {exc}", file=sys.stderr)
        return 2
