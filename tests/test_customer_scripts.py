from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from auto_cut import customer_knowledge, customer_scripts, workflow
from auto_cut.cli import parser
from auto_cut.customer_knowledge import validate_knowledge
from auto_cut.customer_model import FACTORY_PROFILE, factory_standard, with_standard
from auto_cut.customer_scripts import FACTORY_SHORT_STOPS, read_reference, validate_scripts


class CustomerScriptEvidenceTests(unittest.TestCase):
    def test_conflicting_lead_times_keep_both_quotes(self):
        sources = [
            {"id": "D01", "content": "# Order information\nLead time: 21 days."},
            {"id": "D02", "content": "Lead time: 28 days.\nCompany: Example Retail."},
        ]
        lead_time = {"category": "交付", "subject": "Sample", "field": "Lead time", "status": "已证实"}
        response = {"facts": [
            {**lead_time, "value": f"{days} days", "evidence": [{"source_id": source, "quote": f"Lead time: {days} days."}]}
            for source, days in [("D01", 21), ("D02", 28)]
        ] + [{"category": "公司", "subject": "Example Retail", "field": "Company", "value": "Example Retail",
              "status": "已证实", "evidence": [{"source_id": "D02", "quote": "Company: Example Retail."}]}], "gaps": []}
        knowledge = validate_knowledge(response, sources)
        fact = knowledge["facts"][0]
        self.assertEqual(fact["status"], "冲突")
        self.assertEqual(fact["values"], ["21 days", "28 days"])
        self.assertEqual(fact["evidence"][0]["lines"], [2, 2])
        self.assertEqual(fact["evidence"][0]["heading"], "Order information")
        self.assertNotIn("content", knowledge["sources"][0])
        response["facts"][0]["evidence"][0]["quote"] = "Lead time: 14 days."
        with self.assertRaisesRegex(ValueError, "引文无法"):
            validate_knowledge(response, sources)

    def test_old_audiences_and_timed_rows(self):
        with TemporaryDirectory() as folder:
            reference = Path(folder) / "old.md"
            reference.write_text("|**V01**|进口商|旧主题|\n|**V02**|分销/批发|另一个旧主题|", encoding="utf-8")
            rows = read_reference(reference, [])
        self.assertEqual([row["audience"] for row in rows], ["进口商", "分销/批发"])
        brief = {"count": 1, "audiences": ["进口商"], "stops": [0, 3, 7, 11, 15, 18, 21],
                 "language": "en", "reference": rows}
        question = {"visual": "待拍包装", "spoken": "What will you check?", "translation": "你会核对什么？",
                    "fact_ids": [], "kind": "question"}
        facts = [{"id": "F001"}]
        response = {"scripts": [{"audience": "进口商", "title": "采购检查", "focus": "采购核对", "hook": "Ready to order?",
                                 "reference_ids": ["V01"], "segments": [
            question.copy(), {**question, "kind": "fact", "fact_ids": ["F001"],
                              "spoken": "The package carries a label.", "translation": "包装带有标签。"},
            *(question.copy() for _ in range(3)),
            {**question, "kind": "cta", "spoken": "Send your order details.", "translation": "发来订单详情。"},
        ]}]}
        scripts = validate_scripts(deepcopy(response), brief, facts)
        self.assertEqual([(row["start"], row["end"]) for row in scripts[0]["segments"]],
                         list(zip(brief["stops"], brief["stops"][1:])))
        with self.assertRaisesRegex(ValueError, "事实编号"):
            validate_scripts(deepcopy(response), brief, [])
        with self.assertRaisesRegex(ValueError, "缺少受众"):
            validate_scripts(deepcopy(response), {**brief, "audiences": ["进口商", "分销/批发"]}, facts)

        standard, instructions = factory_standard()
        self.assertEqual(len(standard["sha256"]), 64)
        self.assertIn("待核验素材", with_standard("写稿", instructions))
        self.assertNotIn("## 跨行业示例", instructions)
        factory_brief = {**brief, "profile": FACTORY_PROFILE, "stops": FACTORY_SHORT_STOPS}
        factory_response = deepcopy(response)
        entry = factory_response["scripts"][0]
        entry.update(purchase_stage="订单交付", buyer_question="收货需核对什么？", cta_action="发订单详情")
        entry["segments"][1]["spoken"] = "Packages carry labels."
        for segment in entry["segments"]:
            segment["visual_status"] = "需补拍"
        draft, = validate_scripts(deepcopy(factory_response), factory_brief, facts)
        self.assertEqual(draft["segments"][-1]["start"], 12)
        entry["segments"][0]["visual_status"] = "已核实"
        with self.assertRaisesRegex(ValueError, "镜头状态"):
            validate_scripts(deepcopy(factory_response), factory_brief, facts)

    def test_distill_and_script_are_separate_commands(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "missing-original.csv"
            evidence = {"id": "D01", "path": str(source), "filename": source.name,
                        "content": "Product,The package carries a label.", "warnings": []}
            facts = {"facts": [{"category": "产品", "subject": "Package", "field": "Label", "value": "Labelled",
                                "status": "已证实", "evidence": [{"source_id": "D01", "quote": evidence["content"]}]}],
                     "gaps": ["批量交付天数"]}
            cli = parser()
            knowledge_dir = root / "knowledge #1"
            distill = cli.parse_args(["distill", str(source), "--output", str(knowledge_dir)])
            with patch.object(customer_knowledge, "my_wiki_project", return_value=root), \
                 patch.object(customer_knowledge, "capture", return_value=evidence), \
                 patch.object(customer_knowledge, "run_model", return_value=facts) as model:
                result = distill.action(distill)
                self.assertEqual(model.call_count, 1)
            saved = Path(result["knowledge"])
            self.assertEqual({p.name for p in knowledge_dir.iterdir()},
                             {saved.name, "素材识别库.json", "素材识别指南.md"})
            content = saved.read_bytes()

            script_dir = root / "scripts"
            generate = cli.parse_args(["script", "--profile", "general", "--knowledge", str(saved),
                                       "--output", str(script_dir), "--count", "1"])
            draft = {"id": "V01", "audience": "进口商", "title": "标签", "focus": "外箱核对", "hook": "Check the label",
                     "segments": [{"id": "S1", "start": 0, "end": 3, "visual": "补拍外箱标签", "spoken": "Check the label.",
                                   "translation": "核对标签。", "fact_ids": ["F001"]}]}
            with patch.object(customer_knowledge, "my_wiki_project", side_effect=AssertionError("raw extraction")), \
                 patch.object(customer_scripts, "write_scripts", return_value=[draft]) as writer:
                generate.action(generate)
                self.assertEqual(writer.call_args.args[1][0]["id"], "F001")
            self.assertEqual({file.name for file in script_dir.iterdir()}, {"视频脚本.json", "视频脚本.md"})
            self.assertEqual(saved.read_bytes(), content)
            link = workflow.read(script_dir / "视频脚本.json")["knowledge"]
            self.assertEqual((script_dir / link["path"]).resolve(), saved)
            self.assertEqual(link["sha256"], sha256(content).hexdigest())
            self.assertIn("knowledge%20%231", (script_dir / "视频脚本.md").read_text(encoding="utf-8"))

            legacy = cli.parse_args(["script", "--profile", "general", str(source),
                                     "--output", str(root / "legacy"), "--count", "1"])
            with patch.object(customer_knowledge, "distill_documents", return_value=workflow.read(saved)) as extract, \
                 patch.object(customer_scripts, "write_scripts", return_value=[draft]):
                legacy.action(legacy)
                extract.assert_called_once()
            self.assertEqual(workflow.read(legacy.output / "视频脚本.json")["knowledge"]["path"], saved.name)

    def test_saved_knowledge_rejects_missing_provenance(self):
        with TemporaryDirectory() as folder:
            source = {"id": "D01", "filename": "sample.csv"}
            fact = {"id": "F001", "category": "产品", "subject": "Sample", "field": "Size", "values": ["20 mm"],
                    "status": "已证实", "evidence": [{"source_id": "D02", "quote": "Size: 20 mm"}]}
            file = Path(folder) / "客户知识.json"
            workflow.write(file, {"schema": customer_knowledge.SCHEMA, "sources": [source], "facts": [fact], "gaps": []})
            with self.assertRaisesRegex(ValueError, "未知资料"):
                customer_knowledge.read_knowledge(file)


if __name__ == "__main__":
    unittest.main()
