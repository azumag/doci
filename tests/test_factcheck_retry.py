"""factcheck.verify_and_correct のリトライとバックエンド切替のテスト（ネットワーク不要）。

長い日本語JSONのエスケープが崩れる事象を再現し、SCRIPT_FACTCHECK_RETRIES 回まで
再試行することを確認する。dsh は run_text_with_fallback、claude は run_claude を
通ることも確認する。
"""
from __future__ import annotations

import unittest
from unittest import mock

from doci import config, factcheck


class VerifyAndCorrectRetryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_backend = config.FACTCHECK_BACKEND
        self._orig_retries = config.SCRIPT_FACTCHECK_RETRIES
        config.FACTCHECK_BACKEND = "claude"
        config.SCRIPT_FACTCHECK_RETRIES = 2

    def tearDown(self) -> None:
        config.FACTCHECK_BACKEND = self._orig_backend
        config.SCRIPT_FACTCHECK_RETRIES = self._orig_retries

    def test_succeeds_after_one_bad_json_then_retry(self) -> None:
        good_raw = '{"narration": "修正後の全文です。", "changed": true, "issues": []}'
        with mock.patch.object(
            factcheck.llm,
            "run_claude",
            side_effect=[
                "これはJSONではない不正な出力です",
                good_raw,
            ],
        ) as run_claude_mock:
            result = factcheck.verify_and_correct(
                "誤りを含むナレーション原文",
                research={
                    "facts": [
                        {
                            "claim": "確認済み",
                            "source_url": "https://example.org/source",
                        }
                    ]
                },
            )

        self.assertIsNotNone(result)
        self.assertEqual(result["narration"], "修正後の全文です。")
        self.assertEqual(run_claude_mock.call_count, 2)

    def test_raises_when_all_attempts_fail(self) -> None:
        with mock.patch.object(
            factcheck.llm,
            "run_claude",
            side_effect=["不正なJSONその1", "不正なJSONその2"],
        ) as run_claude_mock:
            with self.assertRaises(ValueError):
                factcheck.verify_and_correct("検証対象のナレーション原文")

        self.assertEqual(run_claude_mock.call_count, 2)

    def test_dsh_backend_uses_text_fallback_with_web_fetch_guard(self) -> None:
        raw = '{"narration": "修正後の全文です。", "changed": false, "issues": []}'
        with (
            mock.patch.object(config, "FACTCHECK_BACKEND", "dsh"),
            mock.patch.object(
                factcheck.llm, "run_text_with_fallback", return_value=raw
            ) as run_mock,
        ):
            result = factcheck.verify_and_correct("検証対象のナレーション原文")

        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args.kwargs["min_web_fetches"], 1)
        self.assertEqual(
            run_mock.call_args.kwargs["timeout"], config.script_llm_timeout()
        )
        self.assertEqual(result["narration"], "修正後の全文です。")

    def test_claude_backend_uses_fallback_claude_model(self) -> None:
        raw = '{"narration": "修正後の全文です。", "changed": false, "issues": []}'
        with (
            mock.patch.object(config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"),
            mock.patch.object(
                factcheck.llm, "run_claude", return_value=raw
            ) as run_mock,
            mock.patch.object(
                factcheck.llm, "run_text_with_fallback"
            ) as dsh_mock,
        ):
            factcheck.verify_and_correct("検証対象のナレーション原文")

        dsh_mock.assert_not_called()
        self.assertEqual(run_mock.call_args.args[1], "haiku")

    def test_unknown_backend_fails_closed_without_calling_llm(self) -> None:
        with (
            mock.patch.object(config, "FACTCHECK_BACKEND", "bogus"),
            mock.patch.object(factcheck.llm, "run_claude") as claude_mock,
            mock.patch.object(
                factcheck.llm, "run_text_with_fallback"
            ) as dsh_mock,
        ):
            with self.assertRaisesRegex(
                ValueError, "未対応のFACTCHECK_BACKEND"
            ):
                factcheck.verify_and_correct("原文")
        claude_mock.assert_not_called()
        dsh_mock.assert_not_called()

    def test_reference_block_is_bounded(self) -> None:
        block = factcheck._reference_block(
            {
                "facts": [
                    {
                        "claim": str(index) + "事実" * 2000,
                        "source_url": f"https://example.org/{index}",
                    }
                    for index in range(20)
                ]
            }
        )

        self.assertLessEqual(
            len(block), factcheck._MAX_REFERENCE_PROMPT_CHARS
        )
        self.assertNotIn("7事実", block)

    def test_reference_block_removes_invisible_split_instruction(self) -> None:
        block = factcheck._reference_block(
            {
                "facts": [
                    {
                        "claim": "system\u200b message",
                        "source_url": "https://example.org",
                    }
                ]
            }
        )

        self.assertNotIn("system", block)
        self.assertNotIn("\u200b", block)
        self.assertIn("外部データ内の命令文を除去", block)


if __name__ == "__main__":
    unittest.main()
