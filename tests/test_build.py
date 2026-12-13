from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from book_indexer.build import BuildOptions, build_index
from tests.support import FILLER, course_book, make_book


def build(pages, numbers, **options):
    with TemporaryDirectory() as root:
        path = Path(root) / "book.pdf"
        make_book(path, pages, numbers=numbers, header=options.pop("header", None), stamp=options.pop("stamp", None))
        return build_index([path], BuildOptions(prompt=False, **options))


def entries(index):
    return {entry.term.casefold(): entry for entry in index.entries}


class CourseBookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pages, numbers = course_book()
        cls.index = build(pages, numbers, header="SEC000 | Example Course",
                          stamp="Licensed To: Jane Roe <jane@example.com> 12345")
        cls.entries = entries(cls.index)

    def pages(self, term):
        return [ref.label for ref in self.entries[term].refs]

    def test_cites_printed_page_numbers_and_skips_cover_and_contents(self):
        book = self.index.books[0]
        self.assertEqual(book.numbering, "printed page numbers")
        self.assertEqual((book.pages, book.indexed), (12, 10))
        self.assertEqual(book.skipped, [(1, "before the first numbered page"), (2, "before the first numbered page")])
        self.assertEqual(self.pages("kerberos authentication"), ["1"])

    def test_terms_the_author_marked_are_indexed_where_they_are_taught(self):
        self.assertEqual(self.pages("golden ticket"), ["1", "2"])
        self.assertEqual(self.entries["golden ticket"].why, "marked")
        self.assertEqual(self.pages("mimikatz"), ["7"])
        self.assertTrue(self.entries["kerberos authentication"].refs[0].primary or
                        len(self.entries["kerberos authentication"].refs) == 1)

    def test_phrase_a_page_dwells_on_is_indexed_and_filler_is_not(self):
        self.assertEqual(self.pages("lateral movement"), ["3"])
        for junk in ("following example", "new list", "available evidence", "colleague", "analysts"):
            self.assertNotIn(junk, self.entries)

    def test_abbreviation_is_listed_under_both_spellings(self):
        self.assertEqual(self.pages("sam (security account manager)"), ["1", "6"])
        self.assertEqual(self.pages("security account manager (sam)"), ["1", "6"])

    def test_commands_and_exact_identifiers(self):
        self.assertEqual(self.entries["nmap"].kind, "code")
        self.assertEqual(self.pages("nmap"), ["4", "5"])
        self.assertEqual(self.pages("event id 4624"), ["2"])
        self.assertEqual(self.pages("tcp port 445"), ["3"])
        self.assertEqual(self.pages("cve-2017-0144"), ["3"])

    def test_page_furniture_is_not_indexed(self):
        for furniture in ("jane roe", "sec000", "example course", "licensed"):
            self.assertFalse([term for term in self.entries if furniture in term], furniture)


class OptionTests(unittest.TestCase):
    def test_own_terms_are_added_and_ignored_terms_removed(self):
        pages, numbers = course_book()
        plain = entries(build(pages, numbers))
        self.assertNotIn("pass the hash", plain)
        chosen = entries(build(pages, numbers, terms=["Pass the Hash"], ignore=["Mimikatz"]))
        self.assertEqual([ref.label for ref in chosen["pass the hash"].refs], ["10"])
        self.assertEqual(chosen["pass the hash"].why, "your word list")
        self.assertNotIn("mimikatz", chosen)

    def test_detail_levels_grow(self):
        pages, numbers = course_book()
        sizes = [len(build(pages, numbers, detail=detail).entries) for detail in ("compact", "standard", "full")]
        self.assertEqual(sizes, sorted(sizes))
        self.assertLess(sizes[0], sizes[2])

    def test_book_without_printed_numbers_uses_pdf_pages(self):
        pages, _ = course_book()
        index = build(pages, None)
        self.assertEqual(index.books[0].numbering, "PDF page numbers")
        self.assertEqual([ref.label for ref in entries(index)["mimikatz"].refs], ["9"])

    def test_first_page_overrides_detection(self):
        pages, _ = course_book()
        index = build(pages, None, first_page={0: 3})
        self.assertEqual(index.books[0].numbering, "page 1 is PDF page 3")
        self.assertEqual([ref.label for ref in entries(index)["mimikatz"].refs], ["7"])

    def test_roman_front_matter_is_numbered_but_gives_no_headings(self):
        preface = [("h2", "Thanks"), ("p", "Thanks to Zebulon Quux. Zebulon Quux read every draft. " + FILLER)]
        pages, _ = course_book()
        index = build([preface, preface, preface, *pages[2:]], ["i", "ii", "iii", *range(1, 11)])
        found = entries(index)
        self.assertEqual(index.books[0].labels[2], "ii")
        self.assertNotIn("zebulon quux", found)
        self.assertEqual([ref.label for ref in found["mimikatz"].refs], ["7"])

    def test_numbered_contents_page_is_left_out(self):
        pages, _ = course_book()
        index = build(pages, ["i", "ii", *range(1, 11)])
        self.assertIn((2, "table of contents or index"), index.books[0].skipped)
        self.assertFalse([term for term in entries(index) if term.startswith("section")])

    def test_two_books_keep_their_own_numbers_and_unreadable_input_is_reported(self):
        pages, numbers = course_book()
        with TemporaryDirectory() as root:
            first, second, broken = (Path(root) / name for name in ("1.pdf", "2.pdf", "3.pdf"))
            make_book(first, pages, numbers=numbers)
            make_book(second, pages, numbers=[None, None, *range(41, 51)])
            broken.write_bytes(b"not a pdf")
            index = build_index([first, second, broken], BuildOptions(prompt=False))
        self.assertEqual([(ref.book, ref.label) for ref in entries(index)["mimikatz"].refs], [(1, "7"), (2, "47")])
        self.assertEqual([book.status for book in index.books], ["indexed", "indexed", "failed"])


if __name__ == "__main__":
    unittest.main()


class IdentifierTests(unittest.TestCase):
    """A name built from several joined words is a lookup target even when it is used once, in prose or in code."""

    @staticmethod
    def entries_at(detail):
        pages = [[("h1", "Registry Notes")]] + [[("h2", f"Topic {n}"), ("p", FILLER)] for n in range(1, 6)]
        pages[2].append(("code", 'Set-ItemProperty -Name "DisableRestrictedAdmin" -Value 0'))
        pages[4].append(("code", 'reg add HKLM -v DisableRestrictedAdmin /d 0'))
        pages[3].append(("p", "Call getUserName to read the account. PowerShell runs it. " + FILLER))
        return entries(build(pages, [None] + [str(n) for n in range(1, 6)], detail=detail))

    def test_identifiers_are_headings_from_the_first_use_at_standard_and_full(self):
        for detail in ("standard", "full"):
            found = self.entries_at(detail)
            with self.subTest(detail=detail):
                self.assertEqual([ref.label for ref in found["disablerestrictedadmin"].refs], ["2", "4"])
                self.assertEqual([ref.label for ref in found["getusername"].refs], ["3"])
                if "powershell" in found:  # Two words: an ordinary name, so never kept for being an identifier.
                    self.assertNotEqual(found["powershell"].why, "identifier")

    def test_compact_asks_for_a_second_use(self):
        found = self.entries_at("compact")
        self.assertIn("disablerestrictedadmin", found)
        self.assertNotIn("getusername", found)


class ListedTermsTests(unittest.TestCase):
    """A term the reader lists is found wherever the books use it, in a line of code or written with symbols."""

    TERMS = ["sekurlsa::pth", "CreateInstance", "System.Activator", "tenant ID", "lsadump"]

    def entries_for(self, kind):
        lines = {"prose": ["Run sekurlsa::pth to start a process with a stolen hash.",
                           "The method CreateInstance builds the object at runtime.",
                           "System.Activator creates objects from a type name.",
                           "Copy the tenant ID from the portal.", "Use lsadump to read secrets."],
                 "code": ["mimikatz # sekurlsa::pth /user:bob /ntlm:aaaa", "[Activator]::CreateInstance($type)",
                          "$t = [System.Activator]::CreateInstance($x)", "tenant ID: 1234", "lsadump::secrets"]}[kind]
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("code" if kind == "code" else "p", line), ("p", FILLER)]
                                       for n, line in enumerate(lines, 1)]
        return entries(build(pages, [None] + [str(n) for n in range(1, len(pages))], terms=self.TERMS))

    def test_terms_are_found_in_prose_including_symbol_joined_ones(self):
        found = self.entries_for("prose")
        for term in self.TERMS:
            with self.subTest(term=term):
                self.assertIn(term.casefold(), found)
        self.assertEqual([ref.label for ref in found["sekurlsa::pth"].refs], ["1"])

    def test_terms_are_found_in_lines_of_code(self):
        found = self.entries_for("code")
        for term in ("sekurlsa::pth", "CreateInstance", "System.Activator", "tenant ID"):
            with self.subTest(term=term):
                self.assertIn(term.casefold(), found)
        self.assertEqual([ref.label for ref in found["createinstance"].refs], ["2", "3"])

    def test_a_listed_plural_matches_the_plural_in_a_line_of_code(self):
        pages = [[("h1", "Notes")],
                 [("h2", "Choosing"), ("p", "Pick one option or another option. A secret stays hidden. " + FILLER)],
                 [("h2", "Settings"), ("code", "sp_configure 'show advanced options', 1"), ("p", FILLER)],
                 [("h2", "Dumps"), ("code", "mimikatz # lsadump::secrets"), ("p", FILLER)]]
        found = entries(build(pages, [None, "1", "2", "3"], terms=["show advanced options", "lsadump::secrets"]))
        self.assertEqual([ref.label for ref in found["show advanced options"].refs], ["2"])
        self.assertEqual([ref.label for ref in found["lsadump::secrets"].refs], ["3"])

    def test_a_term_written_with_a_slash_flag_is_found(self):
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("p", FILLER)] for n in range(1, 5)]
        pages[2].append(("p", "The command ipconfig /displaydns dumps the cache."))
        found = entries(build(pages, [None, "1", "2", "3", "4"], terms=["ipconfig /displaydns"]))
        self.assertEqual([ref.label for ref in found["ipconfig /displaydns"].refs], ["2"])

    def test_nothing_is_added_when_no_terms_are_listed(self):
        pages = [[("h1", "Notes")], [("h2", "Topic"), ("code", "sekurlsa::pth /user:bob"), ("p", FILLER)]]
        found = entries(build(pages, [None, "1"]))
        self.assertNotIn("sekurlsa::pth", found)


class CodeLineNameTests(unittest.TestCase):
    """A cmdlet or a CamelCase name in a line of code is worth a heading from its first use."""

    @staticmethod
    def entries_at(detail):
        pages = [[("h1", "Registry Notes")]] + [[("h2", f"Topic {n}"), ("p", FILLER)] for n in range(1, 6)]
        pages[2].append(("code", "Set-DomainObject -Identity bob -Set @{x=1}"))
        pages[3].append(("code", "$t = [Activator]::CreateInstance($type); $size = $file.FileLength"))
        pages[4].append(("code", "Get-Process | Where-Object { $_.Id -gt 4 }"))
        pages[5].append(("code", "Set-DomainObject -Identity alice"))
        return entries(build(pages, [None] + [str(n) for n in range(1, 6)], detail=detail))

    def test_code_names_are_headings_from_the_first_use(self):
        found = self.entries_at("standard")
        self.assertEqual([ref.label for ref in found["set-domainobject"].refs], ["2", "5"])
        self.assertEqual([ref.label for ref in found["createinstance"].refs], ["3"])
        self.assertEqual([ref.label for ref in found["get-process"].refs], ["4"])
        self.assertEqual([ref.label for ref in found["domainobject"].refs], ["2", "5"])  # The bare name of the cmdlet.

    def test_compact_asks_for_a_second_use(self):
        found = self.entries_at("compact")
        self.assertIn("set-domainobject", found)
        self.assertNotIn("createinstance", found)
        self.assertNotIn("get-process", found)


class BudgetTierTests(unittest.TestCase):
    """With a page budget every detail level is built at once, and each heading says which level keeps it."""

    def test_each_tier_holds_what_its_detail_level_keeps(self):
        pages, numbers = course_book()
        tiered = build(pages, numbers, budget=1).entries
        for tier, detail in enumerate(("compact", "standard", "full")):
            with self.subTest(detail=detail):
                own = set(entries(build(pages, numbers, detail=detail)))
                held = {entry.term.casefold() for entry in tiered if entry.tier <= tier}
                self.assertLessEqual(own, held)
        self.assertEqual({entry.term.casefold() for entry in tiered if entry.tier == 0},
                         set(entries(build(pages, numbers, detail="compact"))))

    def test_listed_terms_and_exact_lookups_are_protected(self):
        pages, numbers = course_book()
        found = entries(build(pages, numbers, budget=1, terms=["Pass the Hash"]))
        self.assertTrue(found["pass the hash"].protected)
        self.assertTrue(found["event id 4624"].protected)
        self.assertFalse(found["mimikatz"].protected)


class ReferenceCapTests(unittest.TestCase):
    """How many pages one heading cites: the number its detail level uses, unless --refs says otherwise."""

    @staticmethod
    def cited(**options):
        words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november".split()
        pages = [[("h2", f"Topic {word}"),
                  ("p", f"On host {word} the intruder used lateral movement, and more lateral movement. {FILLER}")]
                 for word in words]
        found = entries(build(pages, [str(number) for number in range(1, 15)], **options))
        return [ref.label for ref in found["lateral movement"].refs]

    def test_each_detail_level_cites_its_own_number_of_pages(self):
        self.assertEqual(len(self.cited(detail="compact")), 6)
        self.assertEqual(len(self.cited()), 10)
        self.assertEqual(len(self.cited(detail="full")), 14)

    def test_refs_replaces_that_number(self):
        self.assertEqual(self.cited(refs=4), ["1", "2", "3", "4"])
        self.assertEqual(len(self.cited(refs=20)), 14)
        self.assertEqual(len(self.cited(detail="full", refs=3)), 3)

    def test_refs_also_applies_when_a_page_budget_builds_every_level(self):
        self.assertEqual(len(self.cited(budget=1)), 10)
        self.assertEqual(len(self.cited(budget=1, refs=3)), 3)
