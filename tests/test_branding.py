"""The 2026-12-14 rename (owner): VORQETIX is the DISPLAY name; every identifier keeps the former name.

Python layer: msbot.branding.PRODUCT_NAME is what the windows, message boxes, test alert and launcher show. The
installer's define is pinned in tests/test_release_build.py and the React constant in webui/tests/branding.test.ts.
Changing an identifier would split installs, data folders or updates of existing users: these pins fail first."""
import re
import unittest
from pathlib import Path

from msbot import branding, install_layout as L, release, single_instance
from msbot.account import transport
from msbot.farm.input import InputOwner
from msbot.update import github

REPO = Path(__file__).resolve().parent.parent


class TestDisplayName(unittest.TestCase):
    def test_the_display_name_is_the_brand(self):
        self.assertEqual(branding.PRODUCT_NAME, "VORQETIX")

    def test_the_customer_windows_and_messages_show_it(self):
        from msbot import modern_app
        from msbot.ui import prompts
        from msbot.ui.shell import host
        from release_build import launcher
        for title in (modern_app.TITLE, prompts.TITLE, host.TITLE, launcher.TITLE):
            self.assertEqual(title, "VORQETIX")
        self.assertIn("so VORQETIX went back to version 1.0.0", launcher.rolled_back_text("1.0.1", "1.0.0"))
        self.assertEqual(modern_app.missing_build_text(Path("x"), True),
                         "The VORQETIX interface is missing from this installation.\n\nReinstall VORQETIX.")


class TestIdentifiersUnchanged(unittest.TestCase):
    """Names a path, a lock, a process or an update asset derives from: never the display name."""

    def test_executables_folders_locks_and_agents(self):
        self.assertEqual((L.LAUNCHER_EXE, L.APP_EXE), ("MSFarmBot.exe", "MSFarmBot.exe"))
        self.assertEqual(release.APP_DIR_NAME, "MS Farm Bot")       # %LOCALAPPDATA%\MS Farm Bot and the install root
        self.assertEqual(L.install_root({"LOCALAPPDATA": r"C:\U\L"}), Path(r"C:\U\L") / L.PROGRAMS / "MS Farm Bot")
        self.assertEqual(single_instance.NAME, "Local\\MSFarmBot.SingleInstance")
        self.assertEqual(InputOwner.NAME, "Local\\MSFarmBot.InputOwner")
        self.assertEqual((github.USER_AGENT, transport.USER_AGENT), ("MSFarmBot-Updater", "MSFarmBot-account/1"))
        from release_build import package_update
        self.assertEqual(package_update.package_name("1.2.3"), "MSFarmBot-1.2.3.zip")     # the release asset

    def test_qt_keeps_its_default_application_name(self):
        """Qt's own per-user folder (%LOCALAPPDATA%\\MSFarmBot: Qt WebEngine's storage) comes from the EXE name while
        nothing sets an application or organization name. A rename must not add one."""
        calls = re.compile(r"\.set(ApplicationName|OrganizationName|OrganizationDomain)\(")
        found = [str(p.relative_to(REPO)) for root in ("msbot", "release_build") for p in (REPO / root).rglob("*.py")
                 if calls.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
