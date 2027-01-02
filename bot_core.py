"""Pure-Python helpers for the Discord X video bot (no Discord dependency)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

# Extract candidates broadly, then strictly validate them in normalize_x_url().
_URL_CANDIDATE_RE = re.compile(r"https?://[^\s<>\[\]\"']+", re.IGNORECASE)
_TRAILING_PUNCTUATION = ".,!?;:)]}、。，！？；：」』】》〉"
_STATUS_ID_RE = re.compile(r"^[0-9]{1,25}$")
_SPACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,80}$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_PIXIV_ID_RE = re.compile(r"^[0-9]{1,25}$")
_MISSKEY_NOTE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,80}$")
_BLUESKY_HANDLE_RE = re.compile(r"^(?:did:plc:[a-z0-9]{10,40}|[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+)$")
_BLUESKY_POST_ID_RE = re.compile(r"^[A-Za-z0-9]{8,20}$")
_INSTAGRAM_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{8,20}$")
_INSTAGRAM_USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
_FANTIA_ID_RE = re.compile(r"^[0-9]{1,25}$")
_FANTIA_HOSTS = {"fantia.jp", "www.fantia.jp"}
_DANBOORU_ID_RE = re.compile(r"^[0-9]{1,25}$")
_DANBOORU_HOSTS = {"danbooru.donmai.us"}
_FANBOX_CREATOR_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FANBOX_POST_ID_RE = re.compile(r"^[0-9]{1,25}$")
# Subdomains that belong to FANBOX itself, never to a creator page.
_FANBOX_RESERVED_SUBDOMAINS = {"www", "api", "accounts", "img", "assets", "help"}
_PIXIV_HOSTS = {"pixiv.net", "www.pixiv.net", "touch.pixiv.net"}
_PIXIV_LOCALES = {"en", "ja", "zh", "zh-tw", "ko", "th", "id", "de", "fr", "es", "vi"}

VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mpeg", ".mpg"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".mka", ".aiff", ".alac"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS | AUDIO_EXTENSIONS


SUPPORTED_COOKIE_BROWSERS = {"edge", "chrome", "chromium", "firefox", "brave", "vivaldi", "opera", "safari", "whale"}

def normalize_cookie_browser(value: object) -> str:
    """Validate an optional browser name used to read the user's existing cookies.

    Only the browser name is accepted (not arbitrary arguments or file paths).
    Empty means that no browser cookies are used.
    """
    if value is None:
        return ""
    browser = str(value).strip().lower()
    if not browser:
        return ""
    if browser not in SUPPORTED_COOKIE_BROWSERS:
        choices = ", ".join(sorted(SUPPORTED_COOKIE_BROWSERS))
        raise ValueError(f"cookies_from_browser は次のいずれかにしてください: {choices} (空欄ならCookieを使いません)")
    return browser


def normalize_cookie_browsers(value: object) -> list[str]:
    """Validate an ordered list of browsers to try for authenticated downloads."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        # A single browser string is accepted for convenient manual editing.
        values = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, list):
        values = value
    else:
        raise ValueError("cookies_from_browsers はブラウザー名の配列にしてください。")
    result: list[str] = []
    for item in values:
        browser = normalize_cookie_browser(item)
        if browser and browser not in result:
            result.append(browser)
    return result

def looks_like_auth_error(exc: BaseException) -> bool:
    """Identify download failures that may be caused by missing X login cookies.

    yt-dlp can report "No video could be found in this tweet" when X withholds
    the video details from an unauthenticated request, including some age-gated
    posts. This is not conclusive, but warrants trying the next configured browser.
    """
    message = str(exc).lower()
    hints = (
        "age-restricted", "age restricted", "sign in", "log in", "login",
        "authentication", "cookies", "cookie", "confirm your age",
        "confirm you're not a bot", "not a bot", "members-only", "private video",
        "unable to extract cookies", "could not copy chrome cookie database",
        "could not copy firefox cookie database", "failed to decrypt",
        "no video could be found in this tweet",
    )
    return any(hint in message for hint in hints)


def find_default_cookie_file(base_dir: Path) -> Path | None:
    """Find an optional Netscape cookies.txt beside the bot without requiring config edits."""
    candidate = Path(base_dir) / "cookies.txt"
    try:
        return candidate.resolve() if candidate.is_file() else None
    except OSError:
        return None


def browser_cookie_lock_guidance(*messages: object) -> str:
    """Return actionable guidance for Chromium cookie lock/decryption failures."""
    combined = " ".join(str(message) for message in messages).casefold()
    if "failed to decrypt with dpapi" in combined:
        return (
            "WindowsがBrave/Chrome系ブラウザーのCookieをDPAPIで復号できませんでした。"
            "この問題はブラウザーを閉じるだけでは直らない場合があります。"
            "Botをブラウザーと同じWindowsユーザーの通常権限で起動していることを確認してください。"
            "解消しない場合は、FirefoxでXにログインし、Netscape形式のcookies.txtをエクスポートして、"
            "Botのbot.pyと同じフォルダーに cookies.txt という名前で置いてください。"
            "次回からconfig.jsonのcookies_fileが空欄でも自動で最優先利用します。"
            "cookies.txtはログイン情報なので、Discordやチャットに送らず、ZIPにも含めないでください。"
        )
    if "could not copy chrome cookie database" in combined:
        return (
            "Brave/ChromeのCookieデータベースを読み取れませんでした。Windowsではブラウザーが起動中、"
            "またはバックグラウンドで残っていると発生します。Braveをメニューから終了し、"
            "タスクマネージャーの詳細で残った brave.exe をすべて終了してから再試行してください。"
            "それでも解消しない場合は、FirefoxからNetscape形式のcookies.txtをエクスポートして"
            "Botフォルダーに置いてください。Botはこのファイルを自動検出します。"
        )
    return ""



def _metadata_text(value: object, limit: int = 4000) -> str:
    """Convert optional extractor metadata into safe, plain message text."""
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    # Remove NUL/control characters while keeping line breaks and tabs.
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    return text[:limit].strip()


DEFAULT_DISPLAY_SETTINGS: dict[str, object] = {
    "show_author_name": True,
    "show_account_name": True,
    "show_post_text": True,
    "show_original_link": True,
    "suppress_embeds": True,
    "heading": "X投稿情報",
}
DISPLAY_BOOLEAN_KEYS = {
    "show_author_name",
    "show_account_name",
    "show_post_text",
    "show_original_link",
    "suppress_embeds",
}
DISPLAY_SETTING_KEYS = DISPLAY_BOOLEAN_KEYS | {"heading"}


def _normalize_display_profile(value: object, *, base: dict[str, object], context: str) -> dict[str, object]:
    """Validate one display profile while allowing only documented options."""
    if not isinstance(value, dict):
        raise ValueError(f"display_settings の {context} はJSONオブジェクトにしてください。")
    unknown = set(value) - DISPLAY_SETTING_KEYS
    if unknown:
        raise ValueError(f"display_settings の {context} に未対応の設定があります: {', '.join(sorted(map(str, unknown)))}")
    result = dict(base)
    for key, item in value.items():
        if key in DISPLAY_BOOLEAN_KEYS:
            if not isinstance(item, bool):
                raise ValueError(f"display_settings の {context}.{key} は true または false にしてください。")
            result[key] = item
        elif key == "heading":
            if not isinstance(item, str):
                raise ValueError(f"display_settings の {context}.heading は文字列にしてください。")
            # Keep custom headings plain, short, and free of control characters.
            clean = "".join(ch for ch in item if ch in "\t" or ord(ch) >= 32).strip()
            result[key] = clean[:80]
    return result


def normalize_display_settings(value: object) -> dict[str, object]:
    """Validate display defaults, reusable groups, and channel overrides.

    Schema::
        {
          "default": {...},
          "groups": {"archive": {...}, "link_only": {...}},
          "channels": {
              "123": "archive",
              "456": {"group": "link_only", "show_post_text": true},
              "789": {"show_author_name": false}
          }
        }

    A channel may reference a named group with a string value, or use a
    ``group`` key inside an override object. Channel-specific options override
    the selected group; any remaining options inherit the global default.
    The original per-channel-object format remains supported.
    """
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("display_settings はJSONオブジェクトにしてください。")
    unknown = set(value) - {"default", "groups", "channels"}
    if unknown:
        raise ValueError(f"display_settings に未対応の項目があります: {', '.join(sorted(map(str, unknown)))}")

    default = _normalize_display_profile(
        value.get("default", {}), base=dict(DEFAULT_DISPLAY_SETTINGS), context="default"
    )

    raw_groups = value.get("groups", {})
    if not isinstance(raw_groups, dict):
        raise ValueError("display_settings.groups はグループ名をキーにしたJSONオブジェクトにしてください。")
    groups: dict[str, dict[str, object]] = {}
    for raw_name, profile in raw_groups.items():
        if not isinstance(raw_name, str):
            raise ValueError("display_settings.groups のグループ名は文字列にしてください。")
        group_name = raw_name.strip()
        if not group_name or len(group_name) > 64:
            raise ValueError(f"display_settings.groups のグループ名が空か長すぎます: {raw_name!r}")
        if group_name in groups:
            raise ValueError(f"display_settings.groups に重複するグループ名があります: {group_name}")
        groups[group_name] = _normalize_display_profile(
            profile, base=dict(default), context=f"groups.{group_name}"
        )

    raw_channels = value.get("channels", {})
    if not isinstance(raw_channels, dict):
        raise ValueError("display_settings.channels はチャンネルIDをキーにしたJSONオブジェクトにしてください。")
    # Channel entries may be a reusable group name, a group plus overrides,
    # or a channel-specific settings object. Preserve group references so
    # changing a named profile also updates every channel assigned to it.
    channels: dict[int, object] = {}
    for raw_id, raw_profile in raw_channels.items():
        try:
            channel_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"display_settings.channels のチャンネルIDが整数ではありません: {raw_id!r}") from exc
        if channel_id <= 0:
            raise ValueError(f"display_settings.channels のチャンネルIDは正の整数にしてください: {raw_id!r}")
        if channel_id in channels:
            raise ValueError(f"display_settings.channels に重複するチャンネルIDがあります: {channel_id}")

        group_name: str | None = None
        if isinstance(raw_profile, str):
            group_name = raw_profile.strip()
            if not group_name or group_name not in groups:
                raise ValueError(
                    f"display_settings.channels.{channel_id} が参照するグループがありません: {raw_profile!r}。"
                    "display_settings.groups にグループを定義してください。"
                )
            channels[channel_id] = group_name
            continue

        if not isinstance(raw_profile, dict):
            raise ValueError(
                f"display_settings.channels.{channel_id} はグループ名文字列またはJSONオブジェクトにしてください。"
            )
        profile_values = dict(raw_profile)
        if "group" in profile_values:
            raw_group_name = profile_values.pop("group")
            if not isinstance(raw_group_name, str) or not raw_group_name.strip():
                raise ValueError(f"display_settings.channels.{channel_id}.group はグループ名文字列にしてください。")
            group_name = raw_group_name.strip()
            if group_name not in groups:
                raise ValueError(
                    f"display_settings.channels.{channel_id} が参照するグループがありません: {group_name!r}。"
                    "display_settings.groups にグループを定義してください。"
                )
        base = dict(groups[group_name]) if group_name else {}
        normalized_profile = _normalize_display_profile(
            profile_values, base=base, context=f"channels.{channel_id}"
        )
        if group_name:
            # Store only the explicit overrides alongside the group reference.
            # Missing fields continue to inherit updates to that named group.
            overrides = {key: normalized_profile[key] for key in profile_values}
            channels[channel_id] = {"group": group_name, **overrides}
        else:
            channels[channel_id] = normalized_profile

    return {"default": default, "groups": groups, "channels": channels}


def resolve_display_settings(settings: object, channel_id: int | str) -> dict[str, object]:
    """Resolve display settings for one channel, including reusable groups."""
    normalized = normalize_display_settings(settings)
    default = dict(normalized["default"])  # type: ignore[arg-type]
    groups = normalized["groups"]  # type: ignore[assignment]
    channels = normalized["channels"]  # type: ignore[assignment]
    try:
        numeric_id = int(channel_id)
    except (TypeError, ValueError):
        numeric_id = -1
    channel_profile = channels.get(numeric_id, {})  # type: ignore[union-attr]
    if isinstance(channel_profile, str):
        default.update(groups.get(channel_profile, {}))  # type: ignore[union-attr]
    elif isinstance(channel_profile, dict):
        group_name = channel_profile.get("group")
        if isinstance(group_name, str):
            default.update(groups.get(group_name, {}))  # type: ignore[union-attr]
        default.update({key: value for key, value in channel_profile.items() if key != "group"})
    return default


def normalize_channel_bool_overrides(value: object, *, setting_name: str) -> dict[int, bool]:
    """Validate per-channel boolean overrides stored in config.json."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{setting_name} はチャンネルIDをキーにしたJSONオブジェクトにしてください。")
    normalized: dict[int, bool] = {}
    for raw_channel_id, raw_enabled in value.items():
        try:
            channel_id = int(raw_channel_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{setting_name} のチャンネルIDが整数ではありません: {raw_channel_id!r}") from exc
        if channel_id <= 0:
            raise ValueError(f"{setting_name} のチャンネルIDは正の整数にしてください: {raw_channel_id!r}")
        if channel_id in normalized:
            raise ValueError(f"{setting_name} に重複するチャンネルIDがあります: {channel_id}")
        if not isinstance(raw_enabled, bool):
            raise ValueError(f"{setting_name}.{channel_id} は true または false にしてください。")
        normalized[channel_id] = raw_enabled
    return normalized


def resolve_channel_bool_setting(default: bool, overrides: object, channel_id: int | str) -> bool:
    """Return a global boolean default overridden by an optional channel value."""
    normalized = normalize_channel_bool_overrides(overrides, setting_name="channel_bool_overrides")
    try:
        numeric_id = int(channel_id)
    except (TypeError, ValueError):
        numeric_id = -1
    return normalized.get(numeric_id, default)


def format_post_metadata(
    metadata: dict[str, object],
    url: str,
    max_chars: int = 1850,
    settings: dict[str, object] | None = None,
) -> str:
    """Format configurable X post details as plain text without embed previews.

    Optional fields can be hidden independently per Discord channel. Profile URL
    and post date are intentionally never included.
    """
    max_chars = max(50, min(int(max_chars), 1950))
    profile = dict(DEFAULT_DISPLAY_SETTINGS)
    if settings:
        profile.update(settings)

    uploader = _metadata_text(metadata.get("uploader"), 160)
    uploader_id = _metadata_text(metadata.get("uploader_id"), 80)
    description = _metadata_text(metadata.get("description"), 10000)
    title = _metadata_text(metadata.get("title"), 10000)
    post_text = description or title or "（投稿本文を取得できませんでした）"

    heading = _metadata_text(profile.get("heading", "X投稿情報"), 80)
    sections: list[str] = []
    if heading:
        sections.append(f"**{heading}**")

    if profile.get("show_author_name", True) and uploader:
        sections.append(f"**投稿者:** {uploader}")
    if profile.get("show_account_name", True) and uploader_id:
        handle = uploader_id if uploader_id.startswith("@") else f"@{uploader_id}"
        sections.append(f"**アカウント:** {handle}")

    body_label = "**投稿内容:**"
    show_body = bool(profile.get("show_post_text", True))
    show_link = bool(profile.get("show_original_link", True))
    # Wrapping the source URL in <...> stops Discord from unfurling a link
    # embed for it even if the message-level suppress flag is ignored.
    suppress = bool(profile.get("suppress_embeds", True))
    footer = [f"ソース: <{url}>" if suppress else f"ソース: {url}"] if show_link else []

    # Compute a budget for body text after reserving every other selected field.
    if show_body:
        fixed = "\n\n".join(sections + [body_label] + footer)
        body_budget = max(0, max_chars - len(fixed) - 4)
        if len(post_text) > body_budget:
            if body_budget >= 2:
                post_text = post_text[:body_budget - 1].rstrip() + "…"
            else:
                post_text = "" if body_budget == 0 else "…"
        sections.append(f"{body_label}\n{post_text}" if post_text else body_label)
    sections.extend(footer)

    result = "\n\n".join(section for section in sections if section)
    if len(result) > max_chars:
        result = result[:max_chars - 1].rstrip() + "…"
    return result


def normalize_x_url(candidate: str) -> tuple[str, str] | None:
    """Return (canonical_url, dedup_key) for a permitted X media URL.

    Supported links are X/Twitter status URLs (including Fixup/FxTwitter aliases)
    and direct X/Twitter Spaces URLs. Space IDs use a separate key namespace to
    avoid colliding with numeric status IDs.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        # HTTPS only; reject deceptive hosts, credentials, and explicit ports.
        if parsed.scheme.lower() != "https":
            return None
        status_hosts = {
            "x.com", "www.x.com", "twitter.com", "www.twitter.com",
            "fixupx.com", "www.fixupx.com", "xfixup.com", "www.xfixup.com",
            "fxtwitter.com", "www.fxtwitter.com", "twittpr.com", "www.twittpr.com",
        }
        if host not in status_hosts:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    # yt-dlp has a TwitterSpaces extractor for recorded/public Spaces. These
    # direct links have no username/status path, and aliases are not dependable.
    if host in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
        if len(parts) == 3 and parts[0].lower() == "i" and parts[1].lower() == "spaces":
            space_id = parts[2]
            if _SPACE_ID_RE.fullmatch(space_id):
                return f"https://x.com/i/spaces/{space_id}", f"space_{space_id}"

    if len(parts) < 3 or parts[1].lower() != "status":
        return None
    username, status_id = parts[0], parts[2]
    if not _USERNAME_RE.fullmatch(username) or not _STATUS_ID_RE.fullmatch(status_id):
        return None
    # Permit only well-known media subpaths; reject arbitrary trailing path data.
    if len(parts) == 5 and parts[3].lower() in {"photo", "video"} and parts[4].isdigit():
        pass
    elif len(parts) != 3:
        return None
    return f"https://x.com/{username}/status/{status_id}", status_id


def normalize_pixiv_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single Pixiv artwork or novel URL and return a canonical URL/key.

    Only individual works are accepted; profile, bookmark, search, and series
    pages are intentionally excluded to prevent unexpectedly large downloads.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _PIXIV_HOSTS:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0].lower() in _PIXIV_LOCALES:
        parts = parts[1:]

    query = parse_qs(parsed.query)
    if len(parts) == 2 and parts[0].lower() == "artworks" and _PIXIV_ID_RE.fullmatch(parts[1]):
        work_id = parts[1]
        return f"https://www.pixiv.net/artworks/{work_id}", f"pixiv_artwork_{work_id}"

    # Legacy Pixiv URLs still commonly appear in older Discord posts.
    if len(parts) == 1 and parts[0].lower() == "member_illust.php":
        work_id = (query.get("illust_id") or query.get("id") or [""])[0]
        if _PIXIV_ID_RE.fullmatch(work_id):
            return f"https://www.pixiv.net/artworks/{work_id}", f"pixiv_artwork_{work_id}"

    if len(parts) == 2 and parts[0].lower() == "novel" and parts[1].lower() == "show.php":
        novel_id = (query.get("id") or [""])[0]
        if _PIXIV_ID_RE.fullmatch(novel_id):
            return f"https://www.pixiv.net/novel/show.php?id={novel_id}", f"pixiv_novel_{novel_id}"
    if len(parts) == 2 and parts[0].lower() == "novel" and _PIXIV_ID_RE.fullmatch(parts[1]):
        novel_id = parts[1]
        return f"https://www.pixiv.net/novel/show.php?id={novel_id}", f"pixiv_novel_{novel_id}"

    return None


def normalize_misskey_url(candidate: str) -> tuple[str, str] | None:
    """Validate a public Misskey.io note URL and return its canonical URL/key.

    Only individual note pages on misskey.io are accepted. The note ID is
    validated as an opaque Misskey ID; user/profile and arbitrary API URLs are
    intentionally rejected.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in {"misskey.io", "www.misskey.io"}:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0].lower() != "notes":
        return None
    note_id = parts[1]
    if not _MISSKEY_NOTE_ID_RE.fullmatch(note_id):
        return None
    return f"https://misskey.io/notes/{note_id}", f"misskey_{note_id}"


def normalize_bluesky_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single Bluesky post URL and return its canonical URL/key.

    Only individual post pages (bsky.app/profile/<handle>/post/<rkey>) are
    accepted; profile, feed, and list pages are intentionally excluded.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in {"bsky.app", "www.bsky.app"}:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 4 or parts[0].lower() != "profile" or parts[2].lower() != "post":
        return None
    handle, post_id = parts[1], parts[3]
    if not _BLUESKY_HANDLE_RE.fullmatch(handle) or not _BLUESKY_POST_ID_RE.fullmatch(post_id):
        return None
    return f"https://bsky.app/profile/{handle}/post/{post_id}", f"bluesky_{handle.lower()}_{post_id}"


def normalize_instagram_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single Instagram post/reel URL and return a canonical URL/key.

    Only individual /p/<code>/ and /reel/<code>/ pages are accepted (with or
    without the leading username segment); stories, profiles, and explore
    pages are intentionally excluded.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _INSTAGRAM_HOSTS:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    kind: str | None = None
    code: str | None = None
    if len(parts) == 2 and parts[0].lower() in {"p", "reel", "reels"}:
        kind, code = parts[0].lower(), parts[1]
    elif (
        len(parts) == 3
        and parts[1].lower() in {"p", "reel", "reels"}
        and _INSTAGRAM_USERNAME_RE.fullmatch(parts[0])
    ):
        kind, code = parts[1].lower(), parts[2]
    if kind is None or code is None or not _INSTAGRAM_CODE_RE.fullmatch(code):
        return None
    canonical_kind = "reel" if kind in {"reel", "reels"} else "p"
    return f"https://www.instagram.com/{canonical_kind}/{code}/", f"instagram_{code}"


def normalize_fantia_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single Fantia post URL and return its canonical URL/key.

    Both fantia.jp/posts/<id> and the fanclub-scoped
    fantia.jp/fanclubs/<fanclub_id>/posts/<id> forms are accepted and
    canonicalized to the plain post URL. Fanclub top pages and other
    listing pages are intentionally excluded to prevent bulk downloads.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _FANTIA_HOSTS:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    post_id: str | None = None
    if len(parts) == 2 and parts[0].lower() == "posts":
        post_id = parts[1]
    elif (
        len(parts) == 4
        and parts[0].lower() == "fanclubs"
        and _FANTIA_ID_RE.fullmatch(parts[1])
        and parts[2].lower() == "posts"
    ):
        post_id = parts[3]
    if post_id is None or not _FANTIA_ID_RE.fullmatch(post_id):
        return None
    return f"https://fantia.jp/posts/{post_id}", f"fantia_{post_id}"


def normalize_fanbox_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single pixivFANBOX post URL and return its canonical URL/key.

    Both <creator>.fanbox.cc/posts/<id> and
    www.fanbox.cc/@<creator>/posts/<id> forms are accepted and
    canonicalized to the www.fanbox.cc/@<creator> form. Creator top pages
    and other listing pages are intentionally excluded.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https":
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    creator: str | None = None
    post_id: str | None = None
    if host.endswith(".fanbox.cc"):
        subdomain = host[: -len(".fanbox.cc")]
        if "." not in subdomain and subdomain not in _FANBOX_RESERVED_SUBDOMAINS:
            if len(parts) == 2 and parts[0].lower() == "posts":
                creator, post_id = subdomain, parts[1]
        elif subdomain == "www":
            if len(parts) == 3 and parts[0].startswith("@") and parts[1].lower() == "posts":
                creator, post_id = parts[0][1:], parts[2]
    elif host == "fanbox.cc":
        if len(parts) == 3 and parts[0].startswith("@") and parts[1].lower() == "posts":
            creator, post_id = parts[0][1:], parts[2]
    if (
        creator is None
        or post_id is None
        or not _FANBOX_CREATOR_RE.fullmatch(creator)
        or not _FANBOX_POST_ID_RE.fullmatch(post_id)
    ):
        return None
    creator = creator.lower()
    return f"https://www.fanbox.cc/@{creator}/posts/{post_id}", f"fanbox_{creator}_{post_id}"


def normalize_danbooru_url(candidate: str) -> tuple[str, str] | None:
    """Validate a single Danbooru post URL and return its canonical URL/key.

    Both danbooru.donmai.us/posts/<id> and the legacy
    danbooru.donmai.us/post/show/<id> forms are accepted. Tag listing and
    search pages are intentionally excluded to prevent bulk downloads.
    """
    candidate = candidate.strip().rstrip(_TRAILING_PUNCTUATION)
    try:
        parsed = urlsplit(candidate)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _DANBOORU_HOSTS:
            return None
        if parsed.username is not None or parsed.password is not None or parsed.port is not None:
            return None
    except ValueError:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    post_id: str | None = None
    if len(parts) == 2 and parts[0].lower() == "posts":
        post_id = parts[1]
    elif len(parts) == 3 and parts[0].lower() == "post" and parts[1].lower() == "show":
        post_id = parts[2]
    if post_id is None or not _DANBOORU_ID_RE.fullmatch(post_id):
        return None
    return f"https://danbooru.donmai.us/posts/{post_id}", f"danbooru_{post_id}"


def normalize_media_url(candidate: str) -> tuple[str, str] | None:
    """Validate a supported X/Twitter, Pixiv, Misskey.io, Bluesky, Instagram, Fantia, FANBOX, or Danbooru media URL."""
    normalized_x = normalize_x_url(candidate)
    if normalized_x is not None:
        return normalized_x
    normalized_pixiv = normalize_pixiv_url(candidate)
    if normalized_pixiv is not None:
        return normalized_pixiv
    normalized_misskey = normalize_misskey_url(candidate)
    if normalized_misskey is not None:
        return normalized_misskey
    normalized_bluesky = normalize_bluesky_url(candidate)
    if normalized_bluesky is not None:
        return normalized_bluesky
    normalized_instagram = normalize_instagram_url(candidate)
    if normalized_instagram is not None:
        return normalized_instagram
    normalized_fantia = normalize_fantia_url(candidate)
    if normalized_fantia is not None:
        return normalized_fantia
    normalized_fanbox = normalize_fanbox_url(candidate)
    if normalized_fanbox is not None:
        return normalized_fanbox
    return normalize_danbooru_url(candidate)


def is_misskey_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Misskey.io."""
    try:
        return (urlsplit(url).hostname or "").lower() in {"misskey.io", "www.misskey.io"}
    except ValueError:
        return False


def is_pixiv_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Pixiv."""
    try:
        return (urlsplit(url).hostname or "").lower() in _PIXIV_HOSTS
    except ValueError:
        return False


def is_bluesky_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Bluesky."""
    try:
        return (urlsplit(url).hostname or "").lower() in {"bsky.app", "www.bsky.app"}
    except ValueError:
        return False


def is_instagram_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Instagram."""
    try:
        return (urlsplit(url).hostname or "").lower() in _INSTAGRAM_HOSTS
    except ValueError:
        return False


def is_fantia_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Fantia."""
    try:
        return (urlsplit(url).hostname or "").lower() in _FANTIA_HOSTS
    except ValueError:
        return False


def is_fanbox_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to pixivFANBOX."""
    try:
        host = (urlsplit(url).hostname or "").lower()
        return host == "fanbox.cc" or host.endswith(".fanbox.cc")
    except ValueError:
        return False


def is_danbooru_url(url: str) -> bool:
    """Return whether a previously validated URL belongs to Danbooru."""
    try:
        return (urlsplit(url).hostname or "").lower() in _DANBOORU_HOSTS
    except ValueError:
        return False


MAX_URLS_PER_MESSAGE = 10
MAX_MEDIA_FILES = 500


def extract_media_urls(text: str, limit: int = MAX_URLS_PER_MESSAGE) -> list[tuple[str, str]]:
    """Extract unique supported X, Pixiv, Misskey.io, Bluesky, Instagram, Fantia, FANBOX, and Danbooru links in message order.

    At most ``limit`` links are returned: one message (or webhook embed)
    must not be able to fill the whole job queue / dedup DB by itself.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    found: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for match in _URL_CANDIDATE_RE.finditer(text or ""):
        normalized = normalize_media_url(match.group(0))
        if normalized is None:
            continue
        url, dedup_key = normalized
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            found.append((url, dedup_key))
            if len(found) >= limit:
                break
    return found


def message_text_for_url_detection(message: object) -> str:
    """Collect message content and embed fields, including webhook embeds.

    This intentionally accepts a duck-typed message so the embed parsing can be
    unit-tested without logging into Discord. URLs are validated later by
    ``extract_media_urls``; arbitrary embed URLs cannot trigger shell commands or
    downloads unless they match an explicitly supported site.
    """
    pieces: list[str] = []
    content = getattr(message, "content", "") or ""
    if isinstance(content, str) and content:
        pieces.append(content)

    for embed in getattr(message, "embeds", []) or []:
        for attr in ("url", "title", "description"):
            value = getattr(embed, attr, None)
            if isinstance(value, str) and value:
                pieces.append(value)
        for obj_name in ("author", "footer", "image", "thumbnail", "video", "provider"):
            obj = getattr(embed, obj_name, None)
            if obj is None:
                continue
            for attr in ("url", "text", "name"):
                value = getattr(obj, attr, None)
                if isinstance(value, str) and value:
                    pieces.append(value)
        for field in getattr(embed, "fields", []) or []:
            for attr in ("name", "value"):
                value = getattr(field, attr, None)
                if isinstance(value, str) and value:
                    pieces.append(value)
    return "\n".join(pieces)


def should_ignore_bot_message(*, author_is_bot: bool, is_webhook_message: bool, is_own_message: bool = False) -> bool:
    """Ignore self-messages and ordinary bots, but accept webhook messages."""
    if is_own_message:
        return True
    return bool(author_is_bot and not is_webhook_message)


def classify_media_paths(paths: list[str | Path]) -> str:
    """Classify a set of downloaded files as video, audio, or image.

    Images are expected to come from gallery-dl, while yt-dlp normally produces
    one video or audio file. Video takes precedence if a downloader leaves both
    merged output and intermediate audio behind.
    """
    suffixes = {Path(path).suffix.lower() for path in paths}
    if not paths or not suffixes.issubset(MEDIA_EXTENSIONS):
        raise ValueError("対応していないメディアファイルが含まれています。")
    if suffixes & VIDEO_EXTENSIONS:
        return "video"
    if suffixes & AUDIO_EXTENSIONS:
        return "audio"
    if suffixes & IMAGE_EXTENSIONS:
        return "image"
    raise ValueError("対応する動画・音声・画像ファイルがありません。")


DISCORD_MAX_ATTACHMENTS_PER_MESSAGE = 10


def natural_sort_key(name: str) -> tuple:
    """Sort key that orders embedded numbers numerically (2 before 10).

    gallery-dl names FANBOX files "{id}_{num}" with an unpadded num, so a
    plain lexical sort would send page 10 before page 2 in posts with
    11 or more images.
    """
    parts = re.split(r"(\d+)", str(name).casefold())
    # Compare digit runs by (length, digits) instead of int(): a crafted
    # filename with thousands of digits must not trip Python's int-string
    # conversion limit (or waste time on a huge integer).
    return tuple(
        (0, len(part.lstrip("0")) or 1, part.lstrip("0") or "0")
        if part.isdigit() else (1, 0, part)
        for part in parts
    )


def sidecar_is_cover_image(data: object) -> bool:
    """True if a gallery-dl metadata sidecar marks the file as a cover.

    FANBOX yields the post's cover image first (isCoverImage) and Fantia
    yields the post thumbnail first (content_category == "thumb"); both
    duplicate the post body, so the bot drops them when body media exists.
    """
    if not isinstance(data, dict):
        return False
    return data.get("isCoverImage") is True or data.get("content_category") == "thumb"


def chunk_attachments(items: list, size: int = DISCORD_MAX_ATTACHMENTS_PER_MESSAGE) -> list[list]:
    """Split attachments into Discord-sized groups, preserving order.

    Discord accepts at most 10 attachments per message, so posts with more
    files are sent as several sequential messages instead of failing.
    """
    if size <= 0:
        raise ValueError("chunk size must be positive")
    return [items[start:start + size] for start in range(0, len(items), size)]


def chunk_attachments_by_size(
    sizes: list[int],
    *,
    max_count: int = DISCORD_MAX_ATTACHMENTS_PER_MESSAGE,
    max_total_bytes: int | None = None,
) -> list[list[int]]:
    """Group attachment indexes by count *and* cumulative size.

    Splitting by count alone can put e.g. ten near-limit files in one
    Discord request. Each returned batch holds at most ``max_count``
    indexes whose sizes sum to at most ``max_total_bytes`` (when given);
    a single file larger than the total cap still gets its own batch so
    callers that already validated/compressed it are not stuck.
    """
    if max_count <= 0:
        raise ValueError("max_count must be positive")
    if max_total_bytes is not None and max_total_bytes <= 0:
        raise ValueError("max_total_bytes must be positive")
    batches: list[list[int]] = []
    current: list[int] = []
    current_total = 0
    for index, raw_size in enumerate(sizes):
        size = max(0, int(raw_size))
        if current and (
            len(current) >= max_count
            or (max_total_bytes is not None and current_total + size > max_total_bytes)
        ):
            batches.append(current)
            current = []
            current_total = 0
        current.append(index)
        current_total += size
    if current:
        batches.append(current)
    return batches


def sum_file_sizes(paths: list[str | Path]) -> int:
    """Total size of existing files; missing files count as 0."""
    total = 0
    for path in paths:
        try:
            total += Path(path).stat().st_size
        except OSError:
            continue
    return total


def load_json_file_capped(path: str | Path, max_bytes: int = 5 * 1024 * 1024) -> object:
    """Load a JSON file, refusing oversized (extractor-written) sidecars.

    Raises ValueError for oversized/invalid content and OSError for
    unreadable files, matching the callers' existing except clauses.
    """
    target = Path(path)
    if target.stat().st_size > max_bytes:
        raise ValueError(f"JSON file too large: {target.name}")
    with target.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"JSON file too large: {target.name}")
    return json.loads(raw.decode("utf-8"))


def upload_fingerprint(
    filenames: list[str], sizes: list[int], batch_lengths: list[int],
    context: str = "",
) -> str:
    """Stable fingerprint of one multi-batch upload plan.

    Persisted alongside the sent-file count so a retried job only skips
    batches when the file set and batch boundaries are unchanged.
    ``context`` (the target channel id) keeps a repost into a different
    channel from skipping batches that were only posted elsewhere.
    """
    payload = json.dumps(
        [str(context), list(filenames), [int(size) for size in sizes],
         list(batch_lengths)],
        ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def extract_x_urls(text: str, limit: int = MAX_URLS_PER_MESSAGE) -> list[tuple[str, str]]:
    """Extract unique valid X status URLs from a Discord message, preserving order."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    found: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for match in _URL_CANDIDATE_RE.finditer(text or ""):
        normalized = normalize_x_url(match.group(0))
        if normalized is None:
            continue
        url, status_id = normalized
        if status_id not in seen_ids:
            seen_ids.add(status_id)
            found.append((url, status_id))
            if len(found) >= limit:
                break
    return found


def positive_int(value: object, default: int) -> int:
    try:
        converted = int(value)  # type: ignore[arg-type]
        return converted if converted > 0 else default
    except (TypeError, ValueError):
        return default


def mb_to_bytes(mb: float) -> int:
    return int(mb * 1024 * 1024)


def file_size_bytes(path: str | Path) -> int:
    return Path(path).stat().st_size


class DedupStore:
    """SQLite-backed post deduplication. Failed jobs may be retried; success is permanent."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=15)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                status_id TEXT PRIMARY KEY,
                source_message_id TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at REAL NOT NULL,
                detail TEXT
            )"""
        )
        # Multi-batch upload progress (sent-file count + plan fingerprint)
        # lets a retried job resume after the batches already posted
        # instead of duplicating them. Added by migration so existing
        # state.sqlite3 files keep working.
        columns = {
            row[1] for row in self.connection.execute("PRAGMA table_info(jobs)")
        }
        if "upload_progress" not in columns:
            self.connection.execute(
                "ALTER TABLE jobs ADD COLUMN upload_progress TEXT"
            )
        # Queued/processing records cannot be resumed after a hard process exit.
        self.connection.execute(
            "UPDATE jobs SET status='failed', detail='Previous process ended before completion', updated_at=? "
            "WHERE status IN ('queued', 'processing')",
            (time.time(),),
        )
        self.connection.commit()

    def claim(self, status_id: str, message_id: int | str, *, deduplicate_success: bool = True) -> bool:
        """Atomically claim a post unless it is already queued, active, or uploaded."""
        now = time.time()
        row = self.connection.execute(
            "SELECT status FROM jobs WHERE status_id=?", (str(status_id),)
        ).fetchone()
        if row and row[0] in {"queued", "processing"}:
            return False
        if row and row[0] == "success" and deduplicate_success:
            return False
        # Re-claiming after success (dedup disabled) is a fresh, intended
        # repost: forget upload progress. Re-claiming after failure keeps
        # it so already-posted batches are not duplicated on retry.
        clear_progress = bool(row and row[0] == "success")
        self.connection.execute(
            """INSERT INTO jobs(status_id, source_message_id, status, updated_at, detail)
               VALUES(?, ?, 'queued', ?, NULL)
               ON CONFLICT(status_id) DO UPDATE SET
                 source_message_id=excluded.source_message_id,
                 status='queued', updated_at=excluded.updated_at, detail=NULL,
                 upload_progress=CASE WHEN ? THEN NULL ELSE upload_progress END""",
            (str(status_id), str(message_id), now, 1 if clear_progress else 0),
        )
        self.connection.commit()
        return True

    def set_status(self, status_id: str, status: str, detail: str | None = None) -> None:
        if status not in {"queued", "processing", "success", "failed"}:
            raise ValueError(f"Unsupported job status: {status}")
        # Exception text can embed signed URLs / local paths; never store
        # it raw in the DB (it may be shared when debugging).
        safe_detail = redact_sensitive_text(detail or "")[:1000] or None
        self.connection.execute(
            "UPDATE jobs SET status=?, updated_at=?, detail=? WHERE status_id=?",
            (status, time.time(), safe_detail, str(status_id)),
        )
        self.connection.commit()

    def get_upload_progress(self, status_id: str, fingerprint: str) -> int:
        """Files already posted for this exact upload plan (0 if none)."""
        row = self.connection.execute(
            "SELECT upload_progress FROM jobs WHERE status_id=?",
            (str(status_id),),
        ).fetchone()
        if not row or not row[0]:
            return 0
        try:
            data = json.loads(row[0])
            if not isinstance(data, dict) or data.get("fingerprint") != fingerprint:
                return 0
            return max(0, int(data.get("sent_files", 0)))
        except (TypeError, ValueError):
            return 0

    def set_upload_progress(
        self, status_id: str, fingerprint: str, sent_files: int
    ) -> None:
        payload = json.dumps(
            {"fingerprint": fingerprint, "sent_files": max(0, int(sent_files))}
        )
        self.connection.execute(
            "UPDATE jobs SET upload_progress=?, updated_at=? WHERE status_id=?",
            (payload, time.time(), str(status_id)),
        )
        self.connection.commit()

    def clear_upload_progress(self, status_id: str) -> None:
        self.connection.execute(
            "UPDATE jobs SET upload_progress=NULL WHERE status_id=?",
            (str(status_id),),
        )
        self.connection.commit()

    def status_for(self, status_id: str) -> str | None:
        row = self.connection.execute(
            "SELECT status FROM jobs WHERE status_id=?", (str(status_id),)
        ).fetchone()
        return str(row[0]) if row else None

    def close(self) -> None:
        self.connection.close()


def write_config_json(path: Path, config: dict[str, object]) -> None:
    """Atomically save a serializable bot configuration JSON file.

    Runtime-only keys prefixed with an underscore are omitted. The temporary
    file is created beside config.json so os.replace remains atomic on Windows.
    The written file is read back before the function reports success.
    """
    destination = Path(path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    serializable = {key: value for key, value in config.items() if not key.startswith("_")}
    encoded = json.dumps(serializable, ensure_ascii=False, indent=2) + "\n"
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            prefix=destination.name + ".",
            suffix=".tmp",
            dir=destination.parent,
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())

        # On Windows, an antivirus scan or an editor briefly holding
        # config.json can make os.replace raise PermissionError; retry a
        # few times before giving up.
        last_error: PermissionError | None = None
        for _attempt in range(5):
            try:
                os.replace(temporary_path, destination)
                last_error = None
                break
            except PermissionError as exc:
                last_error = exc
                time.sleep(0.2)
        if last_error is not None:
            raise last_error
        temporary_path = None

        with destination.open("r", encoding="utf-8") as stream:
            persisted = json.load(stream)
        # Compare against the JSON round-trip of what was written, not the
        # in-memory object: JSON object keys are always strings, while the
        # runtime config uses int keys for channel-ID dictionaries
        # (display_settings.channels, deduplicate_posts_by_channel). A direct
        # comparison made every save fail verification once any per-channel
        # setting existed.
        if persisted != json.loads(encoded):
            raise OSError(f"config.json の保存後検証に失敗しました: {destination}")
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def sanitize_webhook_username(name: object) -> str:
    """Return a username Discord accepts for webhook posts (1-80 chars).

    Discord rejects webhook usernames containing "discord" or "clyde";
    replace those words so cloning a member with such a name cannot fail
    the whole copy. Empty or whitespace-only names fall back to "Clone".
    """
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip()
    cleaned = re.sub(r"discord", "d*scord", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"clyde", "c*yde", cleaned, flags=re.IGNORECASE)
    if not cleaned:
        cleaned = "Clone"
    return cleaned[:80]


def split_message_content(content: str, limit: int = 2000) -> list[str]:
    """Split message text into chunks of at most ``limit`` characters.

    Prefers breaking at the last newline (then space) before the limit so
    copied messages stay readable. Empty input returns an empty list.
    """
    text = str(content or "")
    if not text:
        return []
    if limit <= 0:
        raise ValueError("limit は正の整数にしてください")
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        window = rest[:limit]
        cut = window.rfind("\n")
        if cut < limit // 2:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
            chunks.append(rest[:cut])
            rest = rest[cut:]
        else:
            chunks.append(rest[:cut])
            rest = rest[cut + 1:]
    if rest:
        chunks.append(rest)
    return chunks


# ---------------------------------------------------------------------------
# Continuous server sync (/sync_add, /sync_remove, /sync_list)
#
# A sync mapping copies every new message from a source guild to the
# same-named channels of a target guild, through webhooks. The canonical
# config form is:
#   [{"source_guild_id": 111, "target_guild_id": 222,
#     "channels": {"<source_channel_id>": <target_channel_id>, ...}}]
# Channel keys are strings because JSON object keys always are.
# ---------------------------------------------------------------------------

_SYNC_SOURCE_GUILD_KEYS = ("source_guild_id", "source_server_id", "source_id", "from_guild_id", "from_server_id")
_SYNC_TARGET_GUILD_KEYS = ("target_guild_id", "target_server_id", "target_id", "to_guild_id", "to_server_id", "destination_guild_id")
_SYNC_CHANNEL_KEYS = ("channels", "channel_pairs", "channel_mappings", "channel_map", "pairs", "mappings")
_SYNC_SOURCE_CHANNEL_KEYS = ("source_channel_id", "source_id", "from_channel_id", "source")
_SYNC_TARGET_CHANNEL_KEYS = ("target_channel_id", "target_id", "to_channel_id", "target", "destination_channel_id")


def _sync_positive_id(value: object) -> int | None:
    """Return value as a positive Discord ID, or None if it is not one."""
    if isinstance(value, bool):
        return None
    try:
        converted = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return converted if converted > 0 else None


def _sync_first_id(mapping: dict, keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key in mapping:
            found = _sync_positive_id(mapping.get(key))
            if found is not None:
                return found
    return None


def _normalize_sync_channels(value: object) -> dict[str, int]:
    """Normalize channel pairs from dict or list form; drop invalid pairs."""
    pairs: dict[str, int] = {}

    def add(source: object, target: object) -> None:
        source_id = _sync_positive_id(source)
        target_id = _sync_positive_id(target)
        if source_id is None or target_id is None or source_id == target_id:
            return
        pairs.setdefault(str(source_id), target_id)

    if isinstance(value, dict):
        for source, target in value.items():
            add(source, target)
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                add(
                    _sync_first_id(item, _SYNC_SOURCE_CHANNEL_KEYS),
                    _sync_first_id(item, _SYNC_TARGET_CHANNEL_KEYS),
                )
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                add(item[0], item[1])
    return pairs


def normalize_sync_mappings(value: object) -> list[dict[str, object]]:
    """Validate ``sync_mappings`` from config.json without ever raising.

    Older builds stored the same information under slightly different key
    names (``source_server_id``, ``channel_pairs`` as a list of pairs, a
    dict keyed by source guild, ...). Those forms are accepted and
    rewritten to the canonical form so an existing config keeps working.
    Anything unrecognized is dropped instead of crashing startup; the
    admin can re-run /sync_add to recreate a dropped mapping.
    """
    entries: list[object] = []
    if isinstance(value, (list, tuple)):
        entries = list(value)
    elif isinstance(value, dict):
        # {"<source_guild_id>": {...}, ...} or a single mapping object.
        if _sync_first_id(value, _SYNC_SOURCE_GUILD_KEYS) is not None:
            entries = [value]
        else:
            for key, item in value.items():
                if isinstance(item, dict):
                    merged = dict(item)
                    merged.setdefault("source_guild_id", key)
                    entries.append(merged)

    normalized: list[dict[str, object]] = []
    by_guild_pair: dict[tuple[int, int], dict[str, object]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source_guild_id = _sync_first_id(entry, _SYNC_SOURCE_GUILD_KEYS)
        target_guild_id = _sync_first_id(entry, _SYNC_TARGET_GUILD_KEYS)
        if source_guild_id is None or target_guild_id is None:
            continue
        if source_guild_id == target_guild_id:
            continue
        channels: dict[str, int] = {}
        for key in _SYNC_CHANNEL_KEYS:
            if key in entry:
                channels = _normalize_sync_channels(entry.get(key))
                if channels:
                    break
        if not channels:
            continue
        existing = by_guild_pair.get((source_guild_id, target_guild_id))
        if existing is None:
            mapping: dict[str, object] = {
                "source_guild_id": source_guild_id,
                "target_guild_id": target_guild_id,
                "channels": dict(channels),
            }
            by_guild_pair[(source_guild_id, target_guild_id)] = mapping
            normalized.append(mapping)
        else:
            merged_channels = existing["channels"]
            assert isinstance(merged_channels, dict)
            for source_channel, target_channel in channels.items():
                merged_channels.setdefault(source_channel, target_channel)
    return normalized


def _sync_channel_key(descriptor: dict) -> tuple[str, str]:
    category = str(descriptor.get("category") or "").strip().lower()
    name = str(descriptor.get("name") or "").strip().lower()
    return (category, name)


def build_sync_channel_pairs(
    source_channels: list[dict],
    target_channels: list[dict],
) -> tuple[dict[str, int], list[str]]:
    """Pair same-named channels (category name + channel name).

    Descriptors are ``{"id", "name", "category", "position",
    "category_position"}`` dicts so this stays testable without Discord
    objects. Duplicate names pair up in position order, mirroring
    /clone_server. Returns ``(channels, unmatched_target_names)`` where
    ``channels`` maps source channel ID (string) to target channel ID.
    """

    def sort_key(descriptor: dict) -> tuple[int, int]:
        try:
            category_position = int(descriptor.get("category_position", -1))
        except (TypeError, ValueError):
            category_position = -1
        try:
            position = int(descriptor.get("position", 0))
        except (TypeError, ValueError):
            position = 0
        return (category_position, position)

    sources_by_key: dict[tuple[str, str], list[dict]] = {}
    for descriptor in sorted(source_channels, key=sort_key):
        if _sync_positive_id(descriptor.get("id")) is None:
            continue
        sources_by_key.setdefault(_sync_channel_key(descriptor), []).append(descriptor)

    channels: dict[str, int] = {}
    unmatched: list[str] = []
    for descriptor in sorted(target_channels, key=sort_key):
        target_id = _sync_positive_id(descriptor.get("id"))
        if target_id is None:
            continue
        candidates = sources_by_key.get(_sync_channel_key(descriptor))
        if candidates:
            source_id = _sync_positive_id(candidates.pop(0).get("id"))
            if source_id is not None and source_id != target_id:
                channels.setdefault(str(source_id), target_id)
                continue
        unmatched.append(str(descriptor.get("name") or target_id))
    return channels, unmatched


def sync_target_channel_ids(
    mappings: list[dict[str, object]],
    guild_id: int | None,
    channel_id: int | None,
) -> list[int]:
    """Target channel IDs a message in (guild_id, channel_id) syncs to."""
    if guild_id is None or channel_id is None:
        return []
    targets: list[int] = []
    for mapping in mappings or []:
        if mapping.get("source_guild_id") != guild_id:
            continue
        channels = mapping.get("channels")
        if not isinstance(channels, dict):
            continue
        target_id = _sync_positive_id(channels.get(str(channel_id)))
        if target_id is not None and target_id != channel_id and target_id not in targets:
            targets.append(target_id)
    return targets


def is_sync_target_channel(
    mappings: list[dict[str, object]],
    guild_id: int | None,
    channel_id: int | None,
) -> bool:
    """True if the channel receives synced copies (loop prevention).

    Messages posted in a target channel are never forwarded, so a copy
    can never bounce back or chain into another mapping.
    """
    if guild_id is None or channel_id is None:
        return False
    for mapping in mappings or []:
        if mapping.get("target_guild_id") != guild_id:
            continue
        channels = mapping.get("channels")
        if isinstance(channels, dict) and channel_id in channels.values():
            return True
    return False


def decide_sync_action(
    *,
    has_sync_targets: bool,
    in_sync_target_channel: bool,
    is_own_message: bool,
    is_system_message: bool,
    conversion_will_run: bool,
) -> str:
    """Decide what continuous sync does with a new source message.

    Returns "ignore", "forward" (copy it now), or "hold" (wait for the
    link conversion result). The bot's own messages (progress/failure
    notices) are never synced; converted posts are synced separately
    once conversion finishes. Other bots' and webhooks' messages are
    forwarded like human messages.
    """
    if not has_sync_targets or in_sync_target_channel:
        return "ignore"
    if is_own_message or is_system_message:
        return "ignore"
    if conversion_will_run:
        return "hold"
    return "forward"


def resolve_held_sync_action(
    *,
    expected: int,
    queued: int,
    successes: int,
    converted_count: int,
) -> str:
    """Decide what to sync after a held link message was converted.

    All links converted: sync only the converted posts (the original
    link message is deleted on success, so syncing it too would leave a
    bare link next to the media). Some links failed and the original
    stays: sync the original so no link is lost, plus any converted
    posts that did succeed.
    """
    if expected > 0 and queued == expected and successes == expected:
        return "converted_only" if converted_count > 0 else "original_only"
    if converted_count > 0:
        return "original_and_converted"
    return "original_only"


def can_read_source_channel(
    *,
    is_member: bool,
    view_channel: bool,
    read_message_history: bool,
    is_guild_owner: bool = False,
    is_administrator: bool = False,
) -> bool:
    """Decide whether a user may copy from a source channel.

    The invoking user must belong to the source guild and be able to
    view the channel and read its history there. Guild owners and
    administrators bypass channel permission overwrites in Discord
    (``permissions_for`` already reports every permission for them),
    so they pass as long as they are members. Non-members never pass,
    even if stale permission flags say otherwise.
    """
    if not is_member:
        return False
    if is_guild_owner or is_administrator:
        return True
    return bool(view_channel and read_message_history)


def partition_channel_pairs_by_readable(
    pairs: dict[str, int],
    readable_source_ids: object,
) -> tuple[dict[str, int], int]:
    """Split source->target channel pairs by source readability.

    ``readable_source_ids`` is any container of source channel IDs
    (ints or numeric strings) the invoking user can read. Returns
    ``(kept_pairs, excluded_count)``; excluded channels are reported
    by count only so their names never leak to a user who cannot
    see them.
    """
    readable: set[int] = set()
    try:
        iterator = iter(readable_source_ids)  # type: ignore[arg-type]
    except TypeError:
        iterator = iter(())
    for value in iterator:
        channel_id = _sync_positive_id(value)
        if channel_id is not None:
            readable.add(channel_id)
    kept: dict[str, int] = {}
    excluded = 0
    for source_id, target_id in (pairs or {}).items():
        parsed = _sync_positive_id(source_id)
        if parsed is not None and parsed in readable:
            kept[str(parsed)] = target_id
        else:
            excluded += 1
    return kept, excluded


PLACEHOLDER_TOKENS = frozenset({
    "PASTE_YOUR_DISCORD_BOT_TOKEN_HERE",
    # Earlier .env.example placeholder; treat as unset too so a copied
    # but unedited .env is reported as 未設定 instead of login failure.
    "your-discord-bot-token-here",
})


def is_placeholder_token(value: object) -> bool:
    """True when a token value is empty or still an .env.example placeholder."""
    return not str(value or "").strip() or str(value).strip() in PLACEHOLDER_TOKENS


# Quoted Windows path first (may contain spaces), then unquoted paths.
_QUOTED_WINDOWS_PATH_RE = re.compile(
    r"""(['"])(?:[A-Za-z]:[\\/]|\\\\)[^'"]*\1"""
)
_WINDOWS_PATH_RE = re.compile(
    r"(?:\b[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|]+"
)
# Unquoted UNC path with spaces in folder names, e.g.
# \\server\share\a b\c.mp4 : the general pattern stops at the first
# space, leaving "b\c.mp4" behind. Middle segments may contain spaces
# (each is terminated by the next separator); the final segment may
# contain one space only when it ends in a file extension, so normal
# prose after the path ("...c.mp4 retry later") is not swallowed.
# Tradeoff: a final folder segment with spaces and no extension
# (\\server\share\my folder) still leaves its tail behind.
_UNC_SPACE_PATH_RE = re.compile(
    r"\\\\[^\s\\/'\"<>|:]+(?:\\[^\\/'\"<>|:\r\n]+?)*"
    r"\\[^\s\\/'\"<>|:]+(?: [^\s\\/'\"<>|:]+\.[A-Za-z0-9]{1,10})?"
)
_UNIX_HOME_PATH_RE = re.compile(
    r"(?:/(?:home|Users)/[^\s\"'<>|]+|~[A-Za-z0-9_.-]*/[^\s\"'<>|]*)"
)

# Unquoted C:\\Users\\<name with spaces>\\... : the general Windows path
# pattern stops at the first space, leaving "Smith\\bot\\..." behind.
# Mask the user segment (spaces included, up to the next separator) first;
# the general pattern then collapses the whole path to [path].
_WINDOWS_USER_SEGMENT_RE = re.compile(
    r"(?i)([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\r\n\"'<>|]+"
)
_AUTHORIZATION_RE = re.compile(
    r"(?i)(\bauthorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s&,;]+"
    r"|((?i:\bauthorization)\s*[:=]\s*)[^\s&,;]+"
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(\b(?:ct0|auth_token|oauth_token|access_token|refresh_token"
    r"|pixiv_refresh_token|discord_bot_token|client_secret|api_key|apikey"
    r"|token|password|secret|signature|sig|auth|credential)\s*[:=]\s*)[^&\s,;]+"
)
# A Cookie/Set-Cookie header carries many pairs; masking only the first
# pair (the generic secret pattern) leaves the rest of the session.
_COOKIE_HEADER_RE = re.compile(
    r"(?i)(\b(?:set-cookie|cookie)['\"]?\s*[:=]\s*)"
    r"(?:'[^'\r\n]*'|\"[^\"\r\n]*\"[^\r\n]*|[^\r\n]+)"
)
# Signed CDN/API URLs carry credentials in query parameters whose names
# the generic pattern does not cover (sig, X-Amz-Signature, Discord's hm).
_SIGNED_PARAM_RE = re.compile(
    r"(?i)([?&](?:sig|signature|x-amz-[a-z0-9-]+|x-goog-[a-z0-9-]+|auth|key"
    r"|hm|access_token|token|api_key|apikey|password|secret|credential|policy)=)"
    r"[^&\s\"'<>]+"
)
_URL_USERINFO_RE = re.compile(r"(?i)(https?://)[^/\s@\"'<>]+@")
# Discord webhook URLs embed the webhook token as a path segment.
_WEBHOOK_URL_RE = re.compile(
    r"(?i)(discord(?:app)?\.com/api/webhooks/\d+/)[A-Za-z0-9._-]+"
)


def redact_sensitive_text(text: object) -> str:
    """Mask token-like values and local filesystem paths in error text.

    Used before any exception detail is shown in Discord, so a raw
    ``OSError`` cannot leak the Windows username or folder layout of
    the PC running the bot. Full detail stays in the local log.
    """
    message = str(text or "")
    message = re.sub(
        r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+", r"\1[REDACTED]", message
    )
    message = _AUTHORIZATION_RE.sub(
        lambda m: (m.group(1) or m.group(2)) + "[REDACTED]", message
    )
    message = _COOKIE_HEADER_RE.sub(r"\1[REDACTED]", message)
    message = _SECRET_VALUE_RE.sub(r"\1[REDACTED]", message)
    message = _SIGNED_PARAM_RE.sub(r"\1[REDACTED]", message)
    message = _URL_USERINFO_RE.sub(r"\1[REDACTED]@", message)
    message = _WEBHOOK_URL_RE.sub(r"\1[REDACTED]", message)
    message = _WINDOWS_USER_SEGMENT_RE.sub(r"\1[user]", message)
    message = _QUOTED_WINDOWS_PATH_RE.sub("[path]", message)
    message = _UNC_SPACE_PATH_RE.sub("[path]", message)
    message = _WINDOWS_PATH_RE.sub("[path]", message)
    message = _UNIX_HOME_PATH_RE.sub("[path]", message)
    return message
