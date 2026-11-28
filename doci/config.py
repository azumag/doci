"""設定とパス。.env を軽量パースして os.environ にマージ（実環境変数を優先）。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "doci"
PROMPTS = PKG / "prompts"
ASSETS = ROOT / "assets"
BGM_DIR = ROOT / "channels" / "ideology" / "bgm"  # 後方互換の既定BGM
CONFIG_DIR = ROOT / "config"
OUTPUT = ROOT / "output"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        # 実環境変数を優先（クラウドの Secrets を上書きしない）
        os.environ.setdefault(key, val)


# 検証用に .env のパスを差し替えられるようにする（doci.admin の保存前検証専用）。
# 未設定なら従来どおり ROOT/.env を読む＝運用挙動は一切変わらない。
_load_dotenv(Path(os.environ["DOCI_DOTENV"]) if os.environ.get("DOCI_DOTENV") else ROOT / ".env")


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def get_int(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, str(default)))
    except (TypeError, ValueError):
        return default


def get_float(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, str(default)))
    except (TypeError, ValueError):
        return default


def get_bool(key: str, default: bool = False) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


# --- text ---
# 本文・リサーチ・ファクトチェック・構成プラン・図表背景は dsh (DeepSeek Harness)
# の既定モデル (deepseek-v4.1-flash) を使う。モデル名を doci 側から指定しない。
# launchd の PATH では shebang (#!/usr/bin/env node) が解決できない恐れがあるため、
# node と dsh の bin.js は絶対パスで起動する。既定の node が無い場合だけ
# PATH の node にフォールバックする（llm.run_dsh 参照）。
DSH_NODE = get(
    "DSH_NODE", "/Users/azumag/.nvm/versions/node/v24.22.1/bin/node"
)
DSH_JS = get(
    "DSH_JS",
    "/Users/azumag/.local/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js",
)
# dsh 1回の実行上限（秒）。0以下でも llm.run_dsh が既定900秒へ戻す。
DSH_TIMEOUT = get_int("DSH_TIMEOUT", 900)
# dsh 失敗時にだけ使う Claude CLI のモデル。空ならフォールバックしない。
DSH_FALLBACK_CLAUDE_MODEL = get("DSH_FALLBACK_CLAUDE_MODEL", "haiku")

TEXT_BACKEND = get("TEXT_BACKEND", "dsh")
_SUPPORTED_TEXT_BACKENDS = frozenset({"dsh", "claude"})
# 廃止済みの旧値。黙って dsh/claude へ読み替えず、起動時に明示的に失敗させる。
_RETIRED_TEXT_BACKENDS = frozenset(
    {"codex", "opencode", "opencode_go", "anthropic", "claude_cli"}
)


def _validate_text_backend(value: str) -> None:
    """TEXT_BACKEND の許容値を検証する（副作用なし・単体テスト可能）。"""
    if value in _SUPPORTED_TEXT_BACKENDS:
        return
    if value.replace("-", "_") in _RETIRED_TEXT_BACKENDS:
        raise ValueError(
            f"TEXT_BACKEND={value} は廃止された値です。"
            "dsh か claude を指定してください"
        )
    raise ValueError(
        f"未対応の TEXT_BACKEND です: {value}"
        f"（対応値: {', '.join(sorted(_SUPPORTED_TEXT_BACKENDS))}）"
    )


# --- 台本品質: 前段リサーチ＋後段ファクトチェック (issue #6) ---
# SCRIPT_RESEARCH: 下書き前に dsh/claude で題材を選び参考資料を整理した
#   「参考事実」を作り、下書きに具体を織り込ませる。SCRIPT_FACTCHECK: 下書き後に
#   同じ経路で事実主張を検証し narration を自動修正する。いずれも既定OFF。
SCRIPT_RESEARCH = get_bool("SCRIPT_RESEARCH", False)
SCRIPT_FACTCHECK = get_bool("SCRIPT_FACTCHECK", False)
# FACTCHECK単独でも従来どおり検証資料を取得するが、明示的に無効化できる。
SCRIPT_FACTCHECK_RESEARCH = get_bool("SCRIPT_FACTCHECK_RESEARCH", True)
_SUPPORTED_PIPELINE_BACKENDS = frozenset({"dsh", "claude"})
_RETIRED_PIPELINE_BACKENDS = frozenset({"codex", "opencode", "opencode_go"})


def _default_aux_backend() -> str:
    """TEXT_BACKEND 未指定時の補助段の既定値を返す（副作用なし）。"""
    return "claude" if TEXT_BACKEND == "claude" else "dsh"


_AUX_BACKEND_DEFAULT = _default_aux_backend()
RESEARCH_BACKEND = get("RESEARCH_BACKEND", _AUX_BACKEND_DEFAULT)
FACTCHECK_BACKEND = get("FACTCHECK_BACKEND", _AUX_BACKEND_DEFAULT)
CHART_BG_BACKEND = get("CHART_BG_BACKEND", _AUX_BACKEND_DEFAULT)


def _validate_pipeline_backend(name: str, value: str) -> None:
    """補助段バックエンドの許容値を検証する（副作用なし・単体テスト可能）。"""
    if value in _SUPPORTED_PIPELINE_BACKENDS:
        return
    if value.replace("-", "_") in _RETIRED_PIPELINE_BACKENDS:
        raise ValueError(
            f"{name}={value} は廃止された値です。dsh か claude を指定してください"
        )
    raise ValueError(
        f"未対応のバックエンド設定です: {name}={value}"
        f"（対応値: {', '.join(sorted(_SUPPORTED_PIPELINE_BACKENDS))}）"
    )


def validate_pipeline_backends() -> None:
    """日次処理の途中でなく設定読込時にバックエンド値を検証する。"""
    _validate_text_backend(TEXT_BACKEND)
    for name, value in {
        "RESEARCH_BACKEND": RESEARCH_BACKEND,
        "FACTCHECK_BACKEND": FACTCHECK_BACKEND,
        "CHART_BG_BACKEND": CHART_BG_BACKEND,
    }.items():
        _validate_pipeline_backend(name, value)


validate_pipeline_backends()

# リサーチ/チェックは Web検索＋長尺narrationで時間がかかる。0以下は無制限。
SCRIPT_LLM_TIMEOUT = get_int("SCRIPT_LLM_TIMEOUT", 600)
# 執筆(dsh/claude)各試行の上限。0は各試行を明示的に無制限にするモード。
# 下書き全体の上限は別設定で持つ。
WRITE_LLM_TIMEOUT = get_int("WRITE_LLM_TIMEOUT", 900)


def script_llm_timeout() -> int | None:
    """リサーチ/ファクトチェック用の subprocess/API 待機上限を返す。"""
    return SCRIPT_LLM_TIMEOUT if SCRIPT_LLM_TIMEOUT > 0 else None


def script_research_timeout() -> int | None:
    """資料取得とリサーチ再試行を合わせた総待機上限を返す。"""
    if SCRIPT_RESEARCH_TOTAL_TIMEOUT > 0:
        return SCRIPT_RESEARCH_TOTAL_TIMEOUT
    # 総枠を明示しない場合は、従来どおり各試行にSCRIPT_LLM_TIMEOUTを
    # 確保する。再試行を含む総枠はその回数分だけ必要になる。
    per_attempt = script_llm_timeout()
    if per_attempt is None:
        return None
    return per_attempt * max(1, SCRIPT_RESEARCH_RETRIES)


# 下書きの再生成回数。JSON出力が稀に不完全になるため複数回試す。
SCRIPT_DRAFT_RETRIES = get_int("SCRIPT_DRAFT_RETRIES", 3)
# 下書き再試行を含む執筆段全体の予算。個別試行の残り時間をこの上限で絞り、
# backend不調時に複数コーナーを長時間占有し続けないようにする。
SCRIPT_DRAFT_TOTAL_TIMEOUT = get_int(
    "SCRIPT_DRAFT_TOTAL_TIMEOUT", 2700
)
# リサーチの再試行回数。外部Web取得が稀に不正JSONを返すため。高価なので控えめ。
SCRIPT_RESEARCH_RETRIES = get_int("SCRIPT_RESEARCH_RETRIES", 2)
# リサーチ（資料取得＋全試行）をまとめて制限する総予算。0は各試行の
# SCRIPT_LLM_TIMEOUTを再試行回数分確保する（旧来の1回ごとの上限を維持）。
SCRIPT_RESEARCH_TOTAL_TIMEOUT = get_int("SCRIPT_RESEARCH_TOTAL_TIMEOUT", 0)
# 公開済み/キュー済み題材の再利用を避ける既定期間。channel.toml の
# pipeline.topic_cooldown_days でチャンネル単位に上書きでき、0で無効化する。
TOPIC_COOLDOWN_DAYS = get_int("TOPIC_COOLDOWN_DAYS", 30)
# 制作プロセスが異常終了したキュー予約を題材cooldownから外すまでの時間。
# 0以下なら予約を期限なしで有効とする。
TOPIC_RESERVATION_TTL_HOURS = get_int("TOPIC_RESERVATION_TTL_HOURS", 24)
# doci.feedback_issues（issue #39）: Analytics decisionから作成するfeedback issueの上限。
FEEDBACK_ISSUES_MAX_PER_RUN = get_int("FEEDBACK_ISSUES_MAX_PER_RUN", 1)
FEEDBACK_ISSUES_MAX_PER_WEEK = get_int("FEEDBACK_ISSUES_MAX_PER_WEEK", 3)
# 同一仮説(corner+metric+traits)を再度issue化するまでの最短間隔。
FEEDBACK_ISSUES_HYPOTHESIS_COOLDOWN_DAYS = get_int(
    "FEEDBACK_ISSUES_HYPOTHESIS_COOLDOWN_DAYS", 30
)
# doci.tactic_issues（issue #90）: 動画が紹介するYouTube運用施策(viewer_action)を
# GitHub issue化する際の上限・cooldown。週次上限は設けない（新しい施策なら動画公開の
# たびにissue化する運用方針）。重複は fingerprint 一致・施策cooldown・GitHub側の
# 既存issue照合の3層で防ぐ。
TACTIC_ISSUES_MAX_PER_RUN = get_int("TACTIC_ISSUES_MAX_PER_RUN", 1)
# 同一施策(正規化したviewer_action)を再度issue化するまでの最短間隔。
TACTIC_ISSUES_ACTION_COOLDOWN_DAYS = get_int("TACTIC_ISSUES_ACTION_COOLDOWN_DAYS", 30)
# 候補として遡って走査するhistory.jsonlの範囲（日数）。
TACTIC_ISSUES_LOOKBACK_DAYS = get_int("TACTIC_ISSUES_LOOKBACK_DAYS", 14)
# doci.performance_report（issue #92）: 実績フィードバックの自動適用撤去に伴う
# 3日毎のレポートissueサイクル。毎日起動のlaunchdジョブ内でこの時間未経過なら
# チャンネルの当該runをskipし、実質「3日に1回程度」の頻度に保つ。
PERFORMANCE_REPORT_MIN_INTERVAL_HOURS = get_int(
    "PERFORMANCE_REPORT_MIN_INTERVAL_HOURS", 72
)
# 提案した形式仮説(trait)が、この日数以内に同じcornerで投稿された動画へ
# 出現しなければ、その提案は"expired"として打ち切る。
PERFORMANCE_EXPERIMENT_MAX_AGE_DAYS = get_int(
    "PERFORMANCE_EXPERIMENT_MAX_AGE_DAYS", 30
)
# ファクトチェックの再試行回数。長い日本語JSONのエスケープが崩れることがあるため再試行する。
SCRIPT_FACTCHECK_RETRIES = get_int("SCRIPT_FACTCHECK_RETRIES", 2)
# --- 構成プラン: 起承転結＋図表策定（issue #2）。dsh/claude が設計する ---
SCRIPT_PLAN = get_bool("SCRIPT_PLAN", True)
# research無しコーナー(ideology等)向け: plan.topic(起承転結の実質テーマ)でcooldown照合し、
# 重複時にavoidリストへ積んで再設計させる、初回を含めた総試行回数の上限
# (「再設計の回数」ではない。既定3=初回1回+重複時の再設計最大2回)。タイトルの言い換えでは
# 見逃す重複を、内容そのものに近い段階で弾く。超過時は最終試行の結果でスキップへフォールバックする。
PLAN_TOPIC_RETRIES = get_int("PLAN_TOPIC_RETRIES", 3)
# 上記の再設計ループ全体(全試行合計)の時間上限。個別試行はbackend側のタイムアウトに
# 委ねているため、重複検出のたびに再設計するこのループには他段(SCRIPT_DRAFT_TOTAL_TIMEOUT等)
# 同様の総予算が無いと、backendが不調な日に試行回数分だけ待ち時間が積み重なってしまう。
# 超過時はプラン無しにフォールバックし、後段のタイトルベースのcooldown照合に任せる。0は無制限。
PLAN_TOPIC_TOTAL_TIMEOUT = get_int("PLAN_TOPIC_TOTAL_TIMEOUT", 1800)

# --- 画像/動画バックエンド選択 ---
# IMAGE_BACKEND: gemini (既定) | openrouter | minimax  ← 素材が無い時のAI生成フォールバック
IMAGE_BACKEND = get("IMAGE_BACKEND", "gemini")
# VIDEO_BACKEND: none (既定/v1は動画なし) | minimax
VIDEO_BACKEND = get("VIDEO_BACKEND", "none")

# --- 素材調達バックエンド (issue #9): AI生成の前段で実フリー素材を取得 ---
# ASSET_BACKEND: pexels (既定/縦・大量・関連度良/商用OK・帰属不要) | none(常にAI生成)
# 取得できなければ IMAGE_BACKEND のAI生成へフォールバックする二段構え。
ASSET_BACKEND = get("ASSET_BACKEND", "pexels")
PEXELS_API_KEY = get("PEXELS_API_KEY", "")
PEXELS_ORIENTATION = get("PEXELS_ORIENTATION", "portrait")
# 素材の種別: photo(既定) | video(全シーン動画優先) | mix(シーン主画は動画・使い回しは写真)。
# 動画が無ければ写真へ、写真も無ければAI生成へフォールバック。動画は Pexsels Videos。
ASSET_MEDIA = get("ASSET_MEDIA", "photo")
# 検索1回で取る候補数。同一シーンのバリエーション(使い回し回避)はこの中から別候補を選ぶ。
ASSET_PER_PAGE = get_int("ASSET_PER_PAGE", 30)

# --- gemini (画像生成: nano banana) ---
GEMINI_API_KEY = get("GEMINI_API_KEY", "")
GEMINI_IMAGE_MODEL = get("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
GEMINI_API_VERSION = get("GEMINI_API_VERSION", "v1beta")

# --- openrouter (画像生成の代替) ---
OPENROUTER_API_KEY = get("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
OPENROUTER_IMAGE_MODEL = get("OPENROUTER_IMAGE_MODEL", "google/gemini-2.5-flash-image")

# --- minimax (画像/動画。メディアトークン枠が要る) ---
MINIMAX_API_KEY = get("MINIMAX_API_KEY", "")
MINIMAX_MEDIA_BASE_URL = get("MINIMAX_MEDIA_BASE_URL", "https://api.minimax.io/v1").rstrip("/")
MINIMAX_IMAGE_MODEL = get("MINIMAX_IMAGE_MODEL", "image-01")
MINIMAX_VIDEO_MODEL = get("MINIMAX_VIDEO_MODEL", "MiniMax-Hailuo-2.3")
MINIMAX_VIDEO_SCENES = get_int("MINIMAX_VIDEO_SCENES", 0)

# --- voicevox ---
VOICEVOX_URL = get("VOICEVOX_URL", "http://192.168.11.13:50021").rstrip("/")
VOICEVOX_URL_FALLBACK = get("VOICEVOX_URL_FALLBACK", "http://127.0.0.1:50021").rstrip("/")
VOICE_CHINESE_AI = get_int("VOICE_CHINESE_AI", 3)
VOICE_AMERICAN_AI = get_int("VOICE_AMERICAN_AI", 14)
# 文・句ごとに合成して連結するため継ぎ目の無音を詰める（既定 pre=0.0/post=0.1。
# VOICEVOX既定は各0.1）。詰めすぎると窮屈になるので post で最小限のポーズを残す。
VOICE_PRE_PHONEME = get_float("VOICE_PRE_PHONEME", 0.0)
VOICE_POST_PHONEME = get_float("VOICE_POST_PHONEME", 0.1)
# ナレーション全体の末尾に足す無音（秒）。最終文の post=0.1 だけでは語尾直後に音声と
# BGM が同時にブツッと止まり「末尾が途切れた」と聞こえるため、最後だけ余韻を確保する。
VOICE_TAIL_SILENCE = get_float("VOICE_TAIL_SILENCE", 0.6)

# --- 配信投稿 (issue #3): route.platforms と各 PUBLISH_* で出し分け ---
# do_upload(--no-upload で無効) が大元のスイッチ。その上で各プラットフォームを個別に有効化。
PUBLISH_DRY_RUN = get_bool("PUBLISH_DRY_RUN", False)   # 実投稿せずログのみ（安全確認用）
PUBLISH_YOUTUBE = get_bool("PUBLISH_YOUTUBE", True)    # 既存。既定ON
PUBLISH_TIKTOK = get_bool("PUBLISH_TIKTOK", False)     # 新規。資格情報を入れてON
PUBLISH_INSTAGRAM = get_bool("PUBLISH_INSTAGRAM", False)  # 後回し（公開ホスト方針未定）

# --- youtube ---
YOUTUBE_CLIENT_SECRET_FILE = get("YOUTUBE_CLIENT_SECRET_FILE", "client_secret.json")
YOUTUBE_TOKEN_FILE = get("YOUTUBE_TOKEN_FILE", "youtube_token.json")
YOUTUBE_ANALYTICS_TOKEN_FILE = get(
    "YOUTUBE_ANALYTICS_TOKEN_FILE", "youtube_analytics_token.json"
)
YOUTUBE_PRIVACY = get("YOUTUBE_PRIVACY", "unlisted")

# --- tiktok (Content Posting API) ---
# 開発者アプリ: https://developers.tiktok.com/ 。scope=video.publish。
# 審査前アプリは privacy=SELF_ONLY(非公開)のみ可。審査後に PUBLIC_TO_EVERYONE。
TIKTOK_CLIENT_KEY = get("TIKTOK_CLIENT_KEY", "")
TIKTOK_CLIENT_SECRET = get("TIKTOK_CLIENT_SECRET", "")
TIKTOK_TOKEN_FILE = get("TIKTOK_TOKEN_FILE", "tiktok_token.json")
TIKTOK_PRIVACY = get("TIKTOK_PRIVACY", "SELF_ONLY")
TIKTOK_REDIRECT_URI = get("TIKTOK_REDIRECT_URI", "http://127.0.0.1:8723/callback")

# --- instagram (Graph API・後回し) ---
# 動画は公開URLから取得される仕様。INSTAGRAM_HOST_BASE は公開ホストの基底URL（未定）。
INSTAGRAM_USER_ID = get("INSTAGRAM_USER_ID", "")
INSTAGRAM_ACCESS_TOKEN = get("INSTAGRAM_ACCESS_TOKEN", "")
INSTAGRAM_HOST_BASE = get("INSTAGRAM_HOST_BASE", "")

# --- visual density (issue #4): 画像枚数を尺連動で増やす ---
# 画像1枚あたりの目安表示秒。これが密度の実ノブ（小さいほど画が増え間延びしにくい）。
# 実枚数は ceil(尺/SECONDS_PER_IMAGE) で尺に連動する。
SECONDS_PER_IMAGE = get_float("SECONDS_PER_IMAGE", 11.0)
# 1本あたりの画像枚数の絶対上限（暴走防止のバックストップ）。素材はPexsels(無料)なので
# 旧16から引上げ、長尺(最大~600秒)でも尺連動の枚数が活きるようにする。600/11≒55 を覆う。
MAX_IMAGES = get_int("MAX_IMAGES", 60)

# --- video ---
VIDEO_WIDTH = get_int("VIDEO_WIDTH", 1080)
VIDEO_HEIGHT = get_int("VIDEO_HEIGHT", 1920)
VIDEO_FPS = get_int("VIDEO_FPS", 30)
BGM_VOLUME = get_float("BGM_VOLUME", 0.18)
# BGMダッキング(サイドチェイン)。文間ポーズで BGM(ピアノ)が膨らみ、次フレーズの語頭
# （例「1900年」の"せん"）をスペクトル的にマスクして「百年」に聞こえる事象への対策
# （E=BGM込み実音声で再現・耳で確認済）:
# (1) 音量を声優先に下げる、(2) 先読み=BGM を LOOKAHEAD_MS 遅延させ、サイドチェインの
#     検知（遅延しないナレ）が BGM の少し先を見る形にして語頭の手前で先に絞る。
# (3) release を長めに取り、フレーズ間ギャップで BGM がピークまで戻りにくくする。
# 末尾の絞りは compose の afade が別途担当。
BGM_DUCK_THRESHOLD = get_float("BGM_DUCK_THRESHOLD", 0.03)
# ratio=15: 声がある間 BGM を ~24dB 絞る（敷物として残しつつ語頭マスクは十分抑える）。
# ratio=20 は深すぎて BGM がほぼ無音化、ratio=8 は浅すぎて「せん」頭が食われる（実走A/Bで確定）。
BGM_DUCK_RATIO = get_int("BGM_DUCK_RATIO", 15)
# release=1500ms: 文末の post-phoneme(100ms)＋短ポーズ(~300ms)の合計400ms中では
# BGM がほぼ復帰せず、復帰しきるのは1s以上の長いポーズ(段落間)に限られる。
# → 短い無音中にBGMが戻って次文頭と重なり「次が被って聞こえる」事象への対策
# （release=800ms では post-phoneme 100ms 中に BGM が半分近くまで復帰していた実測あり）。
BGM_DUCK_RELEASE = get_int("BGM_DUCK_RELEASE", 1500)
# lookahead=280ms: サイドチェイン検知(遅延しないナレ)が BGM の少し先を見る＝語頭の手前で
# 先に絞る。150ms だと長めのポーズで BGM がピークに戻り切るため不十分だった。
BGM_DUCK_LOOKAHEAD_MS = get_int("BGM_DUCK_LOOKAHEAD_MS", 280)


def bgm_path() -> Path | None:
    """旧単一チャンネルAPI用。新経路は channel.bgm_path() を使う。"""
    if not BGM_DIR.exists():
        return None
    for ext in ("*.mp3", "*.ogg", "*.wav", "*.m4a", "*.flac"):
        files = sorted(BGM_DIR.glob(ext))
        if files:
            return files[0]
    return None
