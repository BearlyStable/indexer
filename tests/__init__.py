import os
import tempfile

from book_indexer import rarity

# The suite must give the same answers with and without the optional wordfreq package and a fetched technical
# word list. Tests of those rules supply their own (see RareWordTests and TechnicalWordTests).
REAL_RARITY_LOAD = rarity._load  # For tests/test_rarity.py, the only test that reads the installed wordfreq.
rarity._load = lambda: None
os.environ["BOOK_INDEXER_TECHNICAL_WORDS"] = os.path.join(tempfile.gettempdir(), "book-index-tests-no-such-folder",
                                                          "technical-words.txt")
