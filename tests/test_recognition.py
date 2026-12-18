"""Synthetic product references for review-time identification."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from auto_cut import b2b_planning, customer_knowledge, recognition, workflow


def example():
    facts = []
    for subject, field, value, kind in [
        ("样品甲", "型号", "PX-10", "系列型号"),
        ("样品甲", "面板", "蓝色圆环", "外观结构"),
        ("样品乙", "型号", "PX-100", "系列型号"),
        ("样品乙", "面板", "蓝色圆环", "外观结构"),
        ("样品乙", "识别点", "双卡扣", "区分特征"),
        ("样品乙", "生产动作", "压合", "设备工序"),
        ("样品乙", "产能", "每天一万件", "规格标记"),
        ("样品乙", "咨询电话", "000000", "包装追溯"),
        ("样品乙", "侧盖", "方形", "外观结构"),
        ("样品乙", "侧盖", "圆形", "外观结构"),
    ]:
        facts.append(dict(category="产品", subject=subject, field=field, value=value, status="已证实",
                          visual_cues=[{"term": value, "kind": kind}],
                          evidence=[dict(source_id="D01", quote=subject + field + value)]))
    facts[0]["visual_cues"].extend([dict(term="PX-1", kind="系列型号"), dict(term="双卡扣", kind="区分特征")])
    return customer_knowledge.validate_knowledge({"facts": facts, "gaps": []},
        [{"id": "D01", "filename": "sample.txt", "content": "\n".join(f["evidence"][0]["quote"] for f in facts)}])


class RecognitionTest(unittest.TestCase):
    def test_citations_conflicts_and_shared_features(self):
        knowledge = example()
        idx = recognition.build(knowledge)
        self.assertEqual(len(idx["entries"]), 6)
        self.assertEqual(idx["conflict_ids"], ["F009"])
        self.assertEqual(idx["entries"][0]["sources"], [{"source_id": "D01", "lines": [1, 1]}])
        self.assertEqual([e["subject"] for e in idx["entries"] if e["shared"]], ["样品甲", "样品乙"])
        text = recognition.render(idx)
        for forbidden in ("每天一万件", "000000", "方形", "圆形"):
            self.assertNotIn(forbidden, text)
        self.assertIn("多对象共用", text)
        self.assertIn("双卡扣", text)

    def test_legacy_knowledge_only_uses_exact_cited_fields(self):
        facts = example()
        for item in facts["facts"]:
            item.pop("visual_cues")
        facts["facts"][2]["values"] = ["OTHER"]
        idx = recognition.build(facts)
        self.assertEqual([e["term"] for e in idx["entries"]], ["PX-10"])

    def test_observation_boundaries_and_model_suffix(self):
        index = recognition.build(example())
        row = {"recognition": [{"observed": "标签 PX-100，蓝色圆环", "time": 1}]}
        observation, = recognition.observations(row, index, samples=[1])
        self.assertEqual(observation["suggested_fact_ids"], ["F002", "F003", "F004"])
        self.assertEqual(observation["fact_ids"], [])
        self.assertFalse(recognition.contains("PX-10-B", "PX-10"))
        with self.assertRaisesRegex(ValueError, "识别时间"):
            recognition.observations(row, index, samples=[0])
        with self.assertRaisesRegex(ValueError, "识别时间"):
            recognition.observations(row, index, window=(0, 1))
        with self.assertRaisesRegex(ValueError, "knowledge"):
            recognition.observations(row, None, samples=[1])
        row["recognition"][0]["fact_ids"] = ["F009"]
        with self.assertRaisesRegex(ValueError, "事实编号"):
            recognition.observations(row, index, window=(1, 2))

    def test_reuse_only_explicit_links_to_same_knowledge(self):
        index = recognition.build(example())
        with TemporaryDirectory() as root:
            path = Path(root) / "library.json"
            window = {"in": 1, "out": 3, "shot_id": "S1", "knowledge_sha256": index["knowledge_sha256"],
                      "recognition": [{"fact_ids": ["F003"], "suggested_fact_ids": ["F004"]}]}
            workflow.write(path, [dict(source_path="sample.mp4", library="official", grade="A",
                                       review_status="approved", windows=[window])])
            actual = b2b_planning.catalog(path, index)["S1"]
            self.assertEqual(actual["reviewed_visual_fact_ids"], ["F003"])
            self.assertFalse(actual["verified"])
            changed = deepcopy(index)
            changed["knowledge_sha256"] = "different"
            self.assertNotIn("reviewed_visual_fact_ids", b2b_planning.catalog(path, changed)["S1"])
