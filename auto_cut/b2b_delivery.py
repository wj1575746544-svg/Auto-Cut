"""Two approval boundaries and local handoff files for factory scripts."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from . import b2b_planning as bp, customer_knowledge, recognition, shot_rules, workflow
from .customer_model import factory_standard
from .draft_defaults import MIN_SHOT_SECONDS, MAX_SHOT_SECONDS
from math import ceil

TOPICS = "选题方案.json"
PENDING = "待审脚本.json"
KNOWLEDGE = customer_knowledge.KNOWLEDGE_FILENAME


def book(path, headers, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    sheet = wb.active
    sheet.title = path.stem
    sheet.freeze_panes = "B2"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    for n, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(n)].width = 40 if header in (
            "采购问题", "画面要求", "选题", "评分依据", "限制或驳回原因", "对应段落", "执行说明") else 18
    for i, row in enumerate(sheet.rows, 1):
        sheet.row_dimensions[i].height = 30 if i == 1 else 74
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            if i == 1:
                cell.fill = PatternFill("solid", fgColor="16385A")
                cell.font = Font(color="FFFFFF", bold=True)
            elif i % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="EAF3F5")
    sheet.auto_filter.ref = sheet.dimensions
    wb.save(path)


def seal(output, filename, payload):
    fingerprint = sha256(workflow.dump(payload).encode()).hexdigest()
    workflow.write(output / filename, {"payload": payload, "sha256": fingerprint})


def open_packet(path, stage):
    raw = workflow.read(path)
    if not isinstance(raw, dict) or not isinstance(raw.get("payload"), dict):
        raise ValueError("请选择生成器输出的确认文件")
    data = raw.get("payload", {})
    if data.get("stage") != stage or sha256(workflow.dump(data).encode()).hexdigest() != raw.get("sha256"):
        raise ValueError("确认文件的阶段或内容校验失败，请使用原始生成文件")
    if data["standard"] != factory_standard()[0]:
        raise ValueError("脚本规范已变更，请重新生成选题")
    knowledge, digest = customer_knowledge.read_knowledge(path.parent / KNOWLEDGE)
    if digest != data["knowledge_sha256"]:
        raise ValueError("客户知识已变更，请重新生成选题")
    if data["library"] and bp.digest(data["library"]) != data["library_sha256"]:
        raise ValueError("镜头库已变更，请重新生成选题")
    return data, knowledge


def save_topics(output, knowledge, standard, brief, library, shots, prior, styles, result):
    workflow.write(output / KNOWLEDGE, knowledge)
    recognition.save(output, recognition.build(knowledge))
    packet = dict(stage="topics", standard=standard, knowledge_sha256=bp.digest(output / KNOWLEDGE),
                  brief=brief, library=str(library) if library else "", shots=shots,
                  library_sha256=bp.digest(library) if library else "", history=prior, styles=styles, **result)
    seal(output, TOPICS, packet)
    headers = ["编号", "建议", "采购角色", "采购阶段", "采购问题", "产品", "选题", "方向", "结构", "行动引导",
               "事实", "候选镜头", "需求25%", "事实20%", "画面20%", "询盘15%", "差异10%", "开头10%",
               "调整前", "总分", "档位", "评分依据", "限制或驳回原因"]
    rows = []
    for t in result["topics"]:
        rows.append([t["id"], "推荐" if t["id"] in result["recommended"] else "", t["audience"],
                     t["purchase_stage"], t["buyer_question"], t["product"], t["title"], t["category"],
                     t["template"], t["cta_action"], ", ".join(t["fact_ids"]), ", ".join(t["shot_ids"]),
                     *(t["scores"][k] for k in bp.WEIGHTS), t.get("original_score"), t["score"],
                     t["tier"], t["rationale"], t["reason"]])
    book(output / "候选选题及评分.xlsx", headers, rows)
    lines = ["# 采购人群分析", "", "以下采购关注点为策划假设，须结合销售反馈核对。", "",
             f"目标市场　{brief['market']}　｜　模式　{brief['mode']}", "",
             f"推荐 {len(result['recommended'])} / {brief['count']} 条。拆解报告 {len(styles)} 份。"]
    if not result["ready"]:
        lines += ["", "有效选题不足，请补充证据或调整受众、数量后重新策划。缺少受众　" + "、".join(result["missing"])]
    for role in dict.fromkeys(t["audience"] for t in result["topics"]):
        lines += ["", f"## {role}", ""]
        lines += [f"- {t['id']} · {t['purchase_stage']} · {t['buyer_question']} → {t['cta_action']} "
                  f"（{', '.join(t['fact_ids'])}）" for t in result["topics"]
                  if t["audience"] == role and not t["reason"]]
    (output / "采购人群分析.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    return {"output": str(output), "stage": "awaiting_topics" if result["ready"] else "insufficient_topics",
            "candidates": len(rows), "recommended": result["recommended"], "missing": result["missing"],
            "topics": str(output / TOPICS)}


def handoff(bundle, library):
    approved = workflow.approved_shots(Path(library)) if library else {}
    plans, gaps, filming = [], [], defaultdict(list)
    for video in bundle["scripts"]:
        vid = video["id"]
        segments = []
        for part in video["segments"]:
            ref = f"{vid}/{part['id']}"
            usable, notes, capacity = [], [], {}
            duration = part["end"] - part["start"]
            for sid in part["shot_ids"]:
                path, window = approved[sid]
                try:
                    if not path or not Path(path).is_file():
                        raise ValueError("原片不可用")
                    length = min(MAX_SHOT_SECONDS, float(window["out"]) - float(window["in"]))
                    if length < min(MIN_SHOT_SECONDS, duration):
                        raise ValueError("候选窗口过短")
                    shot_rules.score_candidate(part, {}, window, True)
                except ValueError as error:
                    notes.append(f"{sid} {error}")
                else:
                    usable.append(sid)
                    source = Path(path).resolve()
                    capacity[source] = max(length, capacity.get(source, 0))
            status = part["visual_status"]
            if status == "需补拍":
                usable = []
            slots = ceil(duration / MAX_SHOT_SECONDS)
            possible = sorted(capacity.values(), reverse=True)
            if slots == 1 and duration >= 2 * MIN_SHOT_SECONDS and sum(possible[:1]) < duration:
                slots = 2
            if usable and sum(possible[:slots]) < duration:
                notes.append("按脚本估时，独立原片数量或窗口长度可能不足，须按实际配音复核")
            if not usable or sum(possible[:slots]) < duration:
                gaps.append({"segment": ref, "status": status, "visual": part["visual"],
                             "notes": notes or ["没有可直接交接的候选，请核对或补拍"]})
            filming[(status, part["visual"], tuple(sorted(part["fact_ids"])))].append(
                (ref, part["shot_ids"], notes, usable))
            segments.append({"id": part["id"], "shots": usable,
                             "requires_evidence": part["requires_evidence"]})
        plans.append({"audience": "B", "topic": video["title"], "number": vid,
                      "script": {"file": "视频脚本.json", "video_id": vid}, "segments": segments})
    return plans, gaps, filming


def save_delivery(output, packet, knowledge, bundle, render, final):
    workflow.write(output / KNOWLEDGE, knowledge)
    bundle["knowledge"] = {"path": KNOWLEDGE, "sha256": bp.digest(output / KNOWLEDGE)}
    plans, gaps, filming = handoff(bundle, packet["library"])
    if final:
        workflow.write(output / "视频脚本.json", bundle)
        history = packet["history"] + [bp.summary(s) for s in bundle["scripts"]]
        workflow.write(output / "历史文案记录.json", {"schema": "auto-cut.script-history/v1", "scripts": history})
        workflow.write(output / "素材匹配计划.json", plans)
        name = "视频脚本.md"
    else:
        seal(output, PENDING, {"stage": "scripts", "bundle": bundle, "history": packet["history"],
             **{k: packet[k] for k in ("standard", "library", "library_sha256", "knowledge_sha256")}})
        name = "待审脚本.md"
    text = render(knowledge, bundle)
    if not final:
        text = text.replace("# 视频剪辑脚本", "# 待审脚本").replace("[视频脚本.json](视频脚本.json)",
                                                         "[待审脚本.json](待审脚本.json)")
    (output / name).write_text(text, encoding="utf8")
    rows = []
    for (status, visual, facts), items in filming.items():
        shots = sorted({s for _, ids, _, _ in items for s in ids})
        rows.append([status, visual, "、".join(facts), "、".join(v[0] for v in items), "、".join(shots),
                     "核对画面与实际配音长度" if all(v[3] for v in items) else "核对素材、补分或补拍"])
    book(output / "集中拍摄清单.xlsx", ["状态", "画面要求", "事实编号", "对应段落", "候选镜头", "执行说明"], rows)
    workflow.write(output / "素材缺口.json", gaps)
    lines = ["# 文案审核报告", "", "文案已通过结构检查与模型复核。尚未核验原片内容、实测配音时长或发布授权。",
             "", f"共 {len(gaps)} 段需核对素材、补分或补拍。", "",
             "|视频|选题|结构|事实|营销|B 端|语言|查重|可剪辑性|参考结构编号|", "|---|---|---|---|---|---|---|---|---|---|"]
    for s in bundle["scripts"]:
        count = sum(g["segment"].startswith(s["id"] + "/") for g in gaps)
        lines.append(f"|{s['id']}|{s['topic_id']}|{s['template']}|通过|通过|通过|通过|通过|"
                     f"{count} 段待处理，待实测|{s.get('pattern_id') or '无'}|")
    for g in gaps:
        lines.append(f"\n- {g['segment']}　{g['visual']}　{'、'.join(g['notes'])}")
    (output / "文案审核报告.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    return {"output": str(output), "stage": "approved" if final else "awaiting_scripts",
            "scripts": len(bundle["scripts"]), "visual_gaps": len(gaps),
            "file": str(output / ("视频脚本.json" if final else PENDING))}
