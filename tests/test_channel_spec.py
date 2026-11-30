from __future__ import annotations

import json
import os
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

from doci import channel, config


class ChannelSpecTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.channels_dir = self.root / "channels"

    def _write_channel(
        self,
        channel_id: str = "sample",
        *,
        toml: str | None = None,
        voice_keys: tuple[str, ...] = ("narrator",),
    ) -> Path:
        root = self.channels_dir / channel_id
        (root / "prompts").mkdir(parents=True)
        (root / "prompts" / "persona.md").write_text("persona", encoding="utf-8")
        (root / "prompts" / "corner.md").write_text("corner", encoding="utf-8")
        voices_data = {
            key: {"voicevox_speaker": index + 1}
            for index, key in enumerate(voice_keys)
        }
        (root / "voices.json").write_text(json.dumps(voices_data), encoding="utf-8")
        content = toml or f'''\
[channel]
id = "{channel_id}"
name = "Sample"

[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
'''
        (root / "channel.toml").write_text(content, encoding="utf-8")
        return root

    def test_loads_minimal_config_with_defaults(self) -> None:
        root = self._write_channel()
        with patch.object(config, "OUTPUT", self.root / "output"):
            spec = channel.load("sample", channels_dir=self.channels_dir)
            self.assertEqual(spec.output_dir, self.root / "output" / "sample")
            self.assertEqual(
                spec.history_file,
                self.root / "output" / "sample" / "history.jsonl",
            )

        self.assertEqual(spec.id, "sample")
        self.assertEqual(spec.rotation, ["main"])
        self.assertEqual(spec.corners["main"].persona_path, root / "prompts" / "persona.md")
        self.assertEqual(spec.voices_path, root / "voices.json")
        self.assertEqual(spec.pipeline_get("max_images", 60), 60)

    def test_reference_ideology_matches_current_corners(self) -> None:
        spec = channel.load("ideology")

        self.assertEqual(spec.rotation, ["capitalism", "communism"])
        self.assertEqual(set(spec.corners), {"capitalism", "communism"})
        self.assertEqual(spec.corners["communism"].label, "共産主義ネタ")
        self.assertEqual(spec.corners["communism"].voice_key, "chinese_ai")
        self.assertEqual(
            spec.corners["communism"].persona_path.name,
            "persona_chinese.md",
        )
        self.assertEqual(spec.corners["capitalism"].label, "資本主義ネタ")
        self.assertEqual(spec.corners["capitalism"].voice_key, "american_ai")
        self.assertEqual(spec.voice_for("communism").speaker, 109)
        self.assertEqual(spec.voices_path, spec.root / "voices.json")
        self.assertEqual(spec.style.bgm.dir, spec.root / "bgm")
        self.assertEqual(spec.style.theme, "classic")
        self.assertEqual(
            spec.publish.youtube.token,
            (config.ROOT / "secrets/ideology/youtube_token.json").resolve(),
        )
        self.assertEqual(
            spec.publish.youtube.analytics_token,
            (
                config.ROOT
                / "secrets/ideology/youtube_analytics_token.json"
            ).resolve(),
        )
        self.assertEqual(spec.publish.youtube.privacy, "public")
        self.assertTrue(spec.pipeline_get("performance_feedback"))
        self.assertEqual(spec.pipeline_get("feedback_repository"), "azumag/doci")

    def test_reference_youtube_growth_matches_channel_theme(self) -> None:
        spec = channel.load("youtube-growth")

        self.assertEqual(spec.name, "YouTube攻略Ch")
        self.assertEqual(spec.rotation, ["shorts", "video", "analytics"])
        self.assertEqual(
            {corner.label for corner in spec.corners.values()},
            {"ショート攻略", "通常動画攻略", "分析・改善"},
        )
        self.assertTrue(
            all(
                corner.voice_key == "growth_advisor"
                for corner in spec.corners.values()
            )
        )
        self.assertEqual(spec.voice_for("shorts").speaker, 13)
        self.assertEqual(spec.style.bgm.dir, spec.root / "bgm")
        self.assertEqual(spec.style.theme, "tech")
        self.assertEqual(
            spec.style.chart.palette,
            ("#ff3b30", "#2563eb", "#f59e0b", "#22c55e", "#e2e8f0"),
        )
        self.assertEqual(spec.style.subtitle.box_radius, 0.0)
        self.assertEqual(spec.publish.platforms, ("youtube",))
        self.assertEqual(spec.publish.youtube.privacy, "unlisted")
        self.assertFalse(spec.publish.youtube.review.enabled)
        self.assertEqual(
            spec.publish.youtube.token,
            (config.ROOT / "secrets/youtube-growth/youtube_token.json").resolve(),
        )
        self.assertEqual(
            spec.publish.youtube.analytics_token,
            (
                config.ROOT
                / "secrets/youtube-growth/youtube_analytics_token.json"
            ).resolve(),
        )
        self.assertTrue(spec.pipeline_get("research"))
        self.assertTrue(spec.pipeline_get("factcheck"))
        self.assertTrue(spec.pipeline_get("plan"))
        self.assertTrue(spec.pipeline_get("performance_feedback"))
        self.assertTrue(spec.pipeline_get("title_pattern_check"))
        self.assertEqual(spec.pipeline_get("max_uploads_per_day"), 1)
        self.assertEqual(
            spec.pipeline_get("topic_cooldown_days", config.TOPIC_COOLDOWN_DAYS),
            30,
        )

    def test_rejects_invalid_topic_cooldown_days(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
topic_cooldown_days = -1
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "topic_cooldown_days"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_invalid_performance_feedback_switch(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
performance_feedback = "yes"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "performance_feedback"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_invalid_title_pattern_check_switch(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
title_pattern_check = "yes"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "title_pattern_check"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_invalid_research_requires_youtube_case_studies_switch(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
research_requires_youtube_case_studies = "yes"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "research_requires_youtube_case_studies"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_non_boolean_require_source_texts(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
require_source_texts = "yes"
"""
        )
        with self.assertRaisesRegex(channel.ChannelConfigError, "require_source_texts"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_soren_news_requires_source_texts(self) -> None:
        spec = channel.load("soren_news")
        self.assertIs(spec.pipeline_get("require_source_texts"), True)

    def test_loads_research_requires_youtube_case_studies_override(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
research_requires_youtube_case_studies = false
"""
        )
        spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertFalse(
            spec.pipeline_get("research_requires_youtube_case_studies")
        )

    def test_rejects_invalid_youtube_auto_playlist_switch(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_auto_playlist = "yes"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "youtube_auto_playlist"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_invalid_youtube_auto_engagement_comment_switch(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_auto_engagement_comment = "yes"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "youtube_auto_engagement_comment"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_loads_youtube_engagement_pipeline_flags(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_auto_playlist = true
youtube_auto_engagement_comment = true
"""
        )
        spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertTrue(spec.pipeline_get("youtube_auto_playlist"))
        self.assertTrue(spec.pipeline_get("youtube_auto_engagement_comment"))

    def test_rejects_unknown_youtube_engagement_comment_mode(self) -> None:
        # issue #98
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_engagement_comment_mode = "debate2"
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "youtube_engagement_comment_mode"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_non_string_youtube_engagement_comment_mode(self) -> None:
        # issue #98
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_engagement_comment_mode = true
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "youtube_engagement_comment_mode"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_loads_youtube_engagement_comment_mode(self) -> None:
        # issue #98
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
youtube_engagement_comment_mode = "closing_sentence"
"""
        )
        spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertEqual(
            spec.pipeline_get("youtube_engagement_comment_mode"), "closing_sentence"
        )

    def test_rejects_invalid_tactic_issues_switch(self) -> None:
        # issue #90
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
tactic_issues = "yes"
"""
        )
        with self.assertRaisesRegex(channel.ChannelConfigError, "tactic_issues"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_loads_tactic_issues_flag(self) -> None:
        # issue #90
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
tactic_issues = true
"""
        )
        spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertTrue(spec.pipeline_get("tactic_issues"))

    def test_tactic_issues_defaults_to_disabled(self) -> None:
        # issue #90
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
"""
        )
        spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertIsNone(spec.pipeline_get("tactic_issues"))

    def test_rejects_invalid_plan_topic_retries(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
plan_topic_retries = 0
"""
        )
        with self.assertRaisesRegex(
            channel.ChannelConfigError, "plan_topic_retries"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_removed_performance_keys_now_warn_as_unknown(self) -> None:
        """実績フィードバックの自動適用撤去に伴い、performance_eval_window_hours/
        performance_gated_publish/performance_import_from はpipelineキーとして
        認識しなくなった。存在しても読み込みを失敗させず、未知キー警告のみ出す
        （値そのものは他の未知キーと同様にdictへ素通しされる）。"""
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[pipeline]
performance_feedback = true
performance_eval_window_hours = 72
performance_gated_publish = true
performance_import_from = ["other-channel"]
"""
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with patch.object(config, "OUTPUT", self.root / "output"):
                spec = channel.load("sample", channels_dir=self.channels_dir)
        warned = "\n".join(str(item.message) for item in caught)
        self.assertIn("performance_eval_window_hours", warned)
        self.assertIn("performance_gated_publish", warned)
        self.assertIn("performance_import_from", warned)
        self.assertEqual(spec.id, "sample")

    def test_reports_missing_required_key(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
corner = "prompts/corner.md"
voice = "narrator"
''')
        with self.assertRaisesRegex(channel.ChannelConfigError, "corners.main.persona"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_reports_missing_referenced_file(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/missing.md"
corner = "prompts/corner.md"
voice = "narrator"
''')
        with self.assertRaisesRegex(channel.ChannelConfigError, "persona"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_reports_missing_voice_key(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "missing"
''')
        with self.assertRaisesRegex(channel.ChannelConfigError, "missing voices key"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_reports_rotation_mismatch(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
rotation = ["missing"]
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
''')
        with self.assertRaisesRegex(channel.ChannelConfigError, "missing corners"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_unknown_key_warns_but_loads(self) -> None:
        self._write_channel(toml='''\
future_option = true
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
''')
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertEqual(spec.id, "sample")
        self.assertTrue(any("future_option" in str(item.message) for item in caught))

    def test_loads_typed_style_settings(self) -> None:
        root = self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[style.subtitle]
font = "prompts/persona.md"
fill = "#ffeeaa"
stroke = "#112233"
box_color = "#334455"
box_alpha = 0.3
position_ratio = 0.7
[style.thumbnail]
font_family = "serif"
title_color = "#abcdef"
[style.chart]
palette = ["#111111", "#222222"]
font = "prompts/persona.md"
[style.video]
pad_color = "0x123456"
filter = "eq=saturation=0.8"
[style.bgm]
dir = "music"
volume = 0.12
rotation = "daily"
[style.credits]
template = "{voicevox_credit} / {asset_credit}"
''')

        spec = channel.load("sample", channels_dir=self.channels_dir)

        self.assertEqual(spec.style.subtitle.font, root / "prompts" / "persona.md")
        self.assertEqual(spec.style.subtitle.fill, "#ffeeaa")
        self.assertEqual(spec.style.subtitle.box_alpha, 0.3)
        self.assertEqual(spec.style.subtitle.position_ratio, 0.7)
        self.assertEqual(spec.style.thumbnail.font_family, "serif")
        self.assertEqual(spec.style.thumbnail.title_color, "#abcdef")
        self.assertEqual(spec.style.chart.palette, ("#111111", "#222222"))
        self.assertEqual(spec.style.video.pad_color, "0x123456")
        self.assertEqual(spec.style.video.filter, "eq=saturation=0.8")
        self.assertEqual(spec.style.bgm.dir, root / "music")
        self.assertEqual(spec.style.bgm.volume, 0.12)
        self.assertEqual(spec.style.bgm.rotation, "daily")
        self.assertIn("{voicevox_credit}", spec.style.credits.template)

    def test_style_theme_defaults_to_classic(self) -> None:
        self._write_channel()
        with patch.object(config, "OUTPUT", self.root / "output"):
            spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertEqual(spec.style.theme, "classic")
        self.assertEqual(spec.style.chart.theme, "classic")
        self.assertEqual(spec.style.thumbnail.theme, "classic")

    def test_loads_style_theme_tech_and_applies_theme_defaults(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[style]
theme = "tech"
"""
        )
        with patch.object(config, "OUTPUT", self.root / "output"):
            spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertEqual(spec.style.theme, "tech")
        self.assertEqual(spec.style.chart.theme, "tech")
        self.assertEqual(spec.style.thumbnail.theme, "tech")
        # 未指定キーはテーマ既定値(style_themes.THEMES["tech"])から注入される。
        self.assertEqual(
            spec.style.thumbnail.font_family,
            "'Hiragino Kaku Gothic ProN','Hiragino Sans',sans-serif",
        )
        self.assertEqual(spec.style.thumbnail.title_color, "#ffffff")
        self.assertEqual(
            spec.style.chart.palette,
            ("#ff3b30", "#2563eb", "#f59e0b", "#22c55e", "#e2e8f0"),
        )
        self.assertEqual(spec.style.video.pad_color, "0x07111f")
        self.assertEqual(spec.style.subtitle.box_radius, 0.0)

    def test_explicit_style_values_override_theme_defaults(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[style]
theme = "tech"
[style.chart]
palette = ["#000001", "#000002"]
[style.subtitle]
box_radius = 0.5
"""
        )
        with patch.object(config, "OUTPUT", self.root / "output"):
            spec = channel.load("sample", channels_dir=self.channels_dir)
        self.assertEqual(spec.style.chart.palette, ("#000001", "#000002"))
        self.assertEqual(spec.style.subtitle.box_radius, 0.5)

    def test_rejects_unknown_style_theme(self) -> None:
        self._write_channel(
            toml="""\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[style]
theme = "no-such-theme"
"""
        )
        with self.assertRaisesRegex(channel.ChannelConfigError, "style.theme"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_loads_channel_publish_accounts_with_repo_relative_paths(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish]
platforms = ["youtube", "tiktok", "instagram"]
[publish.youtube]
privacy = "private"
client_secret = "secrets/sample/client_secret.json"
token = "secrets/sample/youtube_token.json"
analytics_token = "secrets/sample/youtube_analytics_token.json"
[publish.tiktok]
token = "secrets/sample/tiktok_token.json"
privacy = "SELF_ONLY"
[publish.instagram]
user_id = "123456"
access_token_env = "IG_TOKEN_SAMPLE"
''')

        spec = channel.load("sample", channels_dir=self.channels_dir)

        self.assertEqual(spec.publish.platforms, ("youtube", "tiktok", "instagram"))
        self.assertEqual(spec.publish.youtube.privacy, "private")
        self.assertEqual(
            spec.publish.youtube.client_secret,
            (config.ROOT / "secrets/sample/client_secret.json").resolve(),
        )
        self.assertEqual(
            spec.publish.youtube.token,
            (config.ROOT / "secrets/sample/youtube_token.json").resolve(),
        )
        self.assertEqual(
            spec.publish.youtube.analytics_token,
            (
                config.ROOT / "secrets/sample/youtube_analytics_token.json"
            ).resolve(),
        )
        self.assertEqual(
            spec.publish.tiktok.token,
            (config.ROOT / "secrets/sample/tiktok_token.json").resolve(),
        )
        self.assertEqual(spec.publish.instagram.user_id, "123456")
        self.assertEqual(spec.publish.instagram.access_token_env, "IG_TOKEN_SAMPLE")

    def test_publish_defaults_preserve_global_settings(self) -> None:
        self._write_channel()

        spec = channel.load("sample", channels_dir=self.channels_dir)

        self.assertEqual(spec.publish.platforms, ("youtube", "tiktok", "instagram"))
        self.assertEqual(spec.publish.youtube.privacy, config.YOUTUBE_PRIVACY)
        self.assertEqual(
            spec.publish.youtube.token,
            (config.ROOT / config.YOUTUBE_TOKEN_FILE).resolve(),
        )
        self.assertEqual(
            spec.publish.youtube.analytics_token,
            (config.ROOT / config.YOUTUBE_ANALYTICS_TOKEN_FILE).resolve(),
        )

    def test_rejects_shared_publish_and_analytics_token_path(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish.youtube]
token = "secrets/sample/youtube_token.json"
analytics_token = "secrets/sample/youtube_token.json"
''')

        with self.assertRaisesRegex(
            channel.ChannelConfigError, "analytics_token must differ"
        ):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_rejects_secret_value_in_instagram_env_name(self) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish.instagram]
access_token_env = "EAAB token value"
''')

        with self.assertRaisesRegex(channel.ChannelConfigError, "environment variable name"):
            channel.load("sample", channels_dir=self.channels_dir)

    def test_review_defaults_to_unlisted_independent_of_global_privacy(
        self,
    ) -> None:
        self._write_channel(toml='''\
[channel]
id = "sample"
name = "Sample"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish.youtube.review]
enabled = true
''')

        with patch.object(config, "YOUTUBE_PRIVACY", "private"):
            spec = channel.load("sample", channels_dir=self.channels_dir)

        self.assertEqual(spec.publish.youtube.privacy, "unlisted")

    def test_ideology_uses_legacy_youtube_files_until_migrated(self) -> None:
        self._write_channel(
            "ideology",
            toml='''\
[channel]
id = "ideology"
name = "Ideology"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish]
platforms = ["youtube"]
[publish.youtube]
client_secret = "secrets/ideology/client_secret.json"
token = "secrets/ideology/youtube_token.json"
''',
        )
        legacy_secret = self.root / "client_secret.json"
        legacy_token = self.root / "youtube_token.json"
        legacy_secret.write_text("{}", encoding="utf-8")
        legacy_token.write_text("{}", encoding="utf-8")

        with (
            patch.object(config, "ROOT", self.root),
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("always")
            spec = channel.load("ideology", channels_dir=self.channels_dir)

        self.assertEqual(spec.publish.youtube.client_secret, legacy_secret)
        self.assertEqual(spec.publish.youtube.token, legacy_token)
        self.assertEqual(
            spec.publish.youtube.analytics_token,
            (self.root / config.YOUTUBE_ANALYTICS_TOKEN_FILE).resolve(),
        )
        self.assertTrue(any("migrate_channels.py" in str(item.message) for item in caught))

    def test_rejects_analytics_token_matching_legacy_publish_fallback(self) -> None:
        self._write_channel(
            "ideology",
            toml='''\
[channel]
id = "ideology"
name = "Ideology"
[corners.main]
label = "Main"
persona = "prompts/persona.md"
corner = "prompts/corner.md"
voice = "narrator"
[publish.youtube]
token = "secrets/ideology/youtube_token.json"
analytics_token = "youtube_token.json"
''',
        )
        legacy_token = self.root / "youtube_token.json"
        legacy_token.write_text("{}", encoding="utf-8")

        with (
            patch.object(config, "ROOT", self.root),
            warnings.catch_warnings(),
            self.assertRaisesRegex(
                channel.ChannelConfigError, "analytics_token must differ"
            ),
        ):
            warnings.simplefilter("ignore")
            channel.load("ideology", channels_dir=self.channels_dir)

    def test_discover_and_default_channel(self) -> None:
        self.assertEqual(channel.discover(channels_dir=self.channels_dir), [])
        with self.assertRaisesRegex(channel.ChannelConfigError, "no channels"):
            channel.default_channel(channels_dir=self.channels_dir)
        with patch.dict(os.environ, {"DOCI_CHANNEL": "configured"}):
            self.assertEqual(
                channel.default_channel(channels_dir=self.channels_dir), "configured"
            )

        self._write_channel("one")
        self.assertEqual(channel.discover(channels_dir=self.channels_dir), ["one"])
        self.assertEqual(channel.default_channel(channels_dir=self.channels_dir), "one")

        self._write_channel("two")
        with self.assertRaisesRegex(channel.ChannelConfigError, "multiple channels"):
            channel.default_channel(channels_dir=self.channels_dir)
        with patch.dict(os.environ, {"DOCI_CHANNEL": "two"}):
            self.assertEqual(channel.default_channel(channels_dir=self.channels_dir), "two")

    def test_discover_excludes_disabled_channel_but_load_still_works(self) -> None:
        self._write_channel("active")
        stopped = self._write_channel("stopped")
        (stopped / ".disabled").write_text("", encoding="utf-8")

        self.assertEqual(channel.discover(channels_dir=self.channels_dir), ["active"])
        self.assertTrue(channel.is_disabled("stopped", channels_dir=self.channels_dir))
        self.assertFalse(channel.is_disabled("active", channels_dir=self.channels_dir))
        # 明示指定の障害復旧経路は停止中でも従来どおり動く。
        self.assertEqual(
            channel.load("stopped", channels_dir=self.channels_dir).id, "stopped"
        )
        self.assertEqual(
            channel.default_channel(channels_dir=self.channels_dir), "active"
        )

    def test_discover_empty_when_all_channels_disabled(self) -> None:
        for channel_id in ("one", "two"):
            root = self._write_channel(channel_id)
            (root / ".disabled").write_text("", encoding="utf-8")

        self.assertEqual(channel.discover(channels_dir=self.channels_dir), [])
        with self.assertRaisesRegex(channel.ChannelConfigError, "no channels"):
            channel.default_channel(channels_dir=self.channels_dir)


if __name__ == "__main__":
    unittest.main()
