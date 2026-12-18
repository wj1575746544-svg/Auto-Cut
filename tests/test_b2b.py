"""Synthetic runs with deterministic substitutes for the structured writing model."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from auto_cut import b2b_delivery as delivery, b2b_planning as bp, customer_knowledge, workflow
from auto_cut.cli import parser
from auto_cut.customer_scripts import CHECKS

STYLE = dict(opening="采购提问", proof="记录追溯", pace="逐步展开", cta="提交需求")


def topic(title="查批次", score=90, **values):
    item = dict(title=title, product="色卡", audience="进口商", purchase_stage="风险控制",
                buyer_question=title + "怎么做？", category="采购痛点解决", template="采购问答型",
                fact_ids=["F001"], shot_ids=[], cta_action="发验收要求", angle="直接提问",
                visual="标签特写", rationale="可核对标签", scores=dict.fromkeys(bp.WEIGHTS, score))
    return {**item, **values}


class ProcurementTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.knowledge = self.root / "knowledge.json"
        self.source = dict(schema=customer_knowledge.SCHEMA, gaps=[],
                           sources=[{"id": "D01", "filename": "sample.txt"}], facts=[
                               dict(id="F001", subject="色卡", category="产品", field="标签", status="已证实",
                                    values=["批次号"], evidence=[dict(source_id="D01", quote="色卡标有批次号")])])
        workflow.write(self.knowledge, self.source)
        self.calls = []

    def cli(self, name, *args):
        command = parser().parse_args(["script", "--output", str(self.root / name), *map(str, args)])
        with patch("auto_cut.b2b_planning.run_model", side_effect=self.model), \
             patch("auto_cut.customer_scripts.run_model", side_effect=self.model):
            return command.action(command)

    def model(self, prompt, data, schema, scratch, model, stage):
        self.calls.append((stage, deepcopy(data)))
        if stage == "采购选题生成":
            if data["待修改项"]:
                return dict(topics=[topic("核对订单", 75)])
            shots = ["A"] if data["shots"] else []
            return dict(topics=[topic(shot_ids=shots), topic("补货", 68), topic("验厂", 98)])
        if stage == "选题依据复核":
            return dict(rejected=[dict(id="T003", reason="缺少验厂依据")])
        if stage == "脚本证据复核":
            return {name: [] for name in CHECKS}
        self.assertEqual(stage, "脚本生成")
        script = {k: data["topic"][k] for k in ("title", "purchase_stage", "buyer_question", "audience", "cta_action")}
        script.update(focus="检查", hook="Batch check", reference_ids=[], segments=[])
        for i, text in enumerate(["How do you check a batch?", "Look at the label.",
                                  "Our cards carry a batch number.", "Compare it to your record.",
                                  "Flag any differences.", "Send us your checklist."]):
            shots = ["A"] if data["shots"] and i == 2 else []
            script["segments"].append(dict(spoken=text, translation="示例译文", visual="标签特写",
                 kind={0: "question", 2: "fact", 5: "cta"}.get(i, "guidance"), fact_ids=["F001"] if i == 2 else [],
                 shot_ids=shots, visual_status="待核验素材" if shots else "需补拍", requires_evidence=False))
        return dict(scripts=[script])

    def plan(self, *args):
        return self.cli("plan", "--knowledge", self.knowledge, "--count", 1, "--audience", "进口商", *args)

    def test_two_approvals_and_history(self):
        plan = self.plan()
        self.assertEqual(plan["recommended"], ["T001"])
        self.assertFalse((self.root / "plan/视频脚本.json").exists())
        self.assertEqual(self.calls[0][1]["count"], 3)
        self.assertEqual(self.calls[0][1]["patterns"], [])
        topics = workflow.read(Path(plan["topics"]))["payload"]["topics"]
        self.assertEqual(topics[1]["original_score"], 68)
        self.assertEqual(topics[1]["score"], 75)
        self.assertTrue(topics[2]["reason"])
        with self.assertRaisesRegex(ValueError, "足量"):
            self.cli("reject", "--approve-topics", plan["topics"], "--select", "T003")
        draft = self.cli("review", "--approve-topics", plan["topics"])
        self.assertFalse((self.root / "review/视频脚本.json").exists())
        self.assertEqual(draft["visual_gaps"], 6)
        before = len(self.calls)
        final = self.cli("final", "--approve-scripts", draft["file"])
        self.assertEqual(len(self.calls), before)
        self.assertEqual(workflow.read(Path(final["file"]))["scripts"][0]["id"], "V01")
        plan = workflow.read(self.root / "final/素材匹配计划.json")[0]
        self.assertEqual(workflow.lock_script(plan["script"], self.root / "final")["segments"][2]["fact_ids"], ["F001"])
        history = self.root / "final/历史文案记录.json"
        new = self.cli("again", "--knowledge", self.knowledge, "--history", history, "--count", 1)
        self.assertEqual(new["recommended"], ["T002"])
        self.assertEqual(workflow.read(Path(new["topics"]))["payload"]["brief"]["mode"], "ongoing")
        for sub, name, count in [("plan", "候选选题及评分", 4), ("final", "集中拍摄清单", 3)]:
            wb = load_workbook(self.root / sub / (name + ".xlsx"), read_only=True)
            self.assertEqual(wb.active.max_row, count)
            wb.close()

    def test_footage_and_local_patterns(self):
        media = self.root / "unused.mp4"
        media.write_bytes(b"synthetic")
        window = {"in": 0, "out": 4, "shot_id": "A", "scores": dict(semantic=90, subject=90, action=90, quality=90)}
        group = dict(source_path=str(media), library="official", review_status="approved", grade="A",
                     windows=[window], description="标签")
        library = self.root / "library.json"
        workflow.write(library, [group, {**group, "excluded": True, "windows": [{**window, "shot_id": "B"}]}])
        folder = self.root / "styles"
        folder.mkdir()
        self.assertEqual(bp.reports(folder), [])
        workflow.write(folder / "patterns.json", {"schema": "auto-cut.viral-breakdowns/v1",
                      "reports": [dict(id="R1", stage="风险控制", **STYLE, transcript="UNSAFE_COPY", facts=["F999"])]})
        first = self.plan("--library", library, "--viral-reports", folder)
        self.assertEqual(list(self.calls[0][1]["shots"]), ["A"])
        self.assertEqual(self.calls[0][1]["mode"], "footage")
        draft = self.cli("review", "--approve-topics", first["topics"])
        self.assertEqual(self.calls[-2][1]["pattern"], STYLE)
        self.assertNotIn("UNSAFE_COPY", str(self.calls))
        self.assertNotIn("F999", str(self.calls))
        self.assertNotIn(str(media), str(self.calls))
        final = self.cli("final", "--approve-scripts", draft["file"])
        self.assertEqual(final["visual_gaps"], 5)
        self.assertEqual(workflow.read(Path(final["file"]))["scripts"][0]["pattern_id"], "R1")
        self.assertEqual(workflow.read(self.root / "final/素材匹配计划.json")[0]["segments"][2]["shots"], ["A"])

    def test_malformed_patterns_and_changed_packet(self):
        bad = self.root / "bad.json"
        workflow.write(bad, {"schema": "auto-cut.viral-breakdowns/v1",
                             "reports": [dict(STYLE, id="R1", opening="copy me")]})
        with self.assertRaisesRegex(ValueError, "opening"):
            self.plan("--viral-reports", bad)
        self.assertFalse(self.calls)
        result = self.plan()
        data = workflow.read(Path(result["topics"]))
        data["payload"]["topics"][0]["title"] = "改动"
        changed = self.root / "changed.json"
        workflow.write(changed, data)
        with self.assertRaisesRegex(ValueError, "校验失败"):
            self.cli("changed", "--approve-topics", changed)

    def test_thresholds_and_nonexistent_evidence(self):
        self.assertEqual(bp.targets(25), bp.MIX)
        for score, tier in [(85, "优先"), (75, "正常"), (65, "需调整"), (64, "淘汰")]:
            item = topic(score=score)
            bp.assess(item, {"F001"}, {}, {"audiences": []})
            self.assertEqual(item["tier"], tier)
        item = topic(score=100, fact_ids=["F999"])
        bp.assess(item, {"F001"}, {}, {"audiences": []})
        self.assertIn("事实", item["reason"])
        item = topic(score=100, shot_ids=["Z"])
        bp.assess(item, {"F001"}, {}, {"audiences": []})
        self.assertIn("镜头", item["reason"])
        with self.assertRaisesRegex(ValueError, "history"):
            self.plan("--mode", "ongoing")

    def test_25_topics_from_75_and_required_audience(self):
        categories = [k for k, n in bp.MIX.items() for _ in range(n)]
        def many(prompt, data, schema, scratch, model, stage):
            if stage == "选题依据复核":
                return {"rejected": []}
            start = len(data["已提方向"])
            return {"topics": [topic(f"方向{i}", audience="工程师" if i == 74 else "进口商",
                                     category=categories[i % len(categories)])
                               for i in range(start, start + data["count"])]}
        with patch.object(self, "model", side_effect=many):
            result = self.cli("many", "--knowledge", self.knowledge, "--count", 25,
                              "--audience", "工程师", "--audience", "进口商")
        self.assertEqual((result["candidates"], len(result["recommended"])), (75, 25))
        self.assertIn("T075", result["recommended"])
        pool = workflow.read(Path(result["topics"]))["payload"]["topics"]
        self.assertEqual({k: sum(t["category"] == k and t["id"] in result["recommended"]
                                 for t in pool) for k in bp.MIX}, bp.MIX)

    def test_localized_rewrite(self):
        result = self.plan()
        model = self.model
        def change(prompt, data, schema, scratch, name, stage):
            response = model(prompt, data, schema, scratch, name, stage)
            if stage == "脚本证据复核" and sum(s == stage for s, _ in self.calls) == 1:
                response["双语表达"] = ["S4 核对术语"]
            if stage == "脚本生成" and "上一版" in data:
                parts = response["scripts"][0]["segments"]
                parts[1]["spoken"] = "Do not keep this."
                parts[3]["translation"] = "请对照记录。"
            return response
        with patch.object(self, "model", side_effect=change):
            review = self.cli("review", "--approve-topics", result["topics"])
        script = workflow.read(Path(review["file"]))["payload"]["bundle"]["scripts"][0]
        self.assertEqual(script["segments"][1]["spoken"], "Look at the label.")
        self.assertEqual(script["segments"][3]["translation"], "请对照记录。")
        self.assertEqual(script["review"]["rounds"], 2)
