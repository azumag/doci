"""ai_text のバックエンド切替とタイムアウト解決のテスト（ネットワーク不要）。"""
from __future__ import annotations

import unittest
from unittest import mock

from doci import ai_text, config


class WriteTimeoutTest(unittest.TestCase):
    def test_default_uses_write_llm_timeout(self) -> None:
        with mock.patch.object(config, "WRITE_LLM_TIMEOUT", 900):
            self.assertEqual(ai_text._write_timeout(), 900)

    def test_zero_disables_timeout(self) -> None:
        with mock.patch.object(config, "WRITE_LLM_TIMEOUT", 0):
            self.assertIsNone(ai_text._write_timeout())

    def test_positive_override_is_kept(self) -> None:
        self.assertEqual(ai_text._write_timeout(30), 30)

    def test_explicit_none_disables_timeout(self) -> None:
        self.assertIsNone(ai_text._write_timeout(None))


class DispatchBackendTest(unittest.TestCase):
    def test_dsh_uses_text_fallback_without_web_fetch_requirement(self) -> None:
        with (
            mock.patch.object(config, "TEXT_BACKEND", "dsh"),
            mock.patch.object(
                ai_text.llm, "run_text_with_fallback", return_value="{}"
            ) as run_mock,
        ):
            self.assertEqual(ai_text._dispatch("prompt", timeout=17), "{}")

        run_mock.assert_called_once_with(
            "prompt", timeout=17, min_web_fetches=0
        )

    def test_dsh_default_timeout_is_passed_as_none(self) -> None:
        with (
            mock.patch.object(config, "TEXT_BACKEND", "dsh"),
            mock.patch.object(
                ai_text.llm, "run_text_with_fallback", return_value="{}"
            ) as run_mock,
        ):
            ai_text._dispatch("prompt")

        self.assertIsNone(run_mock.call_args.kwargs["timeout"])

    def test_claude_uses_restricted_cli_with_fallback_model(self) -> None:
        with (
            mock.patch.object(config, "TEXT_BACKEND", "claude"),
            mock.patch.object(config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"),
            mock.patch.object(config, "WRITE_LLM_TIMEOUT", 900),
            mock.patch.object(
                ai_text.llm, "run_claude_restricted", return_value="{}"
            ) as run_mock,
        ):
            self.assertEqual(ai_text._dispatch("prompt"), "{}")

        run_mock.assert_called_once_with("prompt", "haiku", 900, 0)

    def test_claude_explicit_timeout_is_kept(self) -> None:
        with (
            mock.patch.object(config, "TEXT_BACKEND", "claude"),
            mock.patch.object(config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"),
            mock.patch.object(
                ai_text.llm, "run_claude_restricted", return_value="{}"
            ) as run_mock,
        ):
            ai_text._dispatch("prompt", timeout=17)

        self.assertEqual(run_mock.call_args.args[2], 17)

    def test_unknown_backend_fails_closed(self) -> None:
        with mock.patch.object(config, "TEXT_BACKEND", "bogus"):
            with self.assertRaisesRegex(ValueError, "unknown TEXT_BACKEND"):
                ai_text._dispatch("prompt")


if __name__ == "__main__":
    unittest.main()
