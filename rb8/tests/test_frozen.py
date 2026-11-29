"""The packaged R-B8 catalog must stay byte-identical to the validated frozen baseline."""
import hashlib
import unittest
from pathlib import Path

FROZEN_SHA1 = "72ac7b38ebcf1cb802a03a92a8d173b09d7b9b58"


class TestFrozenBaseline(unittest.TestCase):
    def test_catalog_is_the_frozen_file(self):
        p = Path(__file__).resolve().parents[1] / "catalog.py"
        self.assertEqual(hashlib.sha1(p.read_bytes()).hexdigest(), FROZEN_SHA1)


if __name__ == "__main__":
    unittest.main()
