"""Ground tagging hints in cited text and keep frame observations separate from claims."""
from collections import defaultdict
import hashlib
import json
import math
import re
import unicodedata

INDEX = "素材识别库.json"
GUIDE = "素材识别指南.md"
KINDS = {
    "品名别称": "核对产品全貌、目录品名和标签，别称只用于检索",
    "品牌标志": "读出可见标志，区分设备品牌、产品品牌与代工标识",
    "系列型号": "拍清铭牌或包装型号，逐字符核对前后缀",
    "外观结构": "观察轮廓、颜色、截面、开合方式、部件及相对位置",
    "区分特征": "对照相近款的差异部位，缺关键视角时保留多个候选",
    "规格标记": "看清对象、规格、量具读数和单位，不能目测推断尺寸或材质",
    "设备工序": "核对设备、工件、工具、动作及先后关系",
    "检测动作": "核对试样、装置、操作、仪表与读数，动作不证明结果",
    "包装追溯": "核对包装、防护、标签字段和批次关系，遮挡真实订单与个人信息",
}
# Older knowledge files carry no visual metadata. Only allow narrowly named fields.
LEGACY = {
    "品名别称": ("品名", "产品名称", "产品别称", "product name"),
    "品牌标志": ("品牌", "商标", "brand", "logo"),
    "系列型号": ("产品型号", "型号", "系列", "model", "model number"),
    "外观结构": ("外形", "颜色", "结构", "外观", "部件", "开合方式", "color"),
    "区分特征": ("区分特征", "外观差异"),
    "规格标记": ("规格标记", "铭牌文字"),
    "设备工序": ("设备名称", "工序名称", "加工动作"),
    "检测动作": ("检测动作", "测试设备"),
    "包装追溯": ("包装方式", "包装标识", "标签字段"),
}
BLOCKED = re.compile(r"产能|交期|承诺|认证|性能等级|报价|价格|电话|地址|邮箱|联系人|"
                     r"capacity|delivery time|certificat|phone|e-?mail|address|price", re.I)


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def contains(text, literal):
    term = normalized(literal)
    if not term:
        return False
    left = r"(?<![a-z0-9_.+-])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![a-z0-9_+-]|\.[a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
    return bool(re.search(left + re.escape(term) + right, normalized(text)))


def clues(fact):
    """Return only terms present in a citation to this exact confirmed fact."""
    if (fact["status"] != "已证实" or fact["category"] == "对外联系方式"
            or BLOCKED.search(fact["field"])):
        return []
    entries = fact.get("visual_cues")
    if entries is None:
        entries = [{"kind": kind, "term": fact["values"][0]} for kind, fields in LEGACY.items()
                   if normalized(fact["field"]) in fields]
    if not isinstance(entries, list):
        raise ValueError("visual_cues 须为数组")
    result = []
    for item in entries:
        if not isinstance(item, dict) or item.get("kind") not in KINDS or not isinstance(item.get("term"), str):
            raise ValueError("识别线索类别或原文短语无效")
        term = item["term"].strip()
        if (not term or len(term) > 80 or "\n" in term or "\r" in term or "@" in term
                or re.search(r"\d{11,}", term) or BLOCKED.search(term)):
            continue
        refs = [dict(source_id=e["source_id"], lines=e.get("lines", []))
                for e in fact["evidence"] if contains(e["quote"], term)]
        if not refs:
            continue
        clue = {"kind": item["kind"], "term": term, "sources": refs}
        if clue not in result:
            result.append(clue)
    return result


def build(knowledge):
    entries, subjects, conflicts = [], defaultdict(set), []
    for fact in knowledge["facts"]:
        if fact["status"] == "冲突" and fact["category"] != "对外联系方式":
            conflicts.append(fact["id"])
        for clue in clues(fact):
            subjects[normalized(clue["term"])].add(fact["subject"])
            entries.append({**clue, "subject": fact["subject"], "field": fact["field"], "fact_id": fact["id"]})
    for row in entries:
        row["shared"] = len(subjects[normalized(row["term"])]) > 1
    # Stable across copies with different JSON whitespace or key order.
    raw = json.dumps(knowledge, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return {"schema": "auto-cut.recognition/v1", "knowledge_sha256": hashlib.sha256(raw).hexdigest(),
            "entries": entries, "conflict_ids": conflicts}


def render(index):
    lines = ["# 素材识别指南", "", "先记录真实可见的文字、动作和时间点，再对照下表。"
             "共用特征、模糊标签和单个相似部件只能提示候选，无法确认时保留待核。"
             "不能从画面直接推断材质、性能等级、认证、产能或交期。", ""]
    groups = defaultdict(list)
    for row in index["entries"]:
        groups[row["subject"]].append(row)
    if not groups:
        lines.append("资料没有可追溯的可见线索。优先补齐产品目录、铭牌对照、相近款差异和工序说明。")
    for subject, items in groups.items():
        lines.extend([f"## {escape(subject)}", "", "|类别|原文线索|画面核对要点|事实及来源|",
                      "|---|---|---|---|"])
        for row in items:
            source = "、".join(e["source_id"] + (" 行" + "–".join(map(str, e["lines"])) if e["lines"] else "")
                                for e in row["sources"])
            shared = "（多对象共用）" if row["shared"] else ""
            lines.append(f"|{row['kind']}|{escape(row['term'])}{shared}|{KINDS[row['kind']]}|"
                         f"{row['fact_id']} · {escape(source)}|")
        lines.append("")
    if index["conflict_ids"]:
        lines.append("资料冲突，未用于识别　" + "、".join(index["conflict_ids"]))
    return "\n".join(lines) + "\n"


def escape(value):
    return re.sub(r"([\\|*_<>~\[\]\x60])", r"\\\1", " ".join(value.split()))


def save(folder, index):
    (folder / INDEX).write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (folder / GUIDE).write_text(render(index), encoding="utf8")


def observations(row, index, *, samples=None, window=None):
    """Reviewers explicitly bind facts. Text matches alone stay suggestions."""
    records = row.get("recognition", [])
    if not isinstance(records, list):
        raise ValueError("recognition 须为数组")
    if not records:
        return []
    if not index:
        raise ValueError("记录识别线索需在 scan 时指定 --knowledge")
    entries = index["entries"]
    known = {item["fact_id"] for item in entries}
    result = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("识别记录须包含 time、observed 和 fact_ids")
        t = record.get("time")
        if (type(t) not in (float, int) or not math.isfinite(t)
                or (samples is not None and t not in samples)
                or (window is not None and not window[0] <= t < window[1])):
            raise ValueError("识别时间须对应已观察的采样点或位于当前镜头区间")
        seen = record.get("observed")
        if not isinstance(seen, str) or not seen.strip():
            raise ValueError("请填写实际可见的 observed 内容")
        ids = record.get("fact_ids", [])
        if (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)
                or len(ids) != len(set(ids)) or not set(ids) <= known):
            raise ValueError("识别记录包含重复、未知或不可用于打标的事实编号")
        suggested = sorted({e["fact_id"] for e in entries if contains(seen, e["term"])} - set(ids))
        result.append({"time": t, "observed": seen.strip(), "fact_ids": ids, "suggested_fact_ids": suggested})
    return result
