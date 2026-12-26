#!/usr/bin/env python3
"""上書きzipを適用する前に、消えるスラッシュコマンドがないか確認する。

使い方（Botフォルダで実行）:
    python check_before_overwrite.py discord_auto_conversion_fantia_fanbox.zip

やること:
  1. 現在の bot.py / bot_core.py / config.json を backup-日時/ にコピー（.env は触らない）
  2. 現在の bot.py と zip 内 bot.py のスラッシュコマンド名を比較
  3. zip に config.json / .env が入っていたら警告（設定を上書きしてしまうため）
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
    backup_dir.mkdir(exist_ok=True)
    backed = []
    for name in ("bot.py", "bot_core.py", "config.json"):
        src = bot_dir / name
        if src.exists():
            shutil.copy2(src, backup_dir / name)
            backed.append(name)
    print(f"バックアップ: {backup_dir} （{', '.join(backed) or '対象なし'}）")

    # 2. zip の中身チェック
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        risky = [n for n in names if Path(n).name in ("config.json", ".env")]
        if risky:
            print(f"警告: zip に設定ファイルが入ってる: {risky} → 上書きすると今の設定が消える")
        else:
            print("zip内チェック: config.json / .env は入っていない（設定は上書きされない）")
        bot_entries = [n for n in names if Path(n).name == "bot.py"]
        if not bot_entries:
            print("NG: zip の中に bot.py がない")
            return 2
        new_text = z.read(bot_entries[0]).decode("utf-8", errors="replace")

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
