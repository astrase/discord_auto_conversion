#!/usr/bin/env python3
"""上書きzipを適用する前に、消えるスラッシュコマンドがないか確認する。

使い方（Botフォルダで実行）:
    python check_before_overwrite.py discord_auto_conversion_fantia_fanbox.zip

やること:
  1. 現在の bot.py / bot_core.py / config.json を backup-日時/ にコピー（.env は触らない）
  2. 現在の bot.py と zip 内 bot.py のスラッシュコマンド名を比較
  3. zip に config.json / .env 等の秘密・設定ファイル、パストラバーサルや
     symlink、重複エントリが入っていたら終了コード 1 で止まる
  4. 消えるコマンドがあれば終了コード 1 で止まる目安にする
"""
import ast
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

_COMMAND_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# Fallback for source that does not parse: word-boundary name="..." (so
# setting_name="..." is not picked up) plus tuple-table registrations
# ("command_name", "日本語の説明", callback).
_COMMAND_KWARG_RE = re.compile(
    r"""(?<![A-Za-z0-9_])name\s*=\s*["']([a-z][a-z0-9_]*)["']"""
)
_COMMAND_TUPLE_RE = re.compile(
    r"""\(\s*["']([a-z][a-z0-9_]*)["']\s*,\s*["'][^"']*[^\x00-\x7f][^"']*["']\s*,\s*[A-Za-z_]"""
)

# Bounds so checking an untrusted zip cannot itself exhaust memory/disk
# expectations: this script only reads bot.py, but a zip bomb or a huge
# entry list is a sign the archive is not a normal update zip.
MAX_ZIP_ENTRIES = 10000
MAX_BOT_PY_BYTES = 10 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
_SENSITIVE_BASENAMES = {
    "config.json", ".env", "cookies.txt", "state.sqlite3",
}
_SENSITIVE_SUFFIXES = (".pem", ".key")


def normalize_entry_name(name: str) -> str:
    """Normalize a zip entry name to forward-slash form for checks.

    Windows extractors treat backslashes as separators too, so
    ``..\\bot.py`` must be seen as a traversal entry on every OS.
    """
    normalized = str(name).replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _is_sensitive_entry(normalized: str) -> bool:
    basename = normalized.rsplit("/", 1)[-1].lower()
    return (
        basename in _SENSITIVE_BASENAMES
        or basename.startswith(".env.")
        or basename.startswith("id_rsa")
        or basename.endswith(_SENSITIVE_SUFFIXES)
    )


def inspect_zip(z: zipfile.ZipFile) -> tuple[list[str], str | None]:
    """Return (problems, bot_py_entry_name) for an update zip.

    Problems are reasons not to apply the zip as-is: traversal or
    absolute entries, symlinks, duplicate names (the extractor would
    keep the last copy, which may not be the one checked here),
    sensitive files that would overwrite settings/secrets, and size
    bounds. The bot.py entry checked is the root one when present;
    multiple bot.py entries without a root one are ambiguous.
    """
    infos = z.infolist()
    problems: list[str] = []
    if len(infos) > MAX_ZIP_ENTRIES:
        problems.append(f"zipのエントリ数が多すぎる ({len(infos)}件)")
    total_uncompressed = sum(max(0, info.file_size) for info in infos)
    if total_uncompressed > MAX_TOTAL_UNCOMPRESSED_BYTES:
        problems.append(
            f"zipの展開後サイズが大きすぎる ({total_uncompressed // 1048576} MiB)"
        )
    seen: set[str] = set()
    bot_entries: list[str] = []
    for info in infos:
        normalized = normalize_entry_name(info.filename)
        # Unix symlink entries carry the file type in external_attr.
        # Check before skipping directories: a symlink directory entry
        # would redirect later entries under it during extraction.
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            problems.append(f"symlinkエントリ: {normalized}")
        if not normalized or normalized.endswith("/"):
            continue
        # Windows extraction is case-insensitive, so Bot.py/bot.py also
        # collide even though the zip stores both.
        if normalized.casefold() in seen:
            problems.append(f"重複エントリ: {normalized}")
        seen.add(normalized.casefold())
        parts = normalized.split("/")
        if (
            normalized.startswith("/")
            or ".." in parts
            or (len(normalized) >= 2 and normalized[1] == ":")
        ):
            problems.append(f"危険なパス: {info.filename}")
        if _is_sensitive_entry(normalized):
            problems.append(f"設定/秘密ファイルが入っている: {normalized}")
        if parts[-1] == "bot.py":
            bot_entries.append(info.filename)
            if info.file_size > MAX_BOT_PY_BYTES:
                problems.append(f"bot.py が大きすぎる ({info.file_size} bytes)")
    bot_entry: str | None = None
    root_entries = [
        name for name in bot_entries if normalize_entry_name(name) == "bot.py"
    ]
    if root_entries:
        bot_entry = root_entries[0]
    elif len(bot_entries) == 1:
        bot_entry = bot_entries[0]
    elif len(bot_entries) > 1:
        problems.append(f"bot.py が複数あってどれが本体か曖昧: {bot_entries}")
    return problems, bot_entry


def _is_command_tuple(node: ast.AST) -> str | None:
    """Return the command name if node is a registration-table row.

    Rows look like ("display_profile_list", "日本語の説明", list_profiles):
    a command-like name, a Japanese description, and a callable name.
    Other 3-tuples in bot.py (e.g. (".part", ".ytdl", ...)) do not match.
    """
    if not isinstance(node, ast.Tuple) or len(node.elts) != 3:
        return None
    name_node, desc_node, callback_node = node.elts
    if not (
        isinstance(name_node, ast.Constant)
        and isinstance(name_node.value, str)
        and _COMMAND_NAME_RE.match(name_node.value)
        and isinstance(desc_node, ast.Constant)
        and isinstance(desc_node.value, str)
        and any(ord(ch) > 127 for ch in desc_node.value)
        and isinstance(callback_node, ast.Name)
    ):
        return None
    return name_node.value


def commands_in(text: str) -> set:
    """Extract slash-command names registered in bot.py source.

    Covers both registration styles: Command(name="...") calls and
    tuple tables looped into Command(name=name, ...). Parsing with ast
    avoids false positives such as setting_name="...".
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set(_COMMAND_KWARG_RE.findall(text)) | set(
            _COMMAND_TUPLE_RE.findall(text)
        )
    found: set = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            func_name = (
                func.attr if isinstance(func, ast.Attribute)
                else func.id if isinstance(func, ast.Name)
                else None
            )
            if func_name == "Command":
                for keyword in node.keywords:
                    if (
                        keyword.arg == "name"
                        and isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)
                        and _COMMAND_NAME_RE.match(keyword.value.value)
                    ):
                        found.add(keyword.value.value)
        else:
            name = _is_command_tuple(node)
            if name is not None:
                found.add(name)
    return found


def main() -> int:
    if len(sys.argv) < 2:
        print("使い方: python check_before_overwrite.py <上書きzipのパス> [Botフォルダ]")
        return 2
    zip_path = Path(sys.argv[1])
    bot_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.cwd()
    current_py = bot_dir / "bot.py"
    if not current_py.exists():
        print(f"NG: {current_py} が見つからない。Botフォルダで実行するか、第2引数で指定して。")
        return 2
    if not zip_path.exists():
        print(f"NG: zip が見つからない: {zip_path}")
        return 2

    # 1. バックアップ（.env は秘密情報なのでコピー対象にしない）
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = bot_dir / f"backup-{stamp}"
    for suffix in range(2, 100):
        try:
            backup_dir.mkdir(exist_ok=False)
            break
        except FileExistsError:
            backup_dir = bot_dir / f"backup-{stamp}-{suffix}"
    else:
        print("NG: バックアップフォルダーを作成できない")
        return 2
    backed = []
    for name in ("bot.py", "bot_core.py", "config.json"):
        src = bot_dir / name
        if src.exists():
            shutil.copy2(src, backup_dir / name)
            backed.append(name)
    print(f"バックアップ: {backup_dir} （{', '.join(backed) or '対象なし'}）")

    # 2. zip の中身チェック
    try:
        with zipfile.ZipFile(zip_path) as z:
            problems, bot_entry = inspect_zip(z)
            if problems:
                for problem in problems:
                    print(f"★ zip内チェックNG: {problem}")
                print("このzipはそのまま上書き適用しないで。内容を確認して。")
                return 1
            print("zip内チェック: 設定/秘密ファイル・危険なパス・重複エントリなし")
            if bot_entry is None:
                print("NG: zip の中に bot.py がない")
                return 2
            new_text = z.read(bot_entry).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, RuntimeError, OSError):
        # RuntimeError: e.g. an encrypted bot.py entry.
        print(f"NG: zipとして読めない: {zip_path}")
        return 2

    # 3. コマンド比較
    current = commands_in(current_py.read_text(encoding="utf-8", errors="replace"))
    new = commands_in(new_text)
    removed = sorted(current - new)
    added = sorted(new - current)
    print(f"現在のコマンド ({len(current)}): {', '.join(sorted(current)) or 'なし'}")
    print(f"zip側のコマンド ({len(new)}): {', '.join(sorted(new)) or 'なし'}")
    if added:
        print(f"増えるコマンド: {', '.join(added)}")
    if removed:
        print(f"★ 消えるコマンド: {', '.join(removed)}")
        print("このまま上書きすると上記の機能が消える。適用を止めて確認して。")
        return 1
    print("消えるコマンド: なし → 上書きして大丈夫")
    return 0


if __name__ == "__main__":
    sys.exit(main())
