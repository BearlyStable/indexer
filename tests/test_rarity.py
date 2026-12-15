import sys
import unittest
from unittest import mock

from book_indexer import rarity
from tests import REAL_RARITY_LOAD

try:
    import wordfreq  # noqa: F401
except ImportError:
    wordfreq = None


class WithWordfreq(unittest.TestCase):
    @unittest.skipUnless(wordfreq, "wordfreq is not installed")
    def test_everyday_words_are_far_more_frequent_than_technical_ones(self):
        loaded = REAL_RARITY_LOAD.__wrapped__()
        zipf, source = loaded
        self.assertTrue(source.startswith("wordfreq "))
        self.assertGreater(zipf("the"), 6.5)
        self.assertGreater(zipf("word"), 4.5)
        for technical in ("indentation", "concatenation", "checksum"):
            self.assertLess(zipf(technical), 3.5, technical)
        self.assertEqual(zipf("qzxjvk"), 0)  # Unknown words are as rare as can be.


class WithoutWordfreq(unittest.TestCase):
    def test_nothing_is_known_and_nothing_breaks(self):
        with mock.patch.dict(sys.modules, {"wordfreq": None}):  # An import of None raises ImportError.
            self.assertIsNone(REAL_RARITY_LOAD.__wrapped__())
        with mock.patch.object(rarity, "_load", lambda: None):
            self.assertEqual(rarity.source(), "")
            self.assertIsNone(rarity.zipf("indentation"))
