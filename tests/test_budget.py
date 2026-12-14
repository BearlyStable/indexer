from math import ceil
import unittest

from book_indexer.budget import cut_order, fit_pages, largest_fit
from book_indexer.build import BookInfo, Entry, Index, Ref


def entry(term, tier=0, why="heading", pages=1, protected=False):
    return Entry(term, "term", [Ref(1, number, str(number), False) for number in range(1, pages + 1)], why, tier,
                 protected)


def index(entries):
    return Index([BookInfo(1, "Book", "book.pdf")], entries)


def per_page(size):
    """A page counter that fits size headings on a page."""
    return lambda trial: ceil(len(trial.entries) / size)


class CutOrderTests(unittest.TestCase):
    def test_weaker_levels_go_first_then_weaker_evidence_then_fewer_pages(self):
        entries = [entry("e", tier=2, why="marked"), entry("d", tier=1, why="recurring phrase"),
                   entry("c", tier=1, why="name", pages=1), entry("b", tier=1, why="name", pages=4),
                   entry("a", tier=0, why="exact identifier")]
        self.assertEqual([item.term for item in cut_order(entries)], ["a", "b", "c", "d", "e"])

    def test_a_sub_entry_is_cut_before_any_heading_of_its_level(self):
        divided = entry("a")
        divided.sub, divided.why = "qualifier", "sub-entry"
        entries = [divided, entry("a"), entry("z", why="exact identifier")]
        self.assertEqual([(item.term, item.sub) for item in cut_order(entries)], [("a", ""), ("z", ""), ("a", "qualifier")])

    def test_a_reason_nobody_ranked_sits_in_the_middle(self):
        entries = [entry("x", why="recurring phrase"), entry("y", why="something new"), entry("z", why="marked")]
        self.assertEqual([item.term for item in cut_order(entries)], ["z", "y", "x"])


class LargestFitTests(unittest.TestCase):
    def test_finds_the_largest_k_that_fits_however_the_counts_step(self):
        for size in (1, 2, 7, 100, 513):
            for width in (1, 3, 40):
                for limit in (0, 1, 2, 5, 12):
                    with self.subTest(size=size, width=width, limit=limit):
                        count = lambda k: ceil(k / width)
                        expected = max(k for k in range(size + 1) if count(k) <= limit)
                        self.assertEqual(largest_fit(count, size, limit), expected)

    def test_does_not_try_every_size(self):
        tried = set()

        def count(k):
            tried.add(k)
            return ceil(k / 100)

        self.assertEqual(largest_fit(count, 9000, 40), 4000)
        self.assertLessEqual(len(tried), 24)


class FitTests(unittest.TestCase):
    def setUp(self):
        self.entries = [entry(f"heading {number:03}", tier=number % 3, pages=1 + number % 4) for number in range(90)]

    def test_everything_that_fits_is_kept(self):
        fitted = fit_pages(index(self.entries), 9, per_page(10))
        self.assertEqual((len(fitted.entries), fitted.left_out, fitted.pages_used, fitted.page_limit),
                         (90, [], 9, 9))

    def test_the_weakest_headings_are_left_out_and_listed_strongest_first(self):
        fitted = fit_pages(index(self.entries), 5, per_page(10))
        self.assertEqual(len(fitted.entries), 50)
        self.assertEqual(fitted.pages_used, 5)
        self.assertEqual(sorted(entry.term for entry in fitted.entries + fitted.left_out),
                         sorted(entry.term for entry in self.entries))
        self.assertLessEqual(max(item.tier for item in fitted.entries), min(item.tier for item in fitted.left_out) + 0)
        self.assertEqual(fitted.left_out, cut_order(fitted.left_out))

    def test_kept_entries_stay_in_their_original_order(self):
        fitted = fit_pages(index(self.entries), 4, per_page(10))
        order = [entry.term for entry in self.entries]
        positions = [order.index(entry.term) for entry in fitted.entries]
        self.assertEqual(positions, sorted(positions))

    def test_protected_headings_stay_however_weak(self):
        mine = entry("my own term", tier=2, why="your word list", protected=True)
        fitted = fit_pages(index([*self.entries, mine]), 1, per_page(10))
        self.assertIn(mine, fitted.entries)
        self.assertEqual(len(fitted.entries), 10)
        self.assertEqual(fitted.pages_used, 1)

    def test_when_the_protected_headings_alone_are_too_many_only_they_are_kept(self):
        mine = [entry(f"mine {number}", tier=2, protected=True) for number in range(25)]
        fitted = fit_pages(index([*self.entries, *mine]), 2, per_page(10))
        self.assertEqual(sorted(entry.term for entry in fitted.entries), sorted(entry.term for entry in mine))
        self.assertEqual(fitted.pages_used, 3)
        self.assertEqual(len(fitted.left_out), 90)

    def test_the_index_it_was_given_is_left_alone(self):
        original = index(self.entries)
        fit_pages(original, 3, per_page(10))
        self.assertEqual((len(original.entries), original.left_out, original.page_limit), (90, [], 0))


if __name__ == "__main__":
    unittest.main()
