"""chart_bg.select の CHART_BG_BACKEND 切替のテスト（ネットワーク不要）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doci import chart_bg, config


class SelectBackendTest(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_backend = config.CHART_BG_BACKEND

    def tearDown(self) -> None:
        config.CHART_BG_BACKEND = self._orig_backend

    def test_dsh_uses_text_fallback_with_min_web_fetches_zero(self) -> None:
        raw = json.dumps(
            {
                "backgrounds": [
                    {"query": "old library shelves", "media": "image"},
                    {"query": "city traffic at night", "media": "video"},
                ]
            }
        )
        config.CHART_BG_BACKEND = "dsh"
        spec = {"type": "stat", "value": "42", "caption": "テスト値"}
        with mock.patch.object(
            chart_bg.llm, "run_text_with_fallback", return_value=raw
        ) as run_mock:
            result = chart_bg.select(spec, "テストテーマ")

        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args.kwargs["min_web_fetches"], 0)
        self.assertEqual(run_mock.call_args.kwargs["timeout"], 180)
        self.assertEqual(
            result, [{"query": "old library shelves", "media": "image"}]
        )

    def test_pads_with_theme_when_fewer_than_n(self) -> None:
        config.CHART_BG_BACKEND = "dsh"
        raw = json.dumps(
            {"backgrounds": [{"query": "old clock tower", "media": "image"}]}
        )
        spec = {
            "type": "timeline",
            "events": [
                {"year": "1990", "label": "出来事A"},
                {"year": "2000", "label": "出来事B"},
                {"year": "2010", "label": "出来事C"},
            ],
        }
        with mock.patch.object(
            chart_bg.llm, "run_text_with_fallback", return_value=raw
        ):
            result = chart_bg.select(spec, "テストテーマ")

        self.assertEqual(len(result), 3)
        self.assertEqual(result[0], {"query": "old clock tower", "media": "image"})
        self.assertEqual(result[1], {"query": "テストテーマ", "media": "image"})
        self.assertEqual(result[2], {"query": "テストテーマ", "media": "image"})

    def test_claude_uses_fallback_claude_model(self) -> None:
        config.CHART_BG_BACKEND = "claude"
        raw = json.dumps(
            {"backgrounds": [{"query": "shelves", "media": "image"}]}
        )
        with (
            mock.patch.object(
                config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"
            ),
            mock.patch.object(chart_bg.llm, "run_claude", return_value=raw) as run_mock,
        ):
            chart_bg.select(
                {"type": "stat", "value": "42", "caption": "値"}, "テーマ"
            )

        self.assertEqual(run_mock.call_args.args[1], "haiku")

    def test_unknown_backend_fails_closed_without_calling_llm(self) -> None:
        config.CHART_BG_BACKEND = "bogus"
        with (
            mock.patch.object(chart_bg.llm, "run_claude") as claude_mock,
            mock.patch.object(
                chart_bg.llm, "run_text_with_fallback"
            ) as dsh_mock,
        ):
            with self.assertRaisesRegex(ValueError, "未対応のCHART_BG_BACKEND"):
                chart_bg.select(
                    {"type": "stat", "value": "42", "caption": "テスト値"},
                    "テーマ",
                )
        claude_mock.assert_not_called()
        dsh_mock.assert_not_called()

    def test_ensure_rejects_unknown_backend_before_fetch(self) -> None:
        config.CHART_BG_BACKEND = "bogus"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            chart_bg,
            "_fetch_one",
            return_value={"query": "テーマ", "media": "image", "path": None},
        ) as fetch_mock:
            with self.assertRaisesRegex(ValueError, "未対応のCHART_BG_BACKEND"):
                chart_bg.ensure(
                    {"type": "stat", "value": "42", "caption": "値"},
                    "テーマ",
                    Path(tmp),
                    0,
                )

        fetch_mock.assert_not_called()


class AuxiliaryBackendConfigTest(unittest.TestCase):
    def test_unspecified_research_total_keeps_per_attempt_timeout(self) -> None:
        with (
            mock.patch.object(config, "SCRIPT_RESEARCH_TOTAL_TIMEOUT", 0),
            mock.patch.object(config, "SCRIPT_LLM_TIMEOUT", 600),
            mock.patch.object(config, "SCRIPT_RESEARCH_RETRIES", 2),
        ):
            self.assertEqual(config.script_research_timeout(), 1200)

    def test_pipeline_backend_retired_value_fails_fast(self) -> None:
        with mock.patch.object(config, "CHART_BG_BACKEND", "opencode-go"):
            with self.assertRaisesRegex(
                ValueError, "CHART_BG_BACKEND=opencode-go は廃止された値です"
            ):
                config.validate_pipeline_backends()

    def test_text_backend_retired_value_fails_fast(self) -> None:
        with mock.patch.object(config, "TEXT_BACKEND", "codex"):
            with self.assertRaisesRegex(
                ValueError, "TEXT_BACKEND=codex は廃止された値です"
            ):
                config.validate_pipeline_backends()

    def test_text_backend_accepts_dsh_and_claude(self) -> None:
        with mock.patch.object(config, "TEXT_BACKEND", "dsh"):
            config.validate_pipeline_backends()
        with mock.patch.object(config, "TEXT_BACKEND", "claude"):
            config.validate_pipeline_backends()


if __name__ == "__main__":
    unittest.main()
