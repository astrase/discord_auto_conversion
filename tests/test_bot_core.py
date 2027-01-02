import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

import bot_core
from bot_core import (
    DedupStore, classify_media_paths, extract_x_urls, file_size_bytes,
    extract_media_urls, format_post_metadata, mb_to_bytes, normalize_cookie_browser,
    normalize_cookie_browsers, normalize_x_url, normalize_pixiv_url, normalize_media_url,
    normalize_fantia_url, normalize_fanbox_url, is_fantia_url, is_fanbox_url,
    normalize_display_settings, resolve_display_settings, should_ignore_bot_message,
    message_text_for_url_detection, looks_like_auth_error,
    browser_cookie_lock_guidance, chunk_attachments, natural_sort_key,
    sidecar_is_cover_image, normalize_sync_mappings, build_sync_channel_pairs,
    sync_target_channel_ids, is_sync_target_channel, decide_sync_action,
    resolve_held_sync_action, can_read_source_channel,
    partition_channel_pairs_by_readable, redact_sensitive_text,
    is_placeholder_token,
)


class UrlValidationTests(unittest.TestCase):
    def test_standard_x_and_twitter_urls(self):
        self.assertEqual(
            normalize_x_url("https://x.com/example/status/123456"),
            ("https://x.com/example/status/123456", "123456"),
        )
        self.assertEqual(
            normalize_x_url("https://twitter.com/example/status/123456?s=20"),
            ("https://x.com/example/status/123456", "123456"),
        )

    def test_fixup_and_fxembed_aliases_normalize_to_x(self):
        supported = [
            "https://fixupx.com/example/status/123456",
            "https://xfixup.com/example/status/123456",
            "https://fxtwitter.com/example/status/123456",
            "https://twittpr.com/example/status/123456",
        ]
        for url in supported:
            with self.subTest(url=url):
                self.assertEqual(
                    normalize_x_url(url),
                    ("https://x.com/example/status/123456", "123456"),
                )

    def test_direct_space_link_is_supported_and_has_distinct_dedup_key(self):
        self.assertEqual(
            normalize_x_url("https://x.com/i/spaces/1jMKgLQqDLAxL"),
            ("https://x.com/i/spaces/1jMKgLQqDLAxL", "space_1jMKgLQqDLAxL"),
        )
        self.assertEqual(
            extract_x_urls("音声 https://twitter.com/i/spaces/1jMKgLQqDLAxL?s=20"),
            [("https://x.com/i/spaces/1jMKgLQqDLAxL", "space_1jMKgLQqDLAxL")],
        )

    def test_fixup_link_is_extracted_from_text_and_deduplicated(self):
        self.assertEqual(
            extract_x_urls(
                "見て https://fixupx.com/alice/status/123456 "
                "https://x.com/alice/status/123456"
            ),
            [("https://x.com/alice/status/123456", "123456")],
        )

    def test_text_and_punctuation(self):
        text = "見てください！ https://x.com/alice/status/123456。 https://twitter.com/bob/status/789012)"
        self.assertEqual(
            extract_x_urls(text),
            [
                ("https://x.com/alice/status/123456", "123456"),
                ("https://x.com/bob/status/789012", "789012"),
            ],
        )

    def test_duplicate_same_status_url_is_removed(self):
        text = "https://x.com/alice/status/123456 https://twitter.com/bob/status/123456?s=10"
        self.assertEqual(len(extract_x_urls(text)), 1)

    def test_rejects_other_hosts_and_deceptive_hosts(self):
        self.assertIsNone(normalize_x_url("https://example.com/alice/status/123456"))
        self.assertIsNone(normalize_x_url("https://x.com.example.org/alice/status/123456"))
        self.assertIsNone(normalize_x_url("https://x.com@evil.example/alice/status/123456"))
        self.assertIsNone(normalize_x_url("https://fixupx.com.evil.example/alice/status/123456"))

    def test_rejects_http_and_invalid_paths(self):
        self.assertIsNone(normalize_x_url("http://x.com/alice/status/123456"))
        self.assertIsNone(normalize_x_url("https://x.com/alice/status/not-a-number"))
        self.assertIsNone(normalize_x_url("https://x.com/alice/123456"))
        self.assertIsNone(normalize_x_url("https://x.com/alice/status/123456/anything/with-invalid-id"))

    def test_rejects_credentials_and_ports(self):
        self.assertIsNone(normalize_x_url("https://alice:secret@x.com/alice/status/123456"))
        self.assertIsNone(normalize_x_url("https://x.com:443/alice/status/123456"))


class PixivUrlTests(unittest.TestCase):
    def test_artwork_url_and_locale_prefix(self):
        expected = ("https://www.pixiv.net/artworks/12345678", "pixiv_artwork_12345678")
        self.assertEqual(normalize_pixiv_url("https://www.pixiv.net/artworks/12345678"), expected)
        self.assertEqual(normalize_pixiv_url("https://www.pixiv.net/en/artworks/12345678?utm_source=discord"), expected)

    def test_legacy_illustration_url(self):
        self.assertEqual(
            normalize_pixiv_url("https://www.pixiv.net/member_illust.php?mode=medium&illust_id=987654"),
            ("https://www.pixiv.net/artworks/987654", "pixiv_artwork_987654"),
        )

    def test_novel_links_are_normalized_as_distinct_media_keys(self):
        self.assertEqual(
            normalize_pixiv_url("https://www.pixiv.net/novel/show.php?id=7654321"),
            ("https://www.pixiv.net/novel/show.php?id=7654321", "pixiv_novel_7654321"),
        )
        self.assertEqual(
            normalize_pixiv_url("https://www.pixiv.net/novel/7654321"),
            ("https://www.pixiv.net/novel/show.php?id=7654321", "pixiv_novel_7654321"),
        )

    def test_pixiv_urls_reject_deceptive_and_bulk_urls(self):
        self.assertIsNone(normalize_pixiv_url("https://pixiv.net.example.com/artworks/123"))
        self.assertIsNone(normalize_pixiv_url("https://www.pixiv.net:443/artworks/123"))
        self.assertIsNone(normalize_pixiv_url("http://www.pixiv.net/artworks/123"))
        self.assertIsNone(normalize_pixiv_url("https://www.pixiv.net/users/123/artworks"))
        self.assertIsNone(normalize_pixiv_url("https://www.pixiv.net/artworks/not-a-number"))

    def test_extraction_mixes_x_and_pixiv_and_deduplicates(self):
        self.assertEqual(
            extract_media_urls(
                "X https://x.com/a/status/12345 Pixiv https://www.pixiv.net/artworks/12345678 "
                "same https://pixiv.net/en/artworks/12345678"
            ),
            [
                ("https://x.com/a/status/12345", "12345"),
                ("https://www.pixiv.net/artworks/12345678", "pixiv_artwork_12345678"),
            ],
        )


class FantiaUrlTests(unittest.TestCase):
    def test_post_url_and_query_string(self):
        expected = ("https://fantia.jp/posts/1234567", "fantia_1234567")
        self.assertEqual(normalize_fantia_url("https://fantia.jp/posts/1234567"), expected)
        self.assertEqual(normalize_fantia_url("https://www.fantia.jp/posts/1234567?utm_source=discord"), expected)

    def test_fanclub_post_url_canonicalizes_to_post_url(self):
        self.assertEqual(
            normalize_fantia_url("https://fantia.jp/fanclubs/54321/posts/1234567"),
            ("https://fantia.jp/posts/1234567", "fantia_1234567"),
        )

    def test_fantia_urls_reject_deceptive_and_bulk_urls(self):
        self.assertIsNone(normalize_fantia_url("https://fantia.jp.example.com/posts/123"))
        self.assertIsNone(normalize_fantia_url("https://fantia.jp:443/posts/123"))
        self.assertIsNone(normalize_fantia_url("http://fantia.jp/posts/123"))
        self.assertIsNone(normalize_fantia_url("https://fantia.jp/fanclubs/54321"))
        self.assertIsNone(normalize_fantia_url("https://fantia.jp/posts/not-a-number"))
        self.assertIsNone(normalize_fantia_url("https://user:secret@fantia.jp/posts/123"))

    def test_is_fantia_url(self):
        self.assertTrue(is_fantia_url("https://fantia.jp/posts/1234567"))
        self.assertFalse(is_fantia_url("https://fantia.jp.example.com/posts/1234567"))


class FanboxUrlTests(unittest.TestCase):
    def test_creator_subdomain_post_url(self):
        self.assertEqual(
            normalize_fanbox_url("https://example-creator.fanbox.cc/posts/1234567"),
            ("https://www.fanbox.cc/@example-creator/posts/1234567", "fanbox_example-creator_1234567"),
        )

    def test_www_at_creator_post_url_and_query_string(self):
        expected = ("https://www.fanbox.cc/@example/posts/1234567", "fanbox_example_1234567")
        self.assertEqual(normalize_fanbox_url("https://www.fanbox.cc/@example/posts/1234567"), expected)
        self.assertEqual(normalize_fanbox_url("https://fanbox.cc/@Example/posts/1234567?utm_source=discord"), expected)
        self.assertEqual(normalize_fanbox_url("https://example.fanbox.cc/posts/1234567"), expected)

    def test_fanbox_urls_reject_deceptive_and_bulk_urls(self):
        self.assertIsNone(normalize_fanbox_url("https://example.fanbox.cc.example.com/posts/123"))
        self.assertIsNone(normalize_fanbox_url("https://example.fanbox.cc:443/posts/123"))
        self.assertIsNone(normalize_fanbox_url("http://example.fanbox.cc/posts/123"))
        self.assertIsNone(normalize_fanbox_url("https://example.fanbox.cc/"))
        self.assertIsNone(normalize_fanbox_url("https://www.fanbox.cc/@example"))
        self.assertIsNone(normalize_fanbox_url("https://www.fanbox.cc/posts/1234567"))
        self.assertIsNone(normalize_fanbox_url("https://api.fanbox.cc/posts/1234567"))
        self.assertIsNone(normalize_fanbox_url("https://example.fanbox.cc/posts/not-a-number"))

    def test_is_fanbox_url(self):
        self.assertTrue(is_fanbox_url("https://www.fanbox.cc/@example/posts/1234567"))
        self.assertTrue(is_fanbox_url("https://example.fanbox.cc/posts/1234567"))
        self.assertFalse(is_fanbox_url("https://fanbox.cc.example.com/@example/posts/1234567"))

    def test_extraction_mixes_fantia_and_fanbox_and_deduplicates(self):
        self.assertEqual(
            extract_media_urls(
                "Fantia https://fantia.jp/posts/1111111 same https://fantia.jp/fanclubs/222/posts/1111111 "
                "FANBOX https://example.fanbox.cc/posts/3333333 same https://www.fanbox.cc/@example/posts/3333333"
            ),
            [
                ("https://fantia.jp/posts/1111111", "fantia_1111111"),
                ("https://www.fanbox.cc/@example/posts/3333333", "fanbox_example_3333333"),
            ],
        )


class WebhookEmbedExtractionTests(unittest.TestCase):
    def test_extracts_supported_links_from_webhook_content_and_embeds(self):
        message = SimpleNamespace(
            content="Webhook message with https://x.com/alice/status/12345",
            embeds=[
                SimpleNamespace(
                    url="https://www.pixiv.net/artworks/987654",
                    title="Pixiv artwork",
                    description="See https://x.com/bob/status/789012",
                    author=SimpleNamespace(url=None, name="Source"),
                    footer=SimpleNamespace(text="extra https://pixiv.net/artworks/543210"),
                    image=SimpleNamespace(url="https://cdn.example.com/image.jpg"),
                    thumbnail=None,
                    video=None,
                    provider=None,
                    fields=[SimpleNamespace(name="link", value="https://www.pixiv.net/novel/show.php?id=7654321")],
                )
            ],
        )
        found = extract_media_urls(message_text_for_url_detection(message))
        self.assertEqual(
            found,
            [
                ("https://x.com/alice/status/12345", "12345"),
                ("https://www.pixiv.net/artworks/987654", "pixiv_artwork_987654"),
                ("https://x.com/bob/status/789012", "789012"),
                ("https://www.pixiv.net/artworks/543210", "pixiv_artwork_543210"),
                ("https://www.pixiv.net/novel/show.php?id=7654321", "pixiv_novel_7654321"),
            ],
        )


class WebhookMessagePolicyTests(unittest.TestCase):
    def test_webhook_messages_are_allowed_even_if_author_is_bot(self):
        self.assertFalse(should_ignore_bot_message(author_is_bot=True, is_webhook_message=True))

    def test_ordinary_bot_messages_and_own_messages_are_ignored(self):
        self.assertTrue(should_ignore_bot_message(author_is_bot=True, is_webhook_message=False))
        self.assertTrue(should_ignore_bot_message(author_is_bot=False, is_webhook_message=True, is_own_message=True))
        self.assertFalse(should_ignore_bot_message(author_is_bot=False, is_webhook_message=False))


class AuthFallbackTests(unittest.TestCase):
    def test_no_video_found_message_can_trigger_browser_fallback(self):
        self.assertTrue(looks_like_auth_error(RuntimeError("No video could be found in this tweet")))

    def test_known_auth_errors_trigger_browser_fallback(self):
        for message in ("Sign in to confirm your age", "age-restricted", "failed to decrypt"):
            with self.subTest(message=message):
                self.assertTrue(looks_like_auth_error(RuntimeError(message)))

    def test_unrelated_errors_do_not_trigger_browser_fallback(self):
        self.assertFalse(looks_like_auth_error(RuntimeError("HTTP Error 404: Not Found")))


class BrowserCookieLockGuidanceTests(unittest.TestCase):
    def test_chromium_cookie_copy_error_returns_actionable_guidance(self):
        guidance = browser_cookie_lock_guidance(
            "ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271"
        )
        self.assertIn("Brave/Chrome", guidance)
        self.assertIn("brave.exe", guidance)

    def test_unrelated_error_does_not_return_cookie_lock_guidance(self):
        self.assertEqual(browser_cookie_lock_guidance("HTTP Error 404: Not Found"), "")


class CookieBrowserConfigTests(unittest.TestCase):
    def test_blank_cookie_browser_disables_browser_cookies(self):
        self.assertEqual(normalize_cookie_browser(""), "")
        self.assertEqual(normalize_cookie_browser(None), "")

    def test_supported_browser_is_normalized(self):
        self.assertEqual(normalize_cookie_browser(" Edge "), "edge")
        self.assertEqual(normalize_cookie_browser("CHROME"), "chrome")

    def test_arbitrary_cookie_browser_values_are_rejected(self):
        with self.assertRaises(ValueError):
            normalize_cookie_browser("edge & whoami")

    def test_multiple_cookie_browsers_keep_order_and_remove_duplicates(self):
        self.assertEqual(normalize_cookie_browsers([" Firefox ", "BRAVE", "firefox"]), ["firefox", "brave"])

    def test_cookie_browser_list_can_be_disabled(self):
        self.assertEqual(normalize_cookie_browsers([]), [])
        self.assertEqual(normalize_cookie_browsers(""), [])

    def test_invalid_cookie_browser_in_list_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_cookie_browsers(["firefox", "edge & whoami"])



class DedupStoreTests(unittest.TestCase):
    def test_claims_once_until_failed_or_success(self):
        with tempfile.TemporaryDirectory() as root:
            store = DedupStore(Path(root) / "state.sqlite3")
            self.assertTrue(store.claim("123456", "10"))
            self.assertFalse(store.claim("123456", "11"))  # active job duplicate
            store.set_status("123456", "failed", "temporary error")
            self.assertTrue(store.claim("123456", "11"))  # failed may retry
            store.set_status("123456", "success")
            self.assertFalse(store.claim("123456", "12"))  # success deduplicated
            self.assertTrue(store.claim("123456", "12", deduplicate_success=False))
            store.close()

    def test_incomplete_previous_run_can_be_retried(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "state.sqlite3"
            store = DedupStore(path)
            self.assertTrue(store.claim("654321", "1"))
            store.close()
            store = DedupStore(path)
            self.assertEqual(store.status_for("654321"), "failed")
            self.assertTrue(store.claim("654321", "2"))
            store.close()


class FileSizeTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(mb_to_bytes(1), 1024 * 1024)
        with tempfile.TemporaryDirectory() as root:
            sample = Path(root) / "sample.bin"
            sample.write_bytes(b"abc")
            self.assertEqual(file_size_bytes(sample), 3)


class MetadataFormattingTests(unittest.TestCase):
    def test_formats_author_post_text_and_original_link_without_profile_or_date(self):
        text = format_post_metadata(
            {
                "uploader": "Example User",
                "uploader_id": "example_user",
                "description": "新しい動画です！\n見てください。",
            },
            "https://x.com/example_user/status/12345",
        )
        self.assertIn("Example User", text)
        self.assertIn("@example_user", text)
        self.assertIn("新しい動画です！", text)
        self.assertNotIn("プロフィール", text)
        self.assertNotIn("投稿日", text)
        self.assertNotIn("2026-10-22", text)
        self.assertIn("https://x.com/example_user/status/12345", text)
        self.assertLessEqual(len(text), 1850)

    def test_uses_title_when_description_is_missing(self):
        text = format_post_metadata(
            {"title": "投稿タイトル", "uploader": "Example"},
            "https://x.com/example/status/12345",
        )
        self.assertIn("投稿タイトル", text)
        self.assertIn("投稿者:", text)

    def test_long_post_text_is_truncated_to_message_limit(self):
        text = format_post_metadata(
            {"description": "あ" * 10000, "uploader": "A"},
            "https://x.com/example/status/12345",
            max_chars=800,
        )
        self.assertLessEqual(len(text), 800)
        self.assertIn("…", text)
        self.assertIn("ソース", text)


class PerChannelDisplaySettingsTests(unittest.TestCase):
    def test_default_display_preserves_existing_fields(self):
        settings = resolve_display_settings({}, 123)
        self.assertTrue(settings["show_author_name"])
        self.assertTrue(settings["show_account_name"])
        self.assertTrue(settings["show_post_text"])
        self.assertTrue(settings["show_original_link"])
        self.assertEqual(settings["heading"], "X投稿情報")

    def test_channel_overrides_are_isolated_and_inherit_defaults(self):
        raw = {
            "default": {"show_author_name": True, "show_post_text": True},
            "channels": {
                "123": {"show_author_name": False, "show_original_link": False},
                "456": {"heading": "動画保管"},
            },
        }
        first = resolve_display_settings(raw, 123)
        second = resolve_display_settings(raw, 456)
        self.assertFalse(first["show_author_name"])
        self.assertFalse(first["show_original_link"])
        self.assertTrue(first["show_account_name"])
        self.assertTrue(second["show_author_name"])
        self.assertEqual(second["heading"], "動画保管")
        self.assertEqual(resolve_display_settings(raw, 789)["heading"], "X投稿情報")

    def test_named_groups_can_be_shared_by_multiple_channels(self):
        raw = {
            "default": {
                "show_author_name": True,
                "show_account_name": True,
                "show_post_text": True,
                "show_original_link": True,
                "heading": "共通",
            },
            "groups": {
                "archive": {"heading": "動画アーカイブ", "show_post_text": True},
                "links_only": {
                    "show_author_name": False,
                    "show_account_name": False,
                    "show_post_text": False,
                    "show_original_link": True,
                    "heading": "リンク一覧",
                },
            },
            "channels": {
                "123": "archive",
                "456": "archive",
                "789": "links_only",
            },
        }
        first = resolve_display_settings(raw, 123)
        second = resolve_display_settings(raw, 456)
        links = resolve_display_settings(raw, 789)
        self.assertEqual(first, second)
        self.assertEqual(first["heading"], "動画アーカイブ")
        self.assertTrue(first["show_post_text"])
        self.assertEqual(links["heading"], "リンク一覧")
        self.assertFalse(links["show_author_name"])
        self.assertFalse(links["show_post_text"])
        self.assertTrue(links["show_original_link"])

    def test_channel_can_reference_group_and_override_one_setting(self):
        raw = {
            "default": {"heading": "既定", "show_post_text": True},
            "groups": {"links": {"heading": "リンク", "show_post_text": False}},
            "channels": {"123": {"group": "links", "show_post_text": True}},
        }
        resolved = resolve_display_settings(raw, 123)
        self.assertEqual(resolved["heading"], "リンク")
        self.assertTrue(resolved["show_post_text"])
        self.assertTrue(resolved["show_original_link"])

    def test_unknown_group_reference_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_display_settings({"channels": {"123": "missing_group"}})
        with self.assertRaises(ValueError):
            normalize_display_settings({"groups": {"known": {}}, "channels": {"123": {"group": "missing"}}})

    def test_formatter_hides_selected_fields_only_for_that_profile(self):
        metadata = {
            "uploader": "Example User",
            "uploader_id": "example_user",
            "description": "投稿本文です",
        }
        all_fields = format_post_metadata(metadata, "https://x.com/example/status/123", settings={})
        compact = format_post_metadata(
            metadata,
            "https://x.com/example/status/123",
            settings={
                "show_author_name": False,
                "show_account_name": False,
                "show_post_text": False,
                "show_original_link": True,
                "heading": "リンク保管",
            },
        )
        self.assertIn("Example User", all_fields)
        self.assertIn("投稿本文です", all_fields)
        self.assertIn("@example_user", all_fields)
        self.assertNotIn("Example User", compact)
        self.assertNotIn("投稿本文です", compact)
        self.assertNotIn("@example_user", compact)
        self.assertIn("リンク保管", compact)
        self.assertIn("ソース", compact)

    def test_empty_heading_and_all_hidden_fields_produce_empty_content(self):
        result = format_post_metadata(
            {"uploader": "A", "uploader_id": "a", "description": "text"},
            "https://x.com/a/status/123",
            settings={
                "show_author_name": False,
                "show_account_name": False,
                "show_post_text": False,
                "show_original_link": False,
                "heading": "",
            },
        )
        self.assertEqual(result, "")

    def test_bad_settings_fail_validation(self):
        with self.assertRaises(ValueError):
            normalize_display_settings({"channels": {"not-an-id": {"show_post_text": False}}})
        with self.assertRaises(ValueError):
            normalize_display_settings({"default": {"show_post_text": "false"}})
        with self.assertRaises(ValueError):
            normalize_display_settings({"default": {"unexpected": True}})


class MediaTypeTests(unittest.TestCase):
    def test_classifies_common_video_audio_image_files(self):
        self.assertEqual(classify_media_paths([Path("tweet.mp4")]), "video")
        self.assertEqual(classify_media_paths([Path("space.m4a")]), "audio")
        self.assertEqual(classify_media_paths([Path("image_1.jpg"), Path("image_2.png")]), "image")

    def test_video_takes_precedence_over_intermediate_audio(self):
        self.assertEqual(classify_media_paths([Path("tweet.mp4"), Path("tweet.f140.m4a")]), "video")

    def test_rejects_unknown_file_types(self):
        with self.assertRaises(ValueError):
            classify_media_paths([Path("unknown.json")])


class ChunkAttachmentsTests(unittest.TestCase):
    def test_empty_and_small_sets_stay_in_one_message(self):
        self.assertEqual(chunk_attachments([]), [])
        self.assertEqual(chunk_attachments([1]), [[1]])
        self.assertEqual(chunk_attachments(list(range(10))), [list(range(10))])

    def test_eleven_files_split_into_ten_and_one(self):
        self.assertEqual(
            chunk_attachments(list(range(11))),
            [list(range(10)), [10]],
        )

    def test_twenty_five_files_split_in_order(self):
        chunks = chunk_attachments(list(range(25)))
        self.assertEqual([len(chunk) for chunk in chunks], [10, 10, 5])
        self.assertEqual([item for chunk in chunks for item in chunk], list(range(25)))

    def test_natural_sort_orders_unpadded_page_numbers(self):
        names = [f"12345_{num}.jpg" for num in (1, 10, 11, 2, 20, 3)]
        self.assertEqual(
            sorted(names, key=natural_sort_key),
            [f"12345_{num}.jpg" for num in (1, 2, 3, 10, 11, 20)],
        )

    def test_sidecar_cover_detection(self):
        self.assertTrue(sidecar_is_cover_image({"isCoverImage": True}))
        self.assertTrue(sidecar_is_cover_image({"content_category": "thumb"}))
        self.assertFalse(sidecar_is_cover_image({"isCoverImage": False}))
        self.assertFalse(sidecar_is_cover_image({"content_category": "photo"}))
        self.assertFalse(sidecar_is_cover_image(None))
        self.assertFalse(sidecar_is_cover_image("thumb"))

    def test_custom_size_and_invalid_size(self):
        self.assertEqual(chunk_attachments([1, 2, 3], size=2), [[1, 2], [3]])
        with self.assertRaises(ValueError):
            chunk_attachments([1], size=0)


class SyncMappingTests(unittest.TestCase):
    CANONICAL = [{
        "source_guild_id": 111,
        "target_guild_id": 222,
        "channels": {"1001": 2001, "1002": 2002},
    }]

    def test_canonical_form_round_trips(self):
        self.assertEqual(normalize_sync_mappings(self.CANONICAL), self.CANONICAL)

    def test_legacy_key_names_and_pair_lists(self):
        legacy = [{
            "source_server_id": "111",
            "target_server_id": 222,
            "channel_pairs": [[1001, 2001], {"source_channel_id": 1002, "target_channel_id": 2002}],
        }]
        self.assertEqual(normalize_sync_mappings(legacy), self.CANONICAL)

    def test_dict_keyed_by_source_guild(self):
        legacy = {"111": {"target_guild_id": 222, "channels": {"1001": 2001}}}
        self.assertEqual(normalize_sync_mappings(legacy), [{
            "source_guild_id": 111, "target_guild_id": 222, "channels": {"1001": 2001},
        }])

    def test_unknown_and_invalid_values_are_dropped_not_raised(self):
        for value in (None, "sync", 42, [None, {"foo": 1}], {"x": "y"}):
            with self.subTest(value=value):
                self.assertEqual(normalize_sync_mappings(value), [])
        self.assertEqual(normalize_sync_mappings([{
            "source_guild_id": 111, "target_guild_id": 111,
            "channels": {"1001": 2001},
        }]), [])  # same guild
        self.assertEqual(normalize_sync_mappings([{
            "source_guild_id": 111, "target_guild_id": 222,
            "channels": {"1001": 1001, "bad": 2002, "1003": -1},
        }]), [])  # no valid channel pair left

    def test_duplicate_guild_pairs_merge(self):
        merged = normalize_sync_mappings([
            {"source_guild_id": 111, "target_guild_id": 222, "channels": {"1001": 2001}},
            {"source_guild_id": 111, "target_guild_id": 222, "channels": {"1002": 2002}},
        ])
        self.assertEqual(merged, self.CANONICAL)

    def test_build_pairs_by_category_and_name(self):
        source = [
            {"id": 1001, "name": "general", "category": "chat", "position": 0, "category_position": 0},
            {"id": 1002, "name": "media", "category": "chat", "position": 1, "category_position": 0},
            {"id": 1003, "name": "media", "category": "archive", "position": 0, "category_position": 1},
        ]
        target = [
            {"id": 2002, "name": "Media", "category": "Chat", "position": 1, "category_position": 0},
            {"id": 2001, "name": "general", "category": "chat", "position": 0, "category_position": 0},
            {"id": 2003, "name": "extra", "category": "", "position": 2, "category_position": -1},
        ]
        channels, unmatched = build_sync_channel_pairs(source, target)
        self.assertEqual(channels, {"1001": 2001, "1002": 2002})
        self.assertEqual(unmatched, ["extra"])

    def test_build_pairs_duplicate_names_pair_in_position_order(self):
        source = [
            {"id": 1002, "name": "log", "category": "", "position": 1, "category_position": -1},
            {"id": 1001, "name": "log", "category": "", "position": 0, "category_position": -1},
        ]
        target = [
            {"id": 2001, "name": "log", "category": "", "position": 0, "category_position": -1},
            {"id": 2002, "name": "log", "category": "", "position": 1, "category_position": -1},
        ]
        channels, unmatched = build_sync_channel_pairs(source, target)
        self.assertEqual(channels, {"1001": 2001, "1002": 2002})
        self.assertEqual(unmatched, [])

    def test_target_lookup_and_loop_prevention(self):
        mappings = normalize_sync_mappings(self.CANONICAL)
        self.assertEqual(sync_target_channel_ids(mappings, 111, 1001), [2001])
        self.assertEqual(sync_target_channel_ids(mappings, 111, 9999), [])
        self.assertEqual(sync_target_channel_ids(mappings, 222, 2001), [])
        self.assertEqual(sync_target_channel_ids(mappings, None, 1001), [])
        self.assertTrue(is_sync_target_channel(mappings, 222, 2001))
        self.assertFalse(is_sync_target_channel(mappings, 111, 1001))
        self.assertFalse(is_sync_target_channel(mappings, 222, 9999))


class SyncDecisionTests(unittest.TestCase):
    def decide(self, **overrides):
        kwargs = {
            "has_sync_targets": True,
            "in_sync_target_channel": False,
            "is_own_message": False,
            "is_system_message": False,
            "conversion_will_run": False,
        }
        kwargs.update(overrides)
        return decide_sync_action(**kwargs)

    def test_plain_message_forwards(self):
        self.assertEqual(self.decide(), "forward")

    def test_no_mapping_or_target_channel_ignores(self):
        self.assertEqual(self.decide(has_sync_targets=False), "ignore")
        self.assertEqual(self.decide(in_sync_target_channel=True), "ignore")

    def test_own_and_system_messages_never_sync(self):
        self.assertEqual(self.decide(is_own_message=True), "ignore")
        self.assertEqual(self.decide(is_own_message=True, conversion_will_run=True), "ignore")
        self.assertEqual(self.decide(is_system_message=True), "ignore")

    def test_monitored_link_message_is_held_for_conversion(self):
        self.assertEqual(self.decide(conversion_will_run=True), "hold")

    def test_resolve_held_all_success_syncs_converted_only(self):
        self.assertEqual(
            resolve_held_sync_action(expected=2, queued=2, successes=2, converted_count=3),
            "converted_only",
        )

    def test_resolve_held_failure_keeps_original_link(self):
        self.assertEqual(
            resolve_held_sync_action(expected=2, queued=2, successes=1, converted_count=1),
            "original_and_converted",
        )
        self.assertEqual(
            resolve_held_sync_action(expected=1, queued=1, successes=0, converted_count=0),
            "original_only",
        )
        self.assertEqual(
            resolve_held_sync_action(expected=1, queued=0, successes=0, converted_count=0),
            "original_only",
        )

    def test_resolve_held_success_without_captured_post_falls_back(self):
        self.assertEqual(
            resolve_held_sync_action(expected=1, queued=1, successes=1, converted_count=0),
            "original_only",
        )


class SourceChannelPermissionTests(unittest.TestCase):
    def test_member_with_view_and_history_can_read(self):
        self.assertTrue(can_read_source_channel(
            is_member=True, view_channel=True, read_message_history=True))

    def test_non_member_never_can_read(self):
        self.assertFalse(can_read_source_channel(
            is_member=False, view_channel=True, read_message_history=True))
        self.assertFalse(can_read_source_channel(
            is_member=False, view_channel=True, read_message_history=True,
            is_guild_owner=True, is_administrator=True))

    def test_member_missing_either_permission_cannot_read(self):
        self.assertFalse(can_read_source_channel(
            is_member=True, view_channel=False, read_message_history=True))
        self.assertFalse(can_read_source_channel(
            is_member=True, view_channel=True, read_message_history=False))
        self.assertFalse(can_read_source_channel(
            is_member=True, view_channel=False, read_message_history=False))

    def test_owner_and_administrator_bypass_channel_overwrites(self):
        self.assertTrue(can_read_source_channel(
            is_member=True, view_channel=False, read_message_history=False,
            is_guild_owner=True))
        self.assertTrue(can_read_source_channel(
            is_member=True, view_channel=False, read_message_history=False,
            is_administrator=True))

    def test_partition_keeps_only_readable_pairs_and_counts_excluded(self):
        kept, excluded = partition_channel_pairs_by_readable(
            {"111": 1001, "222": 1002, "333": 1003}, {111, "333"})
        self.assertEqual(kept, {"111": 1001, "333": 1003})
        self.assertEqual(excluded, 1)

    def test_partition_with_no_readable_or_invalid_input(self):
        kept, excluded = partition_channel_pairs_by_readable(
            {"111": 1001, "bad": 1002}, None)
        self.assertEqual(kept, {})
        self.assertEqual(excluded, 2)
        self.assertEqual(partition_channel_pairs_by_readable({}, {111}), ({}, 0))


class RedactSensitiveTextTests(unittest.TestCase):
    def test_windows_path_with_username_is_masked(self):
        message = redact_sensitive_text(
            r"[WinError 2] No such file: 'C:\Users\alice\bot\temp\x.mp4'")
        self.assertNotIn("alice", message)
        self.assertNotIn("C:", message)
        self.assertIn("[path]", message)

    def test_unquoted_and_forward_slash_windows_paths_are_masked(self):
        for text in (r"failed C:\Users\bob\bot\x.txt",
                     "failed C:/Users/bob/bot/x.txt",
                     r"failed \\server\share\secret\x.txt"):
            with self.subTest(text=text):
                message = redact_sensitive_text(text)
                self.assertNotIn("bob", message)
                self.assertNotIn("secret", message)
                self.assertIn("[path]", message)

    def test_unix_home_paths_are_masked(self):
        for text in ("/home/carol/bot/.env", "/Users/dave/bot/x.py",
                     "~/bot/.env"):
            with self.subTest(text=text):
                message = redact_sensitive_text(f"cannot open {text}")
                self.assertNotIn("carol", message)
                self.assertNotIn("dave", message)
                self.assertIn("[path]", message)

    def test_token_like_values_are_masked(self):
        message = redact_sensitive_text(
            "Bearer abc.def-123 cookie=xyz password=hunter2 "
            "refresh_token=zzz DISCORD_BOT_TOKEN=aaa")
        for secret in ("abc.def-123", "xyz", "hunter2", "zzz", "aaa"):
            self.assertNotIn(secret, message)
        self.assertIn("[REDACTED]", message)

    def test_unquoted_windows_path_with_space_in_username_is_masked(self):
        message = redact_sensitive_text(
            r"Permission denied: C:\Users\John Smith\bot\temp\x.mp4")
        self.assertEqual(message, "Permission denied: [path]")
        self.assertNotIn("John", message)
        self.assertNotIn("Smith", message)
        message = redact_sensitive_text(
            "failed C:/Users/John Smith/bot/x.txt end")
        self.assertEqual(message, "failed [path] end")

    def test_unc_path_with_spaces_is_masked(self):
        message = redact_sensitive_text(r"failed \\server\share\a b\c.mp4")
        self.assertEqual(message, "failed [path]")
        # Normal prose after the path is not swallowed.
        message = redact_sensitive_text(
            r"failed \\server\share\a b\c.mp4 retry later")
        self.assertEqual(message, "failed [path] retry later")
        message = redact_sensitive_text(
            r"\\server\share\my folder\sub dir\file name.mp4 end")
        self.assertEqual(message, "[path] end")

    def test_colon_form_secrets_are_masked(self):
        message = redact_sensitive_text(
            "TOKEN: abc123 token: xyz password: hunter2 "
            "Authorization: Basic dXNlcjpwYXNz secret: mysecretvalue, next=keep")
        for secret in ("abc123", "xyz", "hunter2", "dXNlcjpwYXNz",
                       "mysecretvalue"):
            self.assertNotIn(secret, message)
        self.assertIn("[REDACTED]", message)
        self.assertIn("next=keep", message)

    def test_plain_prose_with_colons_is_kept(self):
        text = "error: token expired, please retry"
        self.assertEqual(redact_sensitive_text(text), text)

    def test_urls_and_plain_text_are_kept(self):
        text = "取得失敗 https://x.com/example/status/123456 (404)"
        self.assertEqual(redact_sensitive_text(text), text)
        self.assertEqual(redact_sensitive_text(""), "")
        self.assertEqual(redact_sensitive_text(None), "")


class PlaceholderTokenTests(unittest.TestCase):
    def test_placeholders_and_empty_are_unset(self):
        for value in ("PASTE_YOUR_DISCORD_BOT_TOKEN_HERE",
                      "your-discord-bot-token-here", "", None, "   "):
            with self.subTest(value=value):
                self.assertTrue(is_placeholder_token(value))

    def test_real_looking_token_is_set(self):
        self.assertFalse(is_placeholder_token("some-real-token-value"))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class DanbooruUrlTests(unittest.TestCase):
    def test_posts_url(self):
        self.assertEqual(
            bot_core.normalize_danbooru_url("https://danbooru.donmai.us/posts/8660002"),
            ("https://danbooru.donmai.us/posts/8660002", "danbooru_8660002"),
        )

    def test_legacy_show_url_with_query(self):
        self.assertEqual(
            bot_core.normalize_danbooru_url("https://danbooru.donmai.us/post/show/8660002?q=foo"),
            ("https://danbooru.donmai.us/posts/8660002", "danbooru_8660002"),
        )

    def test_listing_rejected(self):
        self.assertIsNone(bot_core.normalize_danbooru_url("https://danbooru.donmai.us/posts?tags=foo"))
        self.assertIsNone(bot_core.normalize_danbooru_url("https://danbooru.donmai.us/posts/abc"))

    def test_extract(self):
        found = bot_core.extract_media_urls("見て https://danbooru.donmai.us/posts/123 。")
        self.assertEqual(found, [("https://danbooru.donmai.us/posts/123", "danbooru_123")])
        self.assertTrue(bot_core.is_danbooru_url(found[0][0]))


class ChunkAttachmentsBySizeTests(unittest.TestCase):
    def test_empty_and_count_only(self):
        chunk = bot_core.chunk_attachments_by_size
        self.assertEqual(chunk([]), [])
        self.assertEqual(chunk([0] * 12), [list(range(10)), [10, 11]])
        self.assertEqual(chunk([1, 2, 3], max_count=2), [[0, 1], [2]])

    def test_total_size_boundary(self):
        chunk = bot_core.chunk_attachments_by_size
        # Exact fit stays together; the next byte starts a new batch.
        self.assertEqual(chunk([5, 5, 1], max_total_bytes=10), [[0, 1], [2]])
        self.assertEqual(chunk([6, 6, 6], max_total_bytes=10),
                         [[0], [1], [2]])
        # Count and size limits both apply, whichever hits first.
        self.assertEqual(
            chunk([1] * 12, max_count=10, max_total_bytes=3),
            [[0, 1, 2], [3, 4, 5], [6, 7, 8], [9, 10, 11]],
        )

    def test_oversized_single_file_gets_own_batch(self):
        chunk = bot_core.chunk_attachments_by_size
        self.assertEqual(chunk([20, 1, 1], max_total_bytes=10),
                         [[0], [1, 2]])
        self.assertEqual(chunk([1, 20, 1], max_total_bytes=10),
                         [[0], [1], [2]])

    def test_negative_sizes_clamped_and_invalid_limits(self):
        chunk = bot_core.chunk_attachments_by_size
        self.assertEqual(chunk([-5, 10], max_total_bytes=10), [[0, 1]])
        with self.assertRaises(ValueError):
            chunk([1], max_count=0)
        with self.assertRaises(ValueError):
            chunk([1], max_total_bytes=0)


class UploadProgressTests(unittest.TestCase):
    def test_fingerprint_stable_and_sensitive_to_plan_and_context(self):
        fp = bot_core.upload_fingerprint
        base = fp(["a.png", "b.png"], [10, 20], [2], context="111")
        self.assertEqual(base, fp(["a.png", "b.png"], [10, 20], [2],
                                  context="111"))
        self.assertNotEqual(base, fp(["a.png", "c.png"], [10, 20], [2],
                                     context="111"))
        self.assertNotEqual(base, fp(["a.png", "b.png"], [10, 21], [2],
                                     context="111"))
        self.assertNotEqual(base, fp(["a.png", "b.png"], [10, 20], [1, 1],
                                     context="111"))
        # Same plan posted to another channel must not resume-skip.
        self.assertNotEqual(base, fp(["a.png", "b.png"], [10, 20], [2],
                                     context="222"))

    def test_progress_survives_failure_reclaim_and_reopen(self):
        fingerprint = bot_core.upload_fingerprint(
            ["a.png"] * 12, [10] * 12, [10, 2], context="111")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "state.sqlite3"
            store = DedupStore(path)
            self.assertTrue(store.claim("123", "1"))
            self.assertEqual(store.get_upload_progress("123", fingerprint), 0)
            store.set_upload_progress("123", fingerprint, 10)
            store.set_status("123", "failed", "second batch failed")
            # Retry after failure keeps progress for the same plan only.
            self.assertTrue(store.claim("123", "2"))
            self.assertEqual(store.get_upload_progress("123", fingerprint), 10)
            self.assertEqual(store.get_upload_progress("123", "other"), 0)
            store.close()
            # Reopen (queued job becomes failed) and reclaim: still kept.
            store = DedupStore(path)
            self.assertTrue(store.claim("123", "3"))
            self.assertEqual(store.get_upload_progress("123", fingerprint), 10)
            # Finishing clears it; a dedup-disabled repost starts fresh.
            store.set_status("123", "success")
            self.assertTrue(store.claim("123", "4", deduplicate_success=False))
            self.assertEqual(store.get_upload_progress("123", fingerprint), 0)
            store.set_upload_progress("123", fingerprint, 10)
            store.clear_upload_progress("123")
            self.assertEqual(store.get_upload_progress("123", fingerprint), 0)
            store.close()

    def test_progress_migrates_existing_database_without_column(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "state.sqlite3"
            connection = sqlite3.connect(path)
            connection.execute(
                "CREATE TABLE jobs (status_id TEXT PRIMARY KEY,"
                " source_message_id TEXT NOT NULL, status TEXT NOT NULL,"
                " updated_at REAL NOT NULL, detail TEXT)")
            connection.execute(
                "INSERT INTO jobs VALUES ('9', '1', 'failed', 0, NULL)")
            connection.commit()
            connection.close()
            store = DedupStore(path)
            self.assertTrue(store.claim("9", "2"))
            store.set_upload_progress("9", "fp", 3)
            self.assertEqual(store.get_upload_progress("9", "fp"), 3)
            store.close()

    def test_corrupt_progress_reads_as_zero(self):
        with tempfile.TemporaryDirectory() as root:
            store = DedupStore(Path(root) / "state.sqlite3")
            self.assertTrue(store.claim("5", "1"))
            for raw in ("not json", '{"fingerprint": "fp", "sent_files": -2}',
                        '{"fingerprint": "fp", "sent_files": "x"}', "[1]"):
                store.connection.execute(
                    "UPDATE jobs SET upload_progress=? WHERE status_id='5'",
                    (raw,))
                store.connection.commit()
                self.assertEqual(store.get_upload_progress("5", "fp"), 0)
            store.close()

    def test_failure_detail_is_redacted_before_storage(self):
        with tempfile.TemporaryDirectory() as root:
            store = DedupStore(Path(root) / "state.sqlite3")
            self.assertTrue(store.claim("7", "1"))
            store.set_status(
                "7", "failed",
                "POST https://discord.com/api/webhooks/123/MARKERWEBHOOK"
                " Cookie: session=MARKERSESSION; ct0=MARKERCT0")
            detail = store.connection.execute(
                "SELECT detail FROM jobs WHERE status_id='7'").fetchone()[0]
            self.assertNotIn("MARKERWEBHOOK", detail)
            self.assertNotIn("MARKERSESSION", detail)
            self.assertNotIn("MARKERCT0", detail)
            store.close()


class RedactNewCasesTests(unittest.TestCase):
    def test_cookie_header_masks_every_pair(self):
        message = redact_sensitive_text(
            "Cookie: session=MARKERONE; ct0=MARKERTWO; theme=dark\n"
            "Accept: text/html")
        self.assertNotIn("MARKERONE", message)
        self.assertNotIn("MARKERTWO", message)
        self.assertNotIn("dark", message)
        self.assertIn("Accept: text/html", message)

    def test_set_cookie_and_dict_form(self):
        message = redact_sensitive_text(
            "Set-Cookie: id=MARKERID; Path=/; HttpOnly")
        self.assertNotIn("MARKERID", message)
        message = redact_sensitive_text(
            "{'Cookie': 'a=MARKERA; b=MARKERB', 'Accept': 'text/html'}")
        self.assertNotIn("MARKERA", message)
        self.assertNotIn("MARKERB", message)
        self.assertIn("text/html", message)

    def test_signed_url_query_parameters(self):
        message = redact_sensitive_text(
            "https://cdn.example.com/x.mp4?sig=MARKERSIG&expires=123"
            "&X-Amz-Signature=MARKERAMZ&X-Amz-Credential=MARKERCRED"
            "&hm=MARKERHM&keep=1")
        for marker in ("MARKERSIG", "MARKERAMZ", "MARKERCRED", "MARKERHM"):
            self.assertNotIn(marker, message)
        self.assertIn("expires=123", message)
        self.assertIn("keep=1", message)

    def test_url_userinfo_masked_but_path_at_kept(self):
        message = redact_sensitive_text(
            "https://alice:MARKERPASS@example.com/path"
            " and https://example.com/@alice")
        self.assertNotIn("MARKERPASS", message)
        self.assertNotIn("alice:", message)
        self.assertIn("https://example.com/@alice", message)

    def test_webhook_token_masked(self):
        for url in (
            "https://discord.com/api/webhooks/123456/MARKERTOKEN?wait=true",
            "https://canary.discord.com/api/webhooks/123456/MARKERTOKEN",
            "https://discordapp.com/api/webhooks/123456/MARKERTOKEN",
        ):
            with self.subTest(url=url):
                message = redact_sensitive_text(f"POST {url} failed")
                self.assertNotIn("MARKERTOKEN", message)
                self.assertIn("[REDACTED]", message)


class UrlExtractionCapTests(unittest.TestCase):
    def test_default_cap_and_order(self):
        text = " ".join(
            f"https://x.com/alice/status/{1000 + i}" for i in range(15))
        found = extract_media_urls(text)
        self.assertEqual(len(found), bot_core.MAX_URLS_PER_MESSAGE)
        self.assertEqual(found[0][1], "1000")
        self.assertEqual(found[-1][1], "1009")
        self.assertEqual(len(extract_x_urls(text)),
                         bot_core.MAX_URLS_PER_MESSAGE)

    def test_custom_limit_counts_unique_valid_only(self):
        text = (
            "https://x.com/alice/status/111 https://twitter.com/bob/status/111"
            " https://example.com/nope https://x.com/alice/status/222"
            " https://x.com/alice/status/333 https://x.com/alice/status/444"
        )
        self.assertEqual(
            [key for _, key in extract_media_urls(text, limit=3)],
            ["111", "222", "333"],
        )
        with self.assertRaises(ValueError):
            extract_media_urls(text, limit=0)
        with self.assertRaises(ValueError):
            extract_x_urls(text, limit=0)
