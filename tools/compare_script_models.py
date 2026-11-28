#!/usr/bin/env python3
"""dsh と Claude (haiku) の台本生成を同一題材・同一プロンプトで比較する。

生成のみを行い、YouTube アップロードや動画生成は一切しない。
出力は JSON（stdout と output/model_compare/summary.json）。

例:
    python tools/compare_script_models.py --n 3
    python tools/compare_script_models.py --channel ideology --corner communism
    python tools/compare_script_models.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from doci import ai_text, channel, config, corners, factcheck, llm  # noqa: E402

DEFAULT_TOPICS = (
    "英国1855年の有限責任法は、経営者の『責任のフタ』をどう変えたのか",
    "YouTubeの推薦アルゴリズムについて、公式一次資料で確認できる範囲",
    "1929年の大恐慌と株価指数の推移から、投資家は何を学べるのか",
)
_OUT_DIR = config.ROOT / "output" / "model_compare"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="dsh と Claude (haiku) の台本生成を同一題材で比較（生成のみ）"
    )
    parser.add_argument("--channel", default="ideology", help="チャンネルID")
    parser.add_argument("--corner", default="communism", help="コーナーキー")
    parser.add_argument(
        "--n",
        type=int,
        default=3,
        help="比較する題材数（既定3）",
    )
    parser.add_argument(
        "--topic",
        action="append",
        default=None,
        help="題材を明示（複数指定可。未指定なら既定題材を --n 件使う）",
    )
    parser.add_argument(
        "--model",
        action="append",
        choices=("dsh", "claude"),
        default=None,
        help="比較するモデル（既定: dsh と claude の両方）",
    )
    parser.add_argument(
        "--timeout", type=float, default=float(config.DSH_TIMEOUT), help="1回の上限秒"
    )
    parser.add_argument(
        "--no-factcheck",
        action="store_true",
        help="ファクトチェックを実行しない（所要時間を短縮）",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="アップロードしない（このツールは常に生成のみ。互換用のno-op）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=_OUT_DIR,
        help="生成物の保存先（既定 output/model_compare）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="実行計画だけを JSON で出して終了する",
    )
    return parser.parse_args(argv)


def _topics(args: argparse.Namespace) -> list[str]:
    if args.topic:
        return [t.strip() for t in args.topic if t.strip()][: args.n]
    return list(DEFAULT_TOPICS[: args.n])


def _models(args: argparse.Namespace) -> list[str]:
    return args.model or ["dsh", "claude"]


def _build_prompt(
    spec: channel.ChannelSpec, corner, topic: str
) -> str:
    # corners.build_prompt は題材を固定しないため、比較用の固定題材を末尾に足す。
    prompt = corners.build_prompt(spec, corner, date.today().isoformat(), [])
    return (
        prompt
        + "\n## 比較用の固定題材（この題材で台本を書く）\n"
        + f"{topic}\n"
        + "上の題材から外れず、通常の出力JSONだけを返してください。\n"
    )


def _generate(model: str, prompt: str, timeout: float) -> tuple[str, float]:
    started = time.monotonic()
    if model == "dsh":
        raw = llm.run_dsh(prompt, timeout=timeout, min_web_fetches=0)
    else:
        raw = llm.run_claude(
            prompt, config.DSH_FALLBACK_CLAUDE_MODEL, timeout=timeout
        )
    return raw, time.monotonic() - started


def _factcheck(narration: str) -> dict:
    try:
        result = factcheck.verify_and_correct(narration)
    except Exception as exc:  # noqa: BLE001 - 比較結果として記録する
        return {"ok": False, "changed": False, "issues": 0, "error": str(exc)[:300]}
    if result is None:
        return {"ok": False, "changed": False, "issues": 0, "error": "no result"}
    issues = result.get("issues") or []
    return {
        "ok": True,
        "changed": bool(result.get("changed")),
        "issues": len(issues),
    }


def _run_one(
    model: str,
    prompt: str,
    topic_index: int,
    topic: str,
    timeout: float,
    out_dir: Path,
    do_factcheck: bool,
) -> dict:
    record: dict = {
        "model": model,
        "topic_index": topic_index,
        "topic": topic,
        "ok": False,
        "json_valid": False,
        "seconds": 0.0,
        "factcheck_ok": None,
        "factcheck_changed": None,
        "factcheck_issues": None,
        "title": "",
        "narration_excerpt": "",
        "error": "",
    }
    try:
        raw, seconds = _generate(model, prompt, timeout)
        record["seconds"] = round(seconds, 2)
        data = llm.extract_json(raw)
        record["json_valid"] = all(key in data for key in ai_text.REQUIRED_KEYS)
        if not record["json_valid"]:
            raise ValueError(
                f"必須キーが不足しています: {sorted(set(ai_text.REQUIRED_KEYS) - set(data))}"
            )
        record["title"] = str(data.get("title") or "")
        record["narration_excerpt"] = str(data.get("narration") or "")[:200]
        (out_dir / f"{model}_{topic_index + 1:02d}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out_dir / f"{model}_{topic_index + 1:02d}.raw.txt").write_text(
            raw, encoding="utf-8"
        )
        if do_factcheck:
            fc = _factcheck(str(data.get("narration") or ""))
            record["factcheck_ok"] = fc["ok"]
            record["factcheck_changed"] = fc["changed"]
            record["factcheck_issues"] = fc["issues"]
            if fc.get("error"):
                record["error"] = fc["error"]
        record["ok"] = record["json_valid"] and (
            record["factcheck_ok"] is not False
        )
    except Exception as exc:  # noqa: BLE001 - 比較結果として記録する
        record["error"] = f"{type(exc).__name__}: {str(exc)[:400]}"
    return record


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.n <= 0:
        print("--n は1以上を指定してください", file=sys.stderr)
        return 2
    spec = channel.load(args.channel)
    if args.corner not in spec.corners:
        print(
            f"コーナーが見つかりません: {args.corner}（候補: {', '.join(spec.corners)}）",
            file=sys.stderr,
        )
        return 2
    corner = spec.corners[args.corner]
    topics = _topics(args)
    models = _models(args)
    claude_calls = len(topics) if "claude" in models else 0
    # 最初に Claude 呼び出し回数を表示する（dsh 失敗時のフォールバックは含まない）。
    print(f"Claude呼び出し回数: {claude_calls}")

    out_dir: Path = args.output
    plan = {
        "channel": spec.id,
        "corner": corner.key,
        "topics": topics,
        "models": models,
        "claude_direct_calls": claude_calls,
        "factcheck": not args.no_factcheck,
        "upload": False,
        "timeout_seconds": args.timeout,
        "output": str(out_dir),
        "generate_only": True,
    }
    if args.dry_run:
        print(json.dumps({"dry_run": True, "plan": plan}, ensure_ascii=False, indent=2))
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    results = {model: [] for model in models}
    for index, topic in enumerate(topics):
        prompt = _build_prompt(spec, corner, topic)
        for model in models:
            print(
                f"[{index + 1}/{len(topics)}] {model} 生成中…",
                file=sys.stderr,
                flush=True,
            )
            record = _run_one(
                model,
                prompt,
                index,
                topic,
                args.timeout,
                out_dir,
                not args.no_factcheck,
            )
            results[model].append(record)
            # 途中で打ち切られても結果が残るよう、1件ごとに追記する。
            with (out_dir / "results.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    payload = {
        "plan": plan,
        "results": results,
        "summary": {
            model: {
                "ok": sum(1 for row in rows if row["ok"]),
                "json_valid": sum(1 for row in rows if row["json_valid"]),
                "factcheck_ok": sum(
                    1 for row in rows if row["factcheck_ok"] is True
                ),
                "avg_seconds": (
                    round(
                        sum(row["seconds"] for row in rows) / len(rows), 2
                    )
                    if rows
                    else 0.0
                ),
            }
            for model, rows in results.items()
        },
    }
    (out_dir / "summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
