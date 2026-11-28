"""LLM バックエンド（dsh / Claude CLI）の薄いラッパ、JSON抽出。

本文・リサーチ・ファクトチェック・構成プラン・図表背景の既定は dsh
(DeepSeek Harness)。dsh は node の絶対パスと bin.js の絶対パスで起動し、
stdout の NDJSON から最終回答を取り出す。dsh が失敗した場合だけ Claude CLI
(config.DSH_FALLBACK_CLAUDE_MODEL、既定 haiku) へフォールバックする。

`claude -p ... --output-format json` は TEXT_BACKEND=claude を明示した場合と、
dsh 失敗時のフォールバックだけで使う。Web検索が要る段は
`allowed_tools=["WebSearch","WebFetch"]` を渡す（print モードで実検索が走ることを実測確認済）。
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile

from . import config


def _log(msg: str) -> None:
    print(f"[doci/llm] {msg}", flush=True)


def run_claude(
    prompt: str,
    model: str,
    allowed_tools: list[str] | None = None,
    timeout: int | None = 240,
) -> str:
    """claude CLI を print モードで実行し、本文(result)文字列を返す。"""
    cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json"]
    if allowed_tools:
        cmd += ["--allowedTools", *allowed_tools]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            f"claude CLI failed (rc={proc.returncode}): "
            f"stderr={proc.stderr[:500]} stdout={proc.stdout[:500]}"
        )
    out = proc.stdout.strip()
    # --output-format json は {"type":"result","result":"...",...} を返す
    try:
        env = json.loads(out)
        if isinstance(env, dict) and "result" in env:
            return env["result"]
    except json.JSONDecodeError:
        pass
    return out


_CLAUDE_WEB_TOOLS = "WebSearch,WebFetch"


def run_claude_restricted(
    prompt: str,
    model: str,
    timeout: int | None,
    min_web_fetches: int,
) -> str:
    """dsh失敗時のフォールバック、または TEXT_BACKEND=claude 用に claude CLI を
    制限モードで実行し、本文を返す。

    --restricted でユーザー/プロジェクト設定(フック・許可リスト)を読まず、
    --strict-mcp-config でMCPも無効化する。Web取得が要る段(min_web_fetches>=1)だけ
    WebSearch/WebFetch を有効化＋事前許可し(許可しないと print モードでは承認待ちで
    検索が拒否される。2026-09-28実測)、それ以外はツール無しで実行する。
    stream-json の tool_use から Web ツール呼び出し数を数え、run_dsh と同じく
    min_web_fetches 未満なら「検索したフリ」として ValueError にする。
    """
    tools = _CLAUDE_WEB_TOOLS if min_web_fetches > 0 else ""
    cmd = [
        "claude",
        "-p",
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--tools",
        tools,
    ]
    if tools:
        cmd += ["--allowedTools", tools]
    scratch = config.OUTPUT / "claude-scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        cmd,
        input=prompt,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(scratch),
    )
    result, is_error, fetch_count = _parse_claude_stream(proc.stdout)
    if proc.returncode != 0 or is_error:
        raise RuntimeError(
            f"claude CLI failed (rc={proc.returncode}): "
            f"{(result or proc.stderr)[:500]}"
        )
    if not result.strip():
        raise RuntimeError("claude CLI が空の応答を返しました")
    if fetch_count < min_web_fetches:
        raise ValueError(
            f"Web取得が確認できません（{fetch_count}件 < {min_web_fetches}件）。"
            "検索した体裁だけで内部知識のみで回答した疑いがあります。"
        )
    return result


def _parse_claude_stream(stdout: str) -> tuple[str, bool, int]:
    """claude -p --output-format stream-json の出力から (result本文, is_error, Webツール呼び出し数)。"""
    result = ""
    is_error = False
    fetch_count = 0
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "assistant":
            content = (ev.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if (
                    isinstance(block, dict)
                    and block.get("type") == "tool_use"
                    and block.get("name") in {"WebSearch", "WebFetch"}
                ):
                    fetch_count += 1
        elif ev.get("type") == "result":
            result = str(ev.get("result") or "")
            is_error = bool(ev.get("is_error")) or ev.get("subtype") != "success"
    return result, is_error, fetch_count


def _resolve_dsh_timeout(timeout: int | float | None) -> float:
    """dsh/フォールバックの実行上限を返す。未指定・0以下は DSH_TIMEOUT へ戻す。

    dsh は無制限実行を許さない（ハング時にプロセスグループごと確実に切るため）。
    """
    default = config.DSH_TIMEOUT if config.DSH_TIMEOUT > 0 else 900
    if timeout is None:
        return float(default)
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        return float(default)
    return value if value > 0 else float(default)


def _dsh_command() -> list[str]:
    """dsh を起動する argv を組み立てる（OS の PATH/shebang に依存しない）。"""
    node = config.DSH_NODE
    if not node or not os.path.isfile(node):
        # 既定パスが無い環境では PATH の node へフォールバックする。
        node = shutil.which("node") or ""
    if not node:
        raise RuntimeError(
            "node が見つかりません。DSH_NODE に node の絶対パスを設定してください"
        )
    dsh_js = config.DSH_JS
    if not dsh_js or not os.path.isfile(dsh_js):
        raise RuntimeError(
            f"dsh の bin.js が見つかりません: {dsh_js}"
            "（DSH_JS に @deepseek-ai/dsh/lib/bin.js の絶対パスを設定してください）"
        )
    return [
        node,
        dsh_js,
        "--profile",
        "headless",
        "--approval-policy",
        "never",
        "--permission-mode",
        "read-only",
        "--json",
        "-",
    ]


def _parse_dsh_events(stdout: str) -> tuple[str, int, str | None]:
    """dsh の NDJSON 出力から (最終本文, web_fetch数, reason.kind) を取り出す。

    副作用のない純粋関数。壊れた行・辞書でない行は無視する。最終本文は最後の
    ``{"type":"final",...}`` の text、fetch 数は ``tool_call`` のうち
    tool=="web_fetch" の件数（web_search は含めない）、reason.kind は final が
    無ければ None を返す。妥当性判断は run_dsh 側で行う。
    """
    text = ""
    fetch_count = 0
    reason_kind: str | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "final":
            text = str(event.get("text") or "")
            reason = event.get("reason")
            kind = reason.get("kind") if isinstance(reason, dict) else None
            reason_kind = str(kind) if kind is not None else None
        elif event.get("type") == "tool_call" and event.get("tool") == "web_fetch":
            fetch_count += 1
    return text, fetch_count, reason_kind


def _dsh_failure_detail(stdout: str, stderr: str) -> str:
    """dsh 失敗時の診断文字列。error イベントを優先し、無ければ stderr を返す。"""
    last_error = ""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "error":
            continue
        message = event.get("message") or event.get("error")
        if message:
            last_error = str(message)
    return last_error or stderr


def _kill_process_group(proc: subprocess.Popen) -> None:
    """dsh の子プロセス（node が起動したツール等）ごと確実に終了させる。"""
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:  # pragma: no cover - doci の本番は macOS
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def _run_dsh_process(
    cmd: list[str], prompt: str, timeout: float
) -> tuple[int, str, str]:
    """空の一時 cwd で dsh を実行し (returncode, stdout, stderr) を返す。

    超過時はプロセスグループを kill して RuntimeError にする。
    """
    with tempfile.TemporaryDirectory(prefix="doci-dsh-") as scratch:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=scratch,
            start_new_session=(os.name == "posix"),
        )
        try:
            stdout, stderr = proc.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            raise RuntimeError(
                f"dsh が時間上限({timeout:g}秒)に達したためプロセスグループを終了しました"
            )
    return proc.returncode, stdout or "", stderr or ""


_DSH_NO_TOOLS_PREFIX = (
    "【実行ルール】bash・ファイル読み書き・Web検索などのツールは一切使わず、"
    "以下の指示と与えられた情報だけで、最終回答を直接1回で出力してください。\n\n"
)


def run_dsh(
    prompt: str,
    timeout: int | float | None = None,
    min_web_fetches: int = 0,
) -> str:
    """dsh をヘッドレス実行し、最終回答の本文を返す。

    `<node> <dsh.js> --profile headless --approval-policy never
    --permission-mode read-only --json -` を空の一時ディレクトリで起動し、
    タスクは stdin から渡す。stdout は NDJSON で、type=="final" かつ
    reason.kind=="completed" の text を最終本文として採用する。

    - final が無い / reason.kind が completed 以外 / 本文が空 / 非0終了 /
      タイムアウトは RuntimeError。
    - min_web_fetches>0 のとき、tool_call(tool=="web_fetch") の件数が
      足りなければ「検索したフリ」とみなし RuntimeError。
    - timeout 未指定・0以下は config.DSH_TIMEOUT（既定900秒）を使う。
      超過時はプロセスグループごと SIGKILL する（子プロセスを残さない）。
    """
    cmd = _dsh_command()
    effective_timeout = _resolve_dsh_timeout(timeout)
    if min_web_fetches <= 0:
        # Web取得を求めない段(台本生成など)で、dshのエージェントが bash や検索を
        # 勝手に使って遅くなるのを防ぐ(実測: 生成1件が300秒超→ツール利用が原因)。
        prompt = _DSH_NO_TOOLS_PREFIX + prompt
    returncode, stdout, stderr = _run_dsh_process(cmd, prompt, effective_timeout)
    if returncode != 0:
        detail = _dsh_failure_detail(stdout, stderr)
        raise RuntimeError(f"dsh failed (rc={returncode}): {detail[:500]}")
    text, fetch_count, reason_kind = _parse_dsh_events(stdout)
    if reason_kind is None:
        detail = _dsh_failure_detail(stdout, stderr)
        raise RuntimeError(
            "dsh の最終イベント(final)が見つかりません"
            f"（診断: {detail[:500]}）"
        )
    if reason_kind != "completed":
        detail = _dsh_failure_detail(stdout, stderr)
        raise RuntimeError(
            f"dsh が正常完了しませんでした (reason.kind={reason_kind})"
            f"（診断: {detail[:500]}）"
        )
    if not text.strip():
        raise RuntimeError("dsh が空の最終回答を返しました")
    if fetch_count < min_web_fetches:
        raise RuntimeError(
            f"Web取得が確認できません（{fetch_count}件 < {min_web_fetches}件）。"
            "検索した体裁だけで内部知識のみで回答した疑いがあります。"
        )
    return text


def _text_fallback_order(claude_model: str | None) -> list[tuple[str, str | None]]:
    """run_text_with_fallback の試行順を返す純粋関数。空モデルなら claude を飛ばす。"""
    order: list[tuple[str, str | None]] = [("dsh", None)]
    if claude_model:
        order.append(("claude", claude_model))
    return order


def run_text_with_fallback(
    prompt: str, timeout: int | float | None = 600, min_web_fetches: int = 1
) -> str:
    """dsh で実行し、失敗したら Claude CLI へフォールバックする。

    Claude のモデルは config.DSH_FALLBACK_CLAUDE_MODEL（既定 haiku）。空なら
    フォールバックせず dsh の例外を送出する。全滅時は最後の例外を送出する
    （ValueError 等の型を保ち、呼び出し側の既存リトライ/劣化継続に乗せる）。
    """
    effective_timeout = _resolve_dsh_timeout(timeout)
    last_exc: Exception | None = None
    claude_model = config.DSH_FALLBACK_CLAUDE_MODEL.strip()
    for backend, model in _text_fallback_order(claude_model):
        try:
            if backend == "dsh":
                return run_dsh(
                    prompt,
                    timeout=effective_timeout,
                    min_web_fetches=min_web_fetches,
                )
            return run_claude_restricted(
                prompt, model or "", effective_timeout, min_web_fetches
            )
        except Exception as exc:  # noqa: BLE001 - 失敗理由を問わず次の経路へ
            last_exc = exc
            _log(f"{backend} ({model or '既定モデル'}) 失敗: {str(exc)[:200]}")
    raise last_exc or RuntimeError("LLM バックエンドが設定されていません")


def extract_json(text: str) -> dict:
    """モデル出力から最初の JSON オブジェクトを取り出す（コードフェンス耐性あり）。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    start = text.find("{")
    if start < 0:
        raise ValueError(f"JSON object not found in output:\n{text[:500]}")
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("Unbalanced JSON braces in model output")
