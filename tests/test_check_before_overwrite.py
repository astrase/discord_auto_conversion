import io
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest import mock

import check_before_overwrite
from check_before_overwrite import commands_in, inspect_zip

EXPECTED_COMMANDS = {
    "convert_channel_add",
    "convert_channel_remove",
    "convert_channel_list",
    "display_profile_list",
    "display_profile_create",
    "display_profile_set",
    "display_items_set",
    "duplicate_skip_set",
    "duplicate_skip_status",
    "duplicate_skip_reset",
    "clone_channel",
    "clone_server",
    "sync_add",
    "sync_remove",
    "sync_list",
}


class CommandsInTests(unittest.TestCase):
    def test_bot_py_registers_exactly_the_known_15_commands(self):
        bot_py = Path(__file__).resolve().parent.parent / "bot.py"
        found = commands_in(bot_py.read_text(encoding="utf-8"))
        self.assertEqual(found, EXPECTED_COMMANDS)

    def test_setting_name_is_not_a_command(self):
        text = 'x = Foo(setting_name="deduplicate_posts_by_channel")\n'
        self.assertEqual(commands_in(text), set())

    def test_tuple_table_rows_are_detected(self):
        text = (
            "commands = (\n"
            '    ("display_profile_list", "表示プロファイルを表示します", list_profiles),\n'
            '    ("duplicate_skip_set", "重複スキップを設定します", set_duplicate_skip),\n'
            ")\n"
            "for name, description, callback in commands:\n"
            "    tree.add_command(Command(name=name, description=description,"
            " callback=callback))\n"
        )
        self.assertEqual(
            commands_in(text), {"display_profile_list", "duplicate_skip_set"}
        )

    def test_unrelated_tuples_are_not_commands(self):
        text = 'suffixes = (".part", ".ytdl", ".temp")\nkeys = ("title", "description", "uploader")\n'
        self.assertEqual(commands_in(text), set())

    def test_removed_tuple_command_is_reported_as_missing(self):
        current = (
            'commands = (("display_items_set", "表示項目を設定します", set_items),)\n'
        )
        new = "commands = ()\n"
        self.assertEqual(commands_in(current) - commands_in(new),
                         {"display_items_set"})

    def test_unparseable_source_falls_back_to_regex(self):
        text = (
            'Command(name="clone_channel", callback=clone_channel)\n'
            'Foo(setting_name="deduplicate_posts_by_channel")\n'
            'commands = (("sync_list", "同期設定を表示します", sync_list),)\n'
            "def broken(:\n"
        )
        self.assertEqual(commands_in(text), {"clone_channel", "sync_list"})


def make_zip(entries) -> zipfile.ZipFile:
    """In-memory zip from (name, data) pairs or ready ZipInfo objects."""
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate-entry warning
        with zipfile.ZipFile(buffer, "w") as archive:
            for entry in entries:
                if isinstance(entry, zipfile.ZipInfo):
                    archive.writestr(entry, b"target")
                else:
                    archive.writestr(entry[0], entry[1])
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


class InspectZipTests(unittest.TestCase):
    def test_clean_zip(self):
        with make_zip([("bot.py", b"x = 1"), ("bot_core.py", b"y = 2")]) as z:
            problems, bot_entry = inspect_zip(z)
        self.assertEqual(problems, [])
        self.assertEqual(bot_entry, "bot.py")

    def test_duplicate_entry(self):
        with make_zip([("bot.py", b"a"), ("bot.py", b"b")]) as z:
            problems, _ = inspect_zip(z)
        self.assertTrue(any("重複" in p for p in problems), problems)
        # Windows extraction is case-insensitive: these collide too.
        with make_zip([("bot.py", b"a"), ("Bot.py", b"b")]) as z:
            problems, _ = inspect_zip(z)
        self.assertTrue(any("重複" in p for p in problems), problems)

    def test_traversal_and_absolute_entries(self):
        for name in ("../evil.py", "..\\evil.py", "sub/../../evil.py",
                     "/evil.py", "C:/evil.py"):
            with self.subTest(name=name):
                with make_zip([("bot.py", b"a"), (name, b"b")]) as z:
                    problems, _ = inspect_zip(z)
                self.assertTrue(any("危険なパス" in p for p in problems),
                                problems)

    def test_secret_and_config_files(self):
        for name in (".env", ".env.local", "sub/config.json", "key.pem",
                     "cookies.txt", "state.sqlite3", "id_rsa"):
            with self.subTest(name=name):
                with make_zip([("bot.py", b"a"), (name, b"b")]) as z:
                    problems, _ = inspect_zip(z)
                self.assertTrue(any("秘密" in p for p in problems), problems)

    def test_oversized_total_and_bot_py(self):
        with mock.patch.object(
                check_before_overwrite, "MAX_TOTAL_UNCOMPRESSED_BYTES", 10):
            with make_zip([("bot.py", b"x" * 20)]) as z:
                problems, _ = inspect_zip(z)
        self.assertTrue(any("大きすぎる" in p for p in problems), problems)
        with mock.patch.object(check_before_overwrite, "MAX_BOT_PY_BYTES", 5):
            with make_zip([("bot.py", b"x" * 20)]) as z:
                problems, _ = inspect_zip(z)
        self.assertTrue(any("bot.py が大きすぎる" in p for p in problems),
                        problems)

    def test_symlink_file_and_directory_entries(self):
        for name in ("link.py", "link/"):
            with self.subTest(name=name):
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o120777 << 16
                with make_zip([("bot.py", b"a"), info]) as z:
                    problems, _ = inspect_zip(z)
                self.assertTrue(any("symlink" in p for p in problems),
                                problems)

    def test_nested_bot_py_selection(self):
        with make_zip([("pkg/bot.py", b"a")]) as z:
            problems, bot_entry = inspect_zip(z)
        self.assertEqual(problems, [])
        self.assertEqual(bot_entry, "pkg/bot.py")
        with make_zip([("a/bot.py", b"a"), ("b/bot.py", b"b")]) as z:
            problems, bot_entry = inspect_zip(z)
        self.assertIsNone(bot_entry)
        self.assertTrue(any("曖昧" in p for p in problems), problems)
        # A root bot.py wins over nested copies.
        with make_zip([("bot.py", b"a"), ("pkg/bot.py", b"b")]) as z:
            problems, bot_entry = inspect_zip(z)
        self.assertEqual(problems, [])
        self.assertEqual(bot_entry, "bot.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)
