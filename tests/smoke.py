"""Run the real CLI end to end against synthetic media."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from PIL import Image


def cli(*args, ok=True):
    completed = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "auto_cut", *map(str, args)],
                               capture_output=True, encoding="utf-8")
    if (completed.returncode == 0) != ok:
        raise AssertionError((args, completed.returncode, completed.stdout, completed.stderr))
    return json.loads(completed.stdout) if ok else completed.stderr


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test(root):
    cli("doctor")
    raw = root / "原片"
    raw.mkdir()
    repository = Path(__file__).resolve().parents[1]
    blocked = repository / root.name / "采样" / "初检"
    assert "outside the repository" in cli("scan", raw, "--output", blocked, ok=False)
    assert not blocked.exists()
    nested = raw / "同批子目录"
    nested.mkdir()
    video = nested / "样板.mp4"
    voice = root / "voice.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=360x640:rate=25:duration=4", "-c:v", "mpeg4", str(video)], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=400:duration=2", "-c:a", "pcm_s16le", str(voice)], check=True)
    shutil.copyfile(video, nested / "样板副本.mp4")
    outside = root / "其他素材"
    outside.mkdir()
    outside_video = outside / "范围外.mp4"
    shutil.copyfile(video, outside_video)
    (outside / "范围外.txt").touch()
    link = raw / "跨目录"
    if sys.platform == "win32":
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/j", str(link), str(outside)],
                       check=True, capture_output=True)
    else:
        link.symlink_to(outside, target_is_directory=True)
    original = video.read_bytes()
    sampling = raw / "采样"
    batch = sampling / "测试批次" / "初检"
    rejected = sampling / "越界输出"
    unsorted = root / "未指定采样"
    assert "filesystem or share root" in cli("scan", root.anchor, "--output", rejected, ok=False)
    assert "material folder explicitly" in cli("scan", "./", "--output", rejected, ok=False)
    assert "real directory" in cli("scan", link, "--output", rejected, ok=False)
    assert "designated 采样 folder" in cli("scan", raw, "--output", unsorted, ok=False)
    assert "real directory" in cli("scan", raw, "--output", link / "采样" / "初检", ok=False)
    assert not sampling.exists() and not unsorted.exists() and not (outside / "采样").exists()
    knowledge = root / "客户知识.json"
    save(knowledge, {"schema": "auto-cut.customer-knowledge/v1", "gaps": [],
                     "sources": [{"id": "D01", "filename": "sample.txt"}],
                     "facts": [{"id": "F001", "category": "产品", "subject": "演示卡", "field": "外观",
                                "status": "已证实", "values": ["合成色块"],
                                "evidence": [{"source_id": "D01", "quote": "演示卡带合成色块"}],
                                "visual_cues": [{"kind": "外观结构", "term": "合成色块"}]}]})
    cli("scan", raw, "--knowledge", knowledge, "--output", batch)
    assert (batch / "素材识别指南.md").is_file()
    assert read(batch / "reviews.template.json")[0]["recognition"] == []
    assert sampling.is_dir()
    inventory = batch / "inventory.json"
    snapshot = read(inventory)
    asset, = snapshot["assets"]
    assert snapshot["skipped"] == [] and Path(asset["source_path"]).parent == nested
    assert asset["display_orientation"] == "portrait" and len(asset["aliases"]) == 1
    assert "already exists" in cli("scan", raw, "--output", batch, ok=False)
    proxy = sampling / "上次复核代理.mp4"
    shutil.copyfile(video, proxy)
    incremental = sampling / "补检批次" / "初检"
    cli("scan", raw, "--output", incremental, "--previous", inventory)
    assert read(incremental / "inventory.json")["assets"] == [asset]
    assert "recognition" not in read(incremental / "inventory.json")

    source = Path(asset["source_path"])
    assert "--source-root" in cli("sample", source, "--output", rejected, ok=False)
    assert "outside the material folder" in cli("sample", raw / ".." / outside_video.relative_to(root),
                                               "--source-root", raw, "--output", rejected, ok=False)
    assert "link or junction" in cli("sample", link / outside_video.name,
                                     "--source-root", raw, "--output", rejected, ok=False)
    assert "inside the sampling folder" in cli("sample", proxy, "--source-root", raw,
                                               "--output", rejected, ok=False)
    assert "designated 采样 folder" in cli("sample", source, "--source-root", raw,
                                          "--output", unsorted, ok=False)
    assert not rejected.exists() and not unsorted.exists()
    cli("sample", source, "--source-root", raw, "--output", batch / "证据", "--start", 0.3, "--end", 2.7,
        "--times", 0.4, 1.2, 2.6, "--native", "--scene-threshold", 0.4)
    evidence = read(batch / "证据" / "evidence.json")
    assert len(evidence["frames"]) == 3 and evidence["status"] == "sampled"
    with Image.open(batch / "证据" / evidence["frames"][0]["frame"]) as frame:
        assert frame.size == (360, 640)
    assert (batch / "证据" / evidence["contact_sheet"]).is_file()

    project = root / "项目"
    project.mkdir()
    current = project / "工作台导入"
    reviews = batch / "reviews.json"
    review_batch = batch.parent / "复核"
    review_batch.mkdir()
    shots = review_batch / "shots.json"
    decisions = review_batch / "decisions.json"
    aid = asset["asset_id"]
    cli("export", "--inventory", inventory, "--reviews", batch / "reviews.template.json",
        "--output", current, "--project-type", "launch", ok=False)
    assert not current.exists()
    save(reviews, [{"asset_id": aid, "description": "合成色块", "inspection_status": "inspected",
                    "recognition": [{"time": 0.4, "observed": "可见合成色块"}],
                    "sample_seconds": [frame["requested_seconds"] for frame in evidence["frames"]],
                    "contact_sheet": "证据/contact-sheet.jpg"}])
    common = {"asset_id": aid, "description": "合成色块", "duty": "样板外观",
              "review_status": "approved", "review_method": "已核区间", "limits": "测试画面"}
    save(shots, [{**common, "shot_id": "S01", "source_in": 0.4, "source_out": 1.7, "grade": "A",
                  "recognition": [{"time": 0.4, "observed": "可见合成色块", "fact_ids": ["F001"]}]},
                 {**common, "shot_id": "S02", "source_in": 2.0, "source_out": 3.5, "grade": "B"},
                 {**common, "shot_id": "C01", "source_in": 0, "source_out": 0.3, "grade": "C"}])
    save(decisions, [{"asset_id": aid, "decision": "approved", "reason": "两个测试窗口通过"}])
    archived = cli("archive", "--project", project, "--source", batch, "--phase", 1, "--batch", "2026-11-27_测试")
    with ZipFile(Path(archived["output"]) / "证据原件.zip") as package:
        assert package.testzip() is None and "证据/contact-sheet.jpg" in package.namelist()
    args = ["--inventory", inventory, "--reviews", reviews, "--shots", shots, "--decisions", decisions]
    wrong_inventory = batch / "out-of-scope-inventory.json"
    save(wrong_inventory, {**snapshot, "assets": [{**asset, "source_path": str(outside_video)}]})
    assert "outside the material folder" in cli("export", "--inventory", wrong_inventory, *args[2:],
                                               "--output", current, "--project-type", "ads", ok=False)
    assert not current.exists()
    result = cli("export", *args, "--output", current, "--project-type", "ads")
    assert result["formal_sources"] == 1 and result["formal_windows"] == 2
    formal, = read(current / "shot_library.json")
    review = read(current / "review_records.json")[0]["recognition"][0]
    assert review["suggested_fact_ids"] == ["F001"] and not review["fact_ids"]
    assert formal["windows"][0]["recognition"][0]["fact_ids"] == ["F001"]
    assert "recognition" not in formal["windows"][1] and not formal["windows"][0].get("evidence_verified")
    assert formal["shot_id"] == "S01" and [wing["shot_id"] for wing in formal["windows"]] == ["S01", "S02"]
    cli("export", *args, "--output", current, "--project-type", "ads", ok=False)

    plan = root / "edit-plan.json"
    job = root / "job.json"
    script = {
        "draft_name": "样稿01", "canvas": {"width": 360, "height": 640, "fps": 25},
        "visuals": [{"shot_id": "S01", "start": 0, "duration": 1},
                    {"shot_id": "S02", "start": 1, "duration": 1}],
        "voice": [{"path": "voice.wav", "start": 0, "duration": 2}],
        "captions": [{"start": 0, "duration": 1.5, "text": "测试字幕"}],
        "titles": [{"start": 0, "duration": 1.5, "text": "测试标题"}],
    }
    script["visuals"][0]["duration"] = 1.5
    save(plan, script)
    assert "exceeds the approved window" in cli("compile", "--library", current / "shot_library.json",
                                               "--plan", plan, "--output", job, ok=False)
    script["visuals"][0]["duration"] = 1
    save(plan, script)
    cli("compile", "--library", current / "shot_library.json", "--plan", plan, "--output", job)
    drafts = root / "草稿"
    cli("draft", "--job", job, "--output-root", drafts, "--validate-only")
    assert not drafts.exists()
    result = cli("draft", "--job", job, "--output-root", drafts)
    assert result["verification"] == "structure_passed_editor_not_opened"
    draft_dir = Path(result["draft_dir"])
    report = read(draft_dir / "verification.json")
    manifest = read(Path(result["manifest"]))
    assert report["offline_verified"] and report["embedded_assets_checked"] == 2 + int(manifest["caption_font_embedded"])
    assert manifest["caption_font"] == "CC-Glee"
    assert report["track_counts"] == {"visuals": 2, "voice": 1, "captions": 1, "titles": 1}
    verify = ["verify", "--job", job, "--draft-dir", draft_dir]
    assert cli(*verify)["offline_verified"]
    assert video.read_bytes() == original
    content, info = draft_dir / "draft_content.json", draft_dir / "draft_info.json"
    picture = read(content)
    assert picture["duration"] == 2_000_000 and len(picture["tracks"]) == 4

    source_range = picture["tracks"][0]["segments"][0]["source_timerange"]
    source_range["start"] += 1_000
    save(content, picture)
    save(info, picture)
    assert "Draft source timing" in cli(*verify, ok=False)
    source_range["start"] -= 1_000
    text_material = picture["materials"]["texts"][0]
    style = json.loads(text_material["content"])["styles"][0]
    assert style["size"] == 10 and not style["strokes"] and style["font"]["id"] == "7428153662695805478"
    correct_text = text_material["content"]
    text_material["content"] = json.dumps({**json.loads(correct_text), "text": "错字幕"})
    save(content, picture)
    save(info, picture)
    assert "Draft text does not match" in cli(*verify, ok=False)
    text_material["content"] = correct_text
    save(content, picture)
    save(info, picture)
    media = Path(read(Path(result["manifest"]))["embedded_assets"][0]["path"])
    data = media.read_bytes()
    media.write_bytes(data + b"tampered")
    assert "Embedded asset verification failed" in cli(*verify, ok=False)
    media.write_bytes(data)
    assert cli(*verify)["offline_verified"]

    script_file = root / "视频脚本.json"
    spoken = [f"第 {part} 段字幕" for part in range(1, 7)]
    save(script_file, {"schema": "auto-cut.customer-scripts/v1", "standard": {"sha256": "f" * 64},
                       "scripts": [{"id": "V01", "segments": [
                           {"id": f"S{i}", "spoken": line, "fact_ids": ["F001"] if i == 3 else []}
                           for i, line in enumerate(spoken, 1)
                       ]}]})
    script.update(draft_name="定稿绑定样稿", script={"file": script_file.name, "video_id": "V01"},
                  captions=[{"start": index * 0.25, "duration": 0.25, "text": line}
                            for index, line in enumerate(spoken)])
    script["visuals"][0]["script_segment"] = "S2"
    script["visuals"][1]["script_segment"] = "S5"
    bound_job = root / "bound-job.json"
    compile_bound = ["compile", "--library", current / "shot_library.json", "--plan", plan, "--output", bound_job]
    script["captions"][0]["text"] = "偏离定稿"
    save(plan, script)
    assert "字幕与定稿不一致" in cli(*compile_bound, ok=False)
    assert not bound_job.exists()
    script["captions"][0]["text"] = spoken[0]
    save(plan, script)
    cli(*compile_bound)
    locked = read(bound_job)["script"]
    assert locked["segments"][2]["fact_ids"] == ["F001"]
    assert len(locked["sha256"]) == 64
    result = cli("draft", "--job", bound_job, "--output-root", drafts)
    assert result["track_counts"]["captions"] == 6
    assert result["script"]["video_id"] == "V01"
    assert cli("verify", "--job", bound_job, "--draft-dir", result["draft_dir"])["script"]["sha256"] == locked["sha256"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="autocut-smoke-") as directory:
        test(Path(directory))
    print("Auto-Cut smoke test passed")
