#!/usr/bin/env python3
"""後方互換エイリアス。比較本体は tools/compare_script_models.py を使う。

dsh と Claude (haiku) を同一題材で比較し、生成のみ・アップロードなしで
JSON 妥当性・所要秒・ファクトチェック通過・台本冒頭抜粋を JSON 出力する。
"""
from __future__ import annotations

from compare_script_models import main

if __name__ == "__main__":
    raise SystemExit(main())
