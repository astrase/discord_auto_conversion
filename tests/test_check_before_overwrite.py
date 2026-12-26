import unittest
from pathlib import Path

from check_before_overwrite import commands_in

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
