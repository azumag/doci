"""plan.make_plan のテスト（ネットワーク不要）。

dsh → claude フォールバックで min_web_fetches=0 / timeout=240 が渡されること、
beats の不足検証、charts の型フィルタ＋id採番が機能することを確認する。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from doci import plan
from doci.channel import CornerSpec


_CORNER = CornerSpec(
    key="communism",
    label="共産主義ネタ",
    persona_path=Path("persona_chinese.md"),
    corner_path=Path("corner_communism.md"),
    voice_key="chinese_ai",
)


class MakePlanBackendTest(unittest.TestCase):
    def test_uses_text_fallback_with_min_web_fetches_zero(self) -> None:
        raw = json.dumps(
            {
                "topic": "テスト題材",
                "beats": [
                    {"role": "起", "gist": "起の要点"},
                    {"role": "承", "gist": "承の要点"},
                    {"role": "転", "gist": "転の要点"},
                    {"role": "結", "gist": "結の要点"},
                ],
                "charts": [],
            }
        )
        with mock.patch.object(
            plan.llm, "run_text_with_fallback", return_value=raw
        ) as run_mock:
            result = plan.make_plan(_CORNER, None)

        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args.kwargs.get("min_web_fetches"), 0)
        self.assertEqual(run_mock.call_args.kwargs.get("timeout"), 240)
        self.assertEqual(result["topic"], "テスト題材")
        self.assertEqual(len(result["beats"]), 4)

    def test_charts_type_filter_and_id_numbering(self) -> None:
        raw = json.dumps(
            {
                "topic": "テスト題材",
                "beats": [
                    {"role": "起", "gist": "a"},
                    {"role": "承", "gist": "b"},
                    {"role": "転", "gist": "c"},
                    {"role": "結", "gist": "d"},
                ],
                "charts": [
                    {"place": "起", "type": "stat", "value": "1000時間", "caption": "..."},
                    {"place": "承", "type": "invalid_type", "title": "除外されるべき図表"},
                    {"place": "転", "type": "compare", "items": []},
                ],
            }
        )
        with mock.patch.object(plan.llm, "run_text_with_fallback", return_value=raw):
            result = plan.make_plan(_CORNER, None)

        charts = result["charts"]
        self.assertEqual(len(charts), 2)
        self.assertEqual(charts[0]["type"], "stat")
        self.assertEqual(charts[0]["id"], 0)
        self.assertEqual(charts[1]["type"], "compare")
        self.assertEqual(charts[1]["id"], 1)

    def test_retries_then_raises_when_beats_insufficient(self) -> None:
        bad_raw = json.dumps(
            {"topic": "テスト題材", "beats": [{"role": "起", "gist": "a"}], "charts": []}
        )
        with mock.patch.object(
            plan.llm,
            "run_text_with_fallback",
            side_effect=[bad_raw, bad_raw],
        ) as run_mock:
            with self.assertRaises(ValueError):
                plan.make_plan(_CORNER, None)

        self.assertEqual(run_mock.call_count, 2)

    def test_avoid_topics_are_included_in_prompt_when_given(self) -> None:
        raw = json.dumps(
            {
                "topic": "テスト題材",
                "beats": [
                    {"role": "起", "gist": "a"},
                    {"role": "承", "gist": "b"},
                    {"role": "転", "gist": "c"},
                    {"role": "結", "gist": "d"},
                ],
                "charts": [],
            }
        )
        with mock.patch.object(
            plan.llm, "run_text_with_fallback", return_value=raw
        ) as run_mock:
            plan.make_plan(
                _CORNER, None, avoid_topics=["見えざる手の寓話", "成長という名の神様"]
            )

        prompt = run_mock.call_args.args[0]
        self.assertIn("見えざる手の寓話", prompt)
        self.assertIn("成長という名の神様", prompt)
        self.assertIn("最近すでに扱った題材", prompt)

    def test_no_avoid_topics_leaves_prompt_unchanged(self) -> None:
        raw = json.dumps(
            {
                "topic": "テスト題材",
                "beats": [
                    {"role": "起", "gist": "a"},
                    {"role": "承", "gist": "b"},
                    {"role": "転", "gist": "c"},
                    {"role": "結", "gist": "d"},
                ],
                "charts": [],
            }
        )
        with mock.patch.object(
            plan.llm, "run_text_with_fallback", return_value=raw
        ) as run_mock:
            plan.make_plan(_CORNER, None)

        prompt = run_mock.call_args.args[0]
        self.assertNotIn("最近すでに扱った題材", prompt)


class AvoidBlockOrderingTest(unittest.TestCase):
    def test_keeps_first_twenty_not_last_twenty(self) -> None:
        topics = [f"topic_{i:02d}" for i in range(1, 26)]

        block = plan._avoid_block(topics)

        self.assertIn("topic_01", block)
        self.assertIn("topic_20", block)
        self.assertNotIn("topic_21", block)
        self.assertNotIn("topic_25", block)

    def test_no_topics_returns_empty_string(self) -> None:
        self.assertEqual(plan._avoid_block([]), "")
        self.assertEqual(plan._avoid_block(None), "")


if __name__ == "__main__":
    unittest.main()
