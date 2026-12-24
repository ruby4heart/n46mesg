import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autostart


@unittest.skipUnless(os.name == "nt", "needs the Windows registry")
class AutostartTests(unittest.TestCase):
    KEY = r"Software\sakamichimsg-test"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.link = Path(self.folder.name) / autostart.OLD_LINK
        for name, value in (
            ("RUN_KEY", self.KEY + r"\Run"),
            ("APPROVED_KEY", self.KEY + r"\Approved"),
            ("_old_link", lambda: self.link),
        ):
            patcher = patch.object(autostart, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.remove_keys)

    def remove_keys(self):
        import winreg

        for name in (r"\Run", r"\Approved\Run", r"\Approved\StartupFolder", r"\Approved", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.KEY + name)
            except OSError:
                pass

    def write(self, key, name, kind, value):
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.KEY + key) as opened:
            winreg.SetValueEx(opened, name, 0, kind, value)

    def test_switching_it_on_and_off(self):
        self.assertFalse(autostart.is_enabled())
        autostart.set_enabled(True)
        self.assertTrue(autostart.is_enabled())
        self.assertTrue(autostart._read(autostart.RUN_KEY, "sakamichimsg").endswith(" --minimized"))
        autostart.set_enabled(False)
        autostart.set_enabled(False)
        self.assertFalse(autostart.is_enabled())

    def test_task_manager_has_the_last_word_until_switched_on_again(self):
        import winreg

        autostart.set_enabled(True)
        self.write(r"\Approved\Run", "sakamichimsg", winreg.REG_BINARY, b"\x03" + bytes(11))
        self.assertFalse(autostart.is_enabled())
        autostart.repair()
        self.assertFalse(autostart.is_enabled())
        autostart.set_enabled(True)
        self.assertTrue(autostart.is_enabled())

    def test_shortcut_of_an_older_version_is_taken_over(self):
        autostart.repair()
        self.assertFalse(autostart.is_enabled())
        self.link.touch()
        autostart.repair()
        self.assertTrue(autostart.is_enabled())
        self.assertFalse(self.link.exists())

    def test_program_moved_to_another_folder_is_found_again(self):
        import winreg

        self.write(r"\Run", "sakamichimsg", winreg.REG_SZ, r'"C:\gone\sakamichimsg.exe" --minimized')
        autostart.repair()
        self.assertEqual(autostart._read(autostart.RUN_KEY, "sakamichimsg"), autostart.command())

    def test_older_copy_elsewhere_is_only_replaced_when_told(self):
        import winreg

        older = Path(self.folder.name) / "sakamichimsg.exe"
        older.touch()
        entry = f'"{older}" --minimized'
        autostart.repair(take_over=True)
        self.assertFalse(autostart.is_enabled())
        self.write(r"\Run", "sakamichimsg", winreg.REG_SZ, entry)
        autostart.repair()
        self.assertEqual(autostart._read(autostart.RUN_KEY, "sakamichimsg"), entry)
        autostart.repair(take_over=True)
        self.assertEqual(autostart._read(autostart.RUN_KEY, "sakamichimsg"), autostart.command())


class OtherSystemTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "for other systems")
    def test_switch_is_not_offered(self):
        self.assertFalse(autostart.supported())
        self.assertFalse(autostart.is_enabled())
        autostart.repair()


if __name__ == "__main__":
    unittest.main()
