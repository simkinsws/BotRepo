"""INV-75 (portable S2, 2026-12-10): the Keyboard Mapping catalog and icon art are loaded once off the UI thread at
start-up, so the first keys.catalog never pays the cold icon load on the UI thread."""
import inspect
import threading
import unittest
from unittest import mock

from msbot import character_keys as CK
from msbot import modern_app


class TestWarmKeysCatalog(unittest.TestCase):
    def setUp(self):
        for f in (CK.layout, CK.catalog, CK.icon_art):
            f.cache_clear()

    tearDown = setUp

    def test_fills_the_caches_on_another_thread(self):
        seen = {}
        real = CK.load_icon_art

        def spy(root):
            seen["thread"] = threading.current_thread()
            return real(root)

        with mock.patch.object(CK, "load_icon_art", spy):
            t = modern_app.warm_keys_catalog()
            t.join(30)
        self.assertFalse(t.is_alive())
        self.assertTrue(t.daemon)
        self.assertIsNot(seen["thread"], threading.main_thread())
        for f in (CK.layout, CK.catalog, CK.icon_art):
            self.assertEqual(f.cache_info().currsize, 1, f.__name__)
        with mock.patch.object(CK, "load_icon_art", side_effect=AssertionError("loaded twice")):
            self.assertTrue(CK.icon_art())                       # the UI thread's later call is a cache hit

    def test_a_broken_catalog_is_logged_and_still_raises_at_first_use(self):
        """The realistic failure: a broken bundled catalog (CharacterKeysError). The warm thread logs it, the other
        parts are still warmed, nothing is cached for the catalog, and the first use raises exactly as before."""
        bad = CK.CharacterKeysError("the bundled item catalog is not usable: test")
        with mock.patch.object(CK, "catalog_problems", return_value=["test"]), \
                self.assertLogs("msbot.ui", "WARNING") as logs:
            t = modern_app.warm_keys_catalog()
            t.join(30)
            self.assertIn("catalog failed (CharacterKeysError)", "\n".join(logs.output))
            self.assertEqual(CK.catalog.cache_info().currsize, 0)
            self.assertEqual(CK.layout.cache_info().currsize, 1)
            self.assertEqual(CK.icon_art.cache_info().currsize, 1)
            with self.assertRaisesRegex(CK.CharacterKeysError, str(bad).split(":")[0]):
                CK.catalog()

    def test_main_starts_it_before_the_window_shows(self):
        src = inspect.getsource(modern_app.main)
        self.assertLess(src.index("warm_keys_catalog()"), src.index("shell.show()"))


if __name__ == "__main__":
    unittest.main()
