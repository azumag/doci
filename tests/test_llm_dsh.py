"""dsh バックエンドの単体テスト（ネットワーク・実プロセス起動なし）。

NDJSON パース、TEXT_BACKEND 検証、フォールバック順、run_dsh の契約
（final/completed/空本文/Web取得ガード/タイムアウト時のプロセスグループkill）
を確認する。
"""
from __future__ import annotations

import json
import subprocess
import unittest
from unittest import mock

from doci import config, llm


def _line(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _final(text: str, kind: str = "completed") -> str:
    return _line(
        {
            "type": "final",
            "sessionId": "session-1",
            "reason": {"kind": kind},
            "text": text,
        }
    )


class ParseDshEventsTest(unittest.TestCase):
    def test_tool_calls_and_final_message(self) -> None:
        stdout = "\n".join(
            [
                _line({"type": "tool_call", "tool": "web_search", "input": {"query": "q"}}),
                _line({"type": "tool_call", "tool": "web_fetch", "input": {"url": "https://x"}}),
                _line({"type": "tool_call", "tool": "web_fetch", "input": {"url": "https://y"}}),
                _final("最終回答です"),
            ]
        )
        text, fetch_count, reason = llm._parse_dsh_events(stdout)
        self.assertEqual(text, "最終回答です")
        self.assertEqual(fetch_count, 2)
        self.assertEqual(reason, "completed")

    def test_invalid_json_lines_are_skipped(self) -> None:
        stdout = "\n".join(
            ["not json at all {{{", _line({"type": "other"}), _final("回答"), "  "]
        )
        text, fetch_count, reason = llm._parse_dsh_events(stdout)
        self.assertEqual(text, "回答")
        self.assertEqual(fetch_count, 0)
        self.assertEqual(reason, "completed")

    def test_last_final_wins(self) -> None:
        stdout = "\n".join([_final("最初"), _final("最後")])
        text, _, reason = llm._parse_dsh_events(stdout)
        self.assertEqual(text, "最後")
        self.assertEqual(reason, "completed")

    def test_missing_final_returns_none_reason(self) -> None:
        stdout = _line({"type": "tool_call", "tool": "web_fetch", "input": {}})
        text, fetch_count, reason = llm._parse_dsh_events(stdout)
        self.assertEqual(text, "")
        self.assertEqual(fetch_count, 1)
        self.assertIsNone(reason)

    def test_non_completed_reason_is_returned(self) -> None:
        text, _, reason = llm._parse_dsh_events(_final("途中", kind="aborted"))
        self.assertEqual(text, "途中")
        self.assertEqual(reason, "aborted")

    def test_final_without_reason_has_none_kind(self) -> None:
        stdout = _line({"type": "final", "text": "回答"})
        _, _, reason = llm._parse_dsh_events(stdout)
        self.assertIsNone(reason)


class DshCommandTest(unittest.TestCase):
    def test_uses_absolute_node_and_bin_js_without_npx(self) -> None:
        with (
            mock.patch.object(config, "DSH_NODE", "/opt/node/bin/node"),
            mock.patch.object(config, "DSH_JS", "/opt/dsh/lib/bin.js"),
            mock.patch.object(llm.os.path, "isfile", return_value=True),
        ):
            cmd = llm._dsh_command()

        self.assertEqual(cmd[0], "/opt/node/bin/node")
        self.assertEqual(cmd[1], "/opt/dsh/lib/bin.js")
        self.assertNotIn("npx", cmd)
        self.assertEqual(cmd[-1], "-")
        self.assertIn("--profile", cmd)
        self.assertIn("headless", cmd)
        self.assertIn("--approval-policy", cmd)
        self.assertIn("never", cmd)
        self.assertIn("--permission-mode", cmd)
        self.assertIn("read-only", cmd)
        self.assertIn("--json", cmd)

    def test_falls_back_to_path_node_when_default_is_missing(self) -> None:
        with (
            mock.patch.object(config, "DSH_NODE", "/missing/node"),
            mock.patch.object(config, "DSH_JS", "/opt/dsh/lib/bin.js"),
            mock.patch.object(
                llm.os.path, "isfile", side_effect=lambda p: p == "/opt/dsh/lib/bin.js"
            ),
            mock.patch.object(llm.shutil, "which", return_value="/usr/bin/node"),
        ):
            cmd = llm._dsh_command()
        self.assertEqual(cmd[0], "/usr/bin/node")

    def test_missing_dsh_js_fails_clearly(self) -> None:
        with (
            mock.patch.object(config, "DSH_NODE", "/opt/node/bin/node"),
            mock.patch.object(config, "DSH_JS", "/missing/bin.js"),
            mock.patch.object(llm.os.path, "isfile", return_value=False),
            mock.patch.object(llm.shutil, "which", return_value="/usr/bin/node"),
        ):
            with self.assertRaisesRegex(RuntimeError, "bin.js が見つかりません"):
                llm._dsh_command()


class RunDshTest(unittest.TestCase):
    def _run(self, stdout: str, *, returncode: int = 0, stderr: str = "") -> str:
        with (
            mock.patch.object(llm, "_dsh_command", return_value=["node", "dsh"]),
            mock.patch.object(
                llm,
                "_run_dsh_process",
                return_value=(returncode, stdout, stderr),
            ),
        ):
            return llm.run_dsh("prompt", min_web_fetches=0)

    def test_returns_final_text(self) -> None:
        self.assertEqual(self._run(_final("本文")), "本文")

    def test_nonzero_exit_raises_with_error_event(self) -> None:
        stdout = _line({"type": "error", "message": "認証エラー"})
        with self.assertRaisesRegex(RuntimeError, "認証エラー"):
            self._run(stdout, returncode=1)

    def test_missing_final_raises(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "final"):
            self._run(_line({"type": "tool_call", "tool": "web_fetch"}))

    def test_non_completed_reason_raises(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "aborted"):
            self._run(_final("本文", kind="aborted"))

    def test_empty_text_raises(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "空の最終回答"):
            self._run(_final("   "))

    def test_too_few_web_fetches_raises(self) -> None:
        with (
            mock.patch.object(llm, "_dsh_command", return_value=["node", "dsh"]),
            mock.patch.object(
                llm,
                "_run_dsh_process",
                return_value=(0, _final("本文"), ""),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Web取得が確認できません"):
                llm.run_dsh("prompt", min_web_fetches=1)

    def test_web_fetch_count_meets_guard(self) -> None:
        stdout = "\n".join(
            [
                _line({"type": "tool_call", "tool": "web_fetch"}),
                _final("本文"),
            ]
        )
        with (
            mock.patch.object(llm, "_dsh_command", return_value=["node", "dsh"]),
            mock.patch.object(
                llm, "_run_dsh_process", return_value=(0, stdout, "")
            ),
        ):
            self.assertEqual(llm.run_dsh("prompt", min_web_fetches=1), "本文")

    def test_unset_and_zero_timeout_use_configured_default(self) -> None:
        with (
            mock.patch.object(llm, "_dsh_command", return_value=["node", "dsh"]),
            mock.patch.object(config, "DSH_TIMEOUT", 777),
            mock.patch.object(
                llm, "_run_dsh_process", return_value=(0, _final("本文"), "")
            ) as run_mock,
        ):
            llm.run_dsh("prompt")
            llm.run_dsh("prompt", timeout=0)
        self.assertEqual(
            [call.args[2] for call in run_mock.call_args_list], [777.0, 777.0]
        )

    def test_explicit_timeout_is_used(self) -> None:
        with (
            mock.patch.object(llm, "_dsh_command", return_value=["node", "dsh"]),
            mock.patch.object(
                llm, "_run_dsh_process", return_value=(0, _final("本文"), "")
            ) as run_mock,
        ):
            llm.run_dsh("prompt", timeout=12.5)
        self.assertEqual(run_mock.call_args.args[2], 12.5)

    def test_timeout_kills_process_group(self) -> None:
        process = mock.Mock()
        process.communicate.side_effect = [
            subprocess.TimeoutExpired(["node", "dsh"], 1),
            ("", ""),
        ]
        process.returncode = -9
        with (
            mock.patch.object(llm.subprocess, "Popen", return_value=process),
            mock.patch.object(llm, "_kill_process_group") as kill_mock,
        ):
            with self.assertRaisesRegex(RuntimeError, "プロセスグループ"):
                llm._run_dsh_process(["node", "dsh"], "prompt", 1.0)

        kill_mock.assert_called_once_with(process)
        self.assertEqual(process.communicate.call_count, 2)


class TextFallbackOrderTest(unittest.TestCase):
    def test_order_is_dsh_then_claude(self) -> None:
        self.assertEqual(
            llm._text_fallback_order("haiku"),
            [("dsh", None), ("claude", "haiku")],
        )

    def test_empty_claude_model_skips_fallback(self) -> None:
        self.assertEqual(llm._text_fallback_order(""), [("dsh", None)])
        self.assertEqual(llm._text_fallback_order(None), [("dsh", None)])

    def test_dsh_success_does_not_call_claude(self) -> None:
        with (
            mock.patch.object(llm, "run_dsh", return_value="ok") as dsh_mock,
            mock.patch.object(llm, "run_claude_restricted") as claude_mock,
        ):
            self.assertEqual(llm.run_text_with_fallback("p"), "ok")
        dsh_mock.assert_called_once()
        claude_mock.assert_not_called()

    def test_dsh_failure_falls_back_to_claude_with_same_budget(self) -> None:
        with (
            mock.patch.object(
                config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"
            ),
            mock.patch.object(
                llm, "run_dsh", side_effect=RuntimeError("dsh failed")
            ),
            mock.patch.object(
                llm, "run_claude_restricted", return_value="claude ok"
            ) as claude_mock,
        ):
            result = llm.run_text_with_fallback(
                "p", timeout=30, min_web_fetches=2
            )
        self.assertEqual(result, "claude ok")
        self.assertEqual(claude_mock.call_args.args[1], "haiku")
        self.assertEqual(claude_mock.call_args.args[2], 30.0)
        self.assertEqual(claude_mock.call_args.args[3], 2)

    def test_empty_claude_model_raises_dsh_error(self) -> None:
        with (
            mock.patch.object(config, "DSH_FALLBACK_CLAUDE_MODEL", ""),
            mock.patch.object(
                llm, "run_dsh", side_effect=RuntimeError("dsh failed")
            ),
            mock.patch.object(llm, "run_claude_restricted") as claude_mock,
        ):
            with self.assertRaisesRegex(RuntimeError, "dsh failed"):
                llm.run_text_with_fallback("p")
        claude_mock.assert_not_called()

    def test_both_failing_raises_last_error(self) -> None:
        with (
            mock.patch.object(
                config, "DSH_FALLBACK_CLAUDE_MODEL", "haiku"
            ),
            mock.patch.object(
                llm, "run_dsh", side_effect=RuntimeError("dsh failed")
            ),
            mock.patch.object(
                llm, "run_claude_restricted", side_effect=ValueError("claude failed")
            ),
        ):
            with self.assertRaisesRegex(ValueError, "claude failed"):
                llm.run_text_with_fallback("p")


class TextBackendValidationTest(unittest.TestCase):
    def test_supported_values(self) -> None:
        config._validate_text_backend("dsh")
        config._validate_text_backend("claude")

    def test_retired_values_fail_with_explicit_migration_message(self) -> None:
        for value in ("codex", "opencode", "opencode_go"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    ValueError, "廃止された値です。dsh か claude を指定してください"
                ):
                    config._validate_text_backend(value)

    def test_unknown_value_fails(self) -> None:
        with self.assertRaisesRegex(ValueError, "未対応の TEXT_BACKEND"):
            config._validate_text_backend("bogus")

    def test_pipeline_backend_retired_value_fails(self) -> None:
        with self.assertRaisesRegex(
            ValueError, "RESEARCH_BACKEND=codex は廃止された値です"
        ):
            config._validate_pipeline_backend("RESEARCH_BACKEND", "codex")

    def test_pipeline_backend_unknown_value_fails(self) -> None:
        with self.assertRaisesRegex(ValueError, "未対応のバックエンド設定"):
            config._validate_pipeline_backend("CHART_BG_BACKEND", "bogus")

    def test_default_aux_backend_follows_text_backend(self) -> None:
        with mock.patch.object(config, "TEXT_BACKEND", "dsh"):
            self.assertEqual(config._default_aux_backend(), "dsh")
        with mock.patch.object(config, "TEXT_BACKEND", "claude"):
            self.assertEqual(config._default_aux_backend(), "claude")


if __name__ == "__main__":
    unittest.main()
