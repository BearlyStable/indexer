from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from book_indexer import lexicon, rarity
from book_indexer.build import BuildOptions, build_index
from tests.support import FILLER, course_book, make_book


def build(pages, numbers, **options):
    with TemporaryDirectory() as root:
        path = Path(root) / "book.pdf"
        make_book(path, pages, numbers=numbers, header=options.pop("header", None), stamp=options.pop("stamp", None))
        return build_index([path], BuildOptions(prompt=False, **options))


def entries(index):
    return {entry.term.casefold(): entry for entry in index.entries if not entry.sub}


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

    def test_a_listed_term_before_printed_page_one_is_cited_by_its_pdf_page(self):
        pages, numbers = course_book()
        pages[0] = [("h1", "Windows Authentication"), ("p", "Course prerequisites: the Zebra Protocol primer.")]
        index = build(pages, numbers, terms=["Zebra Protocol", "golden ticket"])
        found = entries(index)
        self.assertEqual([ref.label for ref in found["zebra protocol"].refs], ["PDF 1"])
        # The cover adds nothing else: no other heading cites it, and the contents page is still skipped.
        self.assertEqual([entry.term for entry in index.entries if any(ref.pdf_page == 1 for ref in entry.refs)],
                         ["Zebra Protocol"])
        self.assertEqual(index.books[0].skipped, [(1, "before the first numbered page, searched only for your terms"),
                                                  (2, "table of contents or index")])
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


class RepeatedRowTests(unittest.TestCase):
    def test_identifiers_in_one_table_row_survive_and_page_furniture_does_not(self):
        subjects = "kerberos tickets hashes logons registry hives services drivers tokens sessions".split()
        pages = []
        for position, subject in enumerate(subjects):
            blocks = [("h2", f"Working with {subject}"),
                      ("p", f"Analysts study {subject} while they investigate host number {position}."),
                      ("p", "Course banner shown on every slide")]
            if 2 <= position < 6:
                blocks.append(("p", f"Event ID {4609 + position} records a change to the audit policy."))
            pages.append(blocks)
        index = build(pages, list(range(1, 11)), header="SEC000 | Example Course 2026")
        found = entries(index)
        for position, number in enumerate(range(4611, 4615), 3):
            self.assertEqual([ref.pdf_page for ref in found[f"event id {number}"].refs], [position])
        self.assertFalse([term for term in found if "banner" in term or "example course" in term])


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



def footer_book(path, footers):
    import pymupdf
    with pymupdf.open() as document:
        for position, footer in enumerate(footers):
            page = document.new_page()
            page.insert_text((72, 100), f"Notes on subject number {position} and its {position * 7} parts.", fontsize=10)
            if footer:
                page.insert_text((200, 790), footer, fontsize=9)
        document.save(path)


class NumberingTests(unittest.TestCase):
    def test_two_equal_numbering_sequences_give_the_same_pages_on_every_run(self):
        import os
        import subprocess
        import sys
        script = ("import json, sys; from pathlib import Path; from book_indexer.extract import read_book; "
                  "from book_indexer.labels import resolve; notes = []; "
                  "labels, how = resolve(read_book(Path(sys.argv[1]), 1, 'b', [], prompt=False).pages, notes=notes); "
                  "print(json.dumps([how, notes, sorted((n, l.text) for n, l in labels.items())]))")
        with TemporaryDirectory() as root:
            path = Path(root) / "book.pdf"
            footer_book(path, [f"{n} sheet {100 + n}" for n in range(1, 13)])
            results = set()
            for seed in "1234":
                environment = dict(os.environ, PYTHONHASHSEED=seed)
                results.add(subprocess.run([sys.executable, "-c", script, str(path)], capture_output=True, text=True,
                                           check=True, env=environment, cwd=Path(__file__).parent.parent).stdout)
        self.assertEqual(len(results), 1)
        how, notes, labels = __import__("json").loads(results.pop())
        self.assertEqual(how, "PDF page numbers")
        self.assertEqual([text for _, text in labels], [str(n) for n in range(1, 13)])
        self.assertIn("two printed numbering sequences fit equally on 12 pages", notes[0])

    def test_a_few_folios_are_not_counted_back_across_a_long_unnumbered_stretch(self):
        from book_indexer.extract import read_book
        from book_indexer.labels import resolve
        with TemporaryDirectory() as root:
            path = Path(root) / "book.pdf"
            footer_book(path, [None] * 10 + ["101", "102"])
            labels, how = resolve(read_book(path, 1, "b", [], prompt=False).pages)
        self.assertFalse([label.text for label in labels.values() if label.text in {str(n) for n in range(91, 101)}])

    def test_unnumbered_pages_just_before_the_first_folio_take_its_count(self):
        from book_indexer.extract import read_book
        from book_indexer.labels import resolve
        with TemporaryDirectory() as root:
            path = Path(root) / "book.pdf"
            footer_book(path, [None, None, *map(str, range(3, 13))])
            labels, how = resolve(read_book(path, 1, "b", [], prompt=False).pages)
        self.assertEqual((how, labels[1].text, labels[2].text), ("printed page numbers", "1", "2"))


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

    def test_a_heading_on_many_more_pages_than_it_cites_is_divided_by_what_they_are_about(self):
        words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november".split()
        pages = [[("h2", f"Topic {word}"),
                  ("p", f"On host {word} the intruder used lateral movement, and more lateral movement. {FILLER}")]
                 for word in words]
        labels = [str(number) for number in range(1, 15)]
        divided = [entry for entry in build(pages, labels, refs=4).entries if entry.sub]
        self.assertTrue(divided)
        self.assertLessEqual(len({entry.sub for entry in divided if entry.term == "lateral movement"}), 6)
        for entry in divided:
            self.assertNotIn(entry.sub.casefold(), entry.term.casefold())
            self.assertLessEqual(len(entry.refs), 3)
        self.assertFalse([entry for entry in build(pages, labels, refs=4, subs=0).entries if entry.sub])
        self.assertFalse([entry for entry in build(pages, labels).entries if entry.sub])  # 14 pages, 10 cited.

    def test_refs_also_applies_when_a_page_budget_builds_every_level(self):
        self.assertEqual(len(self.cited(budget=1)), 10)
        self.assertEqual(len(self.cited(budget=1, refs=3)), 3)


class IntroducedNameTests(unittest.TestCase):
    """A name the author sets in monospace beside a word that says what it is ("the function getattr") is taught
    there, so one use is enough. A name merely quoted in monospace needs more."""

    @staticmethod
    def found(sentences, detail="standard"):
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("p", sentence + " " + FILLER)]
                                       for n, sentence in enumerate(sentences, 1)]
        return entries(build(pages, [None] + [str(n) for n in range(1, len(pages))], detail=detail))

    def test_a_name_introduced_once_is_a_heading_before_or_after_its_type_word(self):
        found = self.found(["The built-in function `getattr` takes an object and a name.",
                            "We store the data in a module called `shelve` for later.",
                            "Or read the documentation of the `bisect` module instead.",
                            "Then the `zfill` method pads a string with zeros."])
        for name in ("getattr", "shelve", "bisect", "zfill"):
            with self.subTest(name=name):
                self.assertEqual(found[name].why, "introduced code")
        self.assertEqual([ref.label for ref in found["getattr"].refs], ["1"])
        self.assertEqual([ref.label for ref in found["bisect"].refs], ["3"])

    def test_a_name_quoted_once_without_a_type_word_is_not_a_heading(self):
        found = self.found(["Call `frobnicate` before anything else.", "The `zfill` method pads a string."])
        self.assertNotIn("frobnicate", found)
        self.assertIn("zfill", found)

    def test_an_everyday_word_set_in_monospace_once_in_many_uses_is_not_a_heading(self):
        mentions = " ".join("The gizmo turns and the gizmo stops." for _ in range(6))
        found = self.found(["Use the `gizmo` function here. " + mentions, "A `sprocket` function is different."])
        self.assertNotIn("gizmo", found)
        self.assertIn("sprocket", found)

    def test_a_word_from_the_stop_list_needs_two_introductions(self):
        once = self.found(["The `else` keyword closes a branch.", "Nothing else is said here."])
        twice = self.found(["The `else` keyword closes a branch.", "The `else` keyword is optional."])
        self.assertNotIn("else", once)
        self.assertEqual(twice["else"].why, "introduced code")

    def test_the_compact_level_wants_the_name_introduced_twice(self):
        once = self.found(["The built-in function `getattr` takes an object and a name."], detail="compact")
        twice = self.found(["The built-in function `getattr` takes an object.", "The `getattr` function can fail."],
                           detail="compact")
        self.assertNotIn("getattr", once)
        self.assertIn("getattr", twice)


class PersonTests(unittest.TestCase):
    """A person is named once, as in "written by Julian Seward", and is filed under the surname."""

    @staticmethod
    def found(sentences, **options):
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("p", sentence + " " + FILLER)]
                                       for n, sentence in enumerate(sentences, 1)]
        return entries(build(pages, [None] + [str(n) for n in range(1, len(pages))], **options))

    def test_a_person_named_once_is_a_heading_filed_under_the_surname(self):
        found = self.found(["The bzip2 program, written by Julian Seward, compresses files.",
                            "The detective stories were written by Arthur Conan Doyle long ago."])
        for heading in ("seward, julian", "doyle, arthur conan"):
            with self.subTest(heading=heading):
                self.assertEqual((found[heading].why, found[heading].kind), ("person", "person"))
        self.assertEqual(found["seward, julian"].term, "Seward, Julian")
        self.assertEqual([ref.label for ref in found["seward, julian"].refs], ["1"])
        self.assertNotIn("julian seward", found)

    def test_a_first_name_before_a_word_the_book_also_writes_in_lower_case_is_not_a_person(self):
        found = self.found(["The Adam Optimizer adapts its step size.", "An optimizer keeps its own state.",
                            "Each optimizer has a learning rate.", "Ask Alan Status before the meeting."])
        self.assertFalse([heading for heading in found if "optimizer," in heading])
        self.assertEqual(found["status, alan"].why, "person")  # A word the book never writes in lower case is a surname.

    def test_a_particle_stays_with_the_surname(self):
        found = self.found(["The domain controller attack was shown by Vincent Le Toux at a conference."])
        self.assertEqual(found["le toux, vincent"].term, "Le Toux, Vincent")

    def test_a_name_the_reader_listed_keeps_its_own_spelling(self):
        found = self.found(["The idea was accomplished by Alan Turing, one of the pioneers."], terms=["Alan Turing"])
        self.assertIn("alan turing", found)
        self.assertNotIn("turing, alan", found)


class RareWordTests(unittest.TestCase):
    """A word nobody uses in everyday English, that the book keeps coming back to, is a subject."""

    FREQUENCIES = {"indentation": 2.6, "concatenation": 2.3, "testing": 4.7, "letter": 5.0, "maze": 3.9}

    @classmethod
    def found(cls, sentences, detail="standard", frequencies=True, padding=12):
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("p", sentence + " " + FILLER)]
                                       for n, sentence in enumerate(sentences, 1)]
        pages += [[("h2", f"More {n}"), ("p", FILLER)] for n in range(padding)]  # A word on a page in a dozen.
        loaded = (lambda word: cls.FREQUENCIES.get(word, 0), "fake 1.0") if frequencies else None
        with mock.patch.object(rarity, "_load", lambda: loaded):
            index = build(pages, [None] + [str(n) for n in range(1, len(pages))], detail=detail)
        return entries(index), index

    def test_a_rare_word_used_often_and_dwelt_on_is_a_heading(self):
        found, index = self.found(["Use indentation to show blocks. Wrong indentation is an error. Fix the indentation."])
        self.assertEqual(found["indentation"].why, "rare word")
        self.assertEqual(index.rarity, "fake 1.0")

    def test_an_everyday_word_is_not_a_heading_however_often_it_is_used(self):
        found, _ = self.found(["Test the letter. A letter is a character. Write each letter. The letter ends."])
        self.assertNotIn("letter", found)

    def test_a_rare_word_needs_enough_uses_and_a_page_that_uses_it_twice(self):
        twice, _ = self.found(["Use indentation to show blocks. Wrong indentation is an error."])
        spread, _ = self.found(["Use indentation to show blocks.", "Wrong indentation is an error.",
                                "Fix the indentation."])
        self.assertNotIn("indentation", twice)  # Two uses are fewer than the three the default level wants.
        self.assertNotIn("indentation", spread)  # Three uses, but no page uses it twice.

    def test_a_rare_word_on_a_quarter_of_the_pages_is_the_books_subject_not_something_to_look_up(self):
        # The paragraphs differ, or the pipeline takes text repeated page after page for a running header.
        text = [f"Use indentation to show blocks of {w}. Wrong indentation is an error in {w}. Fix the indentation of {w}."
                for w in ("loops", "functions", "classes", "modules")]
        self.assertNotIn("indentation", self.found(text, padding=8)[0])  # 4 of 12 pages.
        self.assertIn("indentation", self.found(text, padding=20)[0])  # 4 of 24 pages.

    def test_the_detail_levels_set_how_rare_a_word_must_be(self):
        text = ["A maze is fun. Each maze has a key.", "Solve the maze."]
        self.assertNotIn("maze", self.found(text, "standard")[0])  # 3.9 is above the standard ceiling of 3.5.
        self.assertEqual(self.found(text, "full")[0]["maze"].why, "rare word")

    def test_nothing_changes_without_the_frequency_data(self):
        found, index = self.found(["Use indentation to show blocks. Wrong indentation is an error. Fix the indentation."],
                                  frequencies=False)
        self.assertNotIn("indentation", found)
        self.assertEqual(index.rarity, "")


class TechnicalWordTests(unittest.TestCase):
    """A common word that a technical word list knows, and that the book uses far more than English does."""

    FREQUENCIES = {"bracket": 3.9, "gadget": 3.9, "thing": 7.0}

    def found(self, sentences, listed=("bracket", "thing"), frequencies=True, detail="standard"):
        pages = [[("h1", "Notes")]] + [[("h2", f"Topic {n}"), ("p", sentence + " " + FILLER)]
                                       for n, sentence in enumerate(sentences, 1)]
        pages += [[("h2", f"More {n}"), ("p", FILLER)] for n in range(12)]
        pages.append([("h2", "Scenery"), ("p", " ".join(self.SCENERY * 60))])  # Words enough for shares to mean something.
        loaded = (lambda word: self.FREQUENCIES.get(word, 0), "fake 1.0") if frequencies else None
        with TemporaryDirectory() as folder:
            path = Path(folder) / "technical-words.txt"
            if listed is not None:
                path.write_text("# Fetched 2026-12-15 from the API\n" + "\n".join(listed) + "\n", encoding="utf-8")
            with mock.patch.dict("os.environ", {"BOOK_INDEXER_TECHNICAL_WORDS": str(path)}), \
                    mock.patch.object(rarity, "_load", lambda: loaded):
                lexicon._load.cache_clear()
                try:
                    index = build(pages, [None] + [str(n) for n in range(1, len(pages))], detail=detail)
                finally:
                    lexicon._load.cache_clear()
        return entries(index), index

    SCENERY = ["river", "stone", "garden", "candle", "forest", "mountain", "bridge", "harbor", "meadow", "island"]
    SENTENCES = ["Match each bracket. Close the bracket. A bracket opens a group of gadget parts. Mind the gadget."]

    def test_a_listed_common_word_the_book_overuses_is_a_heading(self):
        found, index = self.found(self.SENTENCES * 1 + ["Every bracket pairs with one more bracket."])
        self.assertEqual(found["bracket"].why, "technical word")
        self.assertEqual(index.technical, "technical-words.txt: 2 words from Wiktionary, fetched 2026-12-15")

    def test_the_same_word_missing_from_the_list_is_not_a_heading(self):
        found, _ = self.found(["Mind the gadget. Each gadget differs. The gadget is small."])
        self.assertNotIn("gadget", found)  # As common as bracket and as often used, but no list vouches for it.

    def test_a_listed_word_used_no_more_than_english_uses_it_is_not_a_heading(self):
        found, _ = self.found(["The thing is a thing. Each thing is another thing. One more thing."])
        self.assertNotIn("thing", found)  # Zipf 7.0: as common in the book as everywhere.

    def test_the_rule_needs_both_the_list_and_the_frequency_data(self):
        for kwargs in (dict(listed=None), dict(frequencies=False)):
            with self.subTest(**kwargs):
                found, index = self.found(["Match each bracket. Close the bracket. A bracket opens a group."], **kwargs)
                self.assertNotIn("bracket", found)
                self.assertEqual(index.technical, "")
