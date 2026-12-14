from collections import Counter
import unittest

from book_indexer.build import bare_cmdlet, make_entries
from book_indexer.labels import Label
from book_indexer.reading import E_TITLE
from book_indexer.terms import PageEvidence, Term


def term(heading, page=7):
    return Term(heading.casefold(), tf=3, bits=E_TITLE, surfaces=Counter({heading: 3}), reason="heading",
                pages={(1, page): PageEvidence(2, E_TITLE, 2)})


class CmdletTests(unittest.TestCase):
    def test_bare_name_is_found_only_for_distinctive_cmdlets(self):
        self.assertEqual(bare_cmdlet("Invoke-AADIntReconAsOutsider"), "AADIntReconAsOutsider")
        self.assertEqual(bare_cmdlet("Get-ChildItem"), "ChildItem")
        self.assertEqual(bare_cmdlet("Enable-ADIDNSNode"), "ADIDNSNode")
        self.assertEqual(bare_cmdlet("ConvertTo-SecureString"), "SecureString")
        for heading in ("Get-Process", "Get-Content", "Pass-The-Hash", "Set-ExecutionPolicy-x", "pass-the-hash",
                        "Invoke-Mimikatz", "Cross-SiteScripting", "AADInternals"):
            with self.subTest(heading=heading):
                self.assertEqual(bare_cmdlet(heading), "")

    def test_entry_is_listed_under_both_names_with_the_same_pages(self):
        labels = {1: {7: Label("122", "printed")}}
        entries = make_entries([term("Invoke-AADIntReconAsOutsider")], labels, cap=6)
        found = {entry.term: [ref.label for ref in entry.refs] for entry in entries}
        self.assertEqual(found, {"Invoke-AADIntReconAsOutsider": ["122"], "AADIntReconAsOutsider": ["122"]})

    def test_existing_bare_heading_gets_the_pages_merged_not_duplicated(self):
        labels = {1: {7: Label("122", "printed"), 9: Label("124", "printed")}}
        entries = make_entries([term("Invoke-AADIntReconAsOutsider", 7), term("AADIntReconAsOutsider", 9)], labels, cap=6)
        found = {entry.term: [ref.label for ref in entry.refs] for entry in entries}
        self.assertEqual(found["AADIntReconAsOutsider"], ["122", "124"])
        self.assertEqual(found["Invoke-AADIntReconAsOutsider"], ["122"])
        self.assertEqual(len(entries), 2)


if __name__ == "__main__":
    unittest.main()


class VariantTests(unittest.TestCase):
    def test_only_safe_spellings_of_one_subject_are_merged(self):
        labels = {1: {7: Label("70", "printed"), 9: Label("90", "printed")}}
        entries = make_entries([term("implant", 7), term("implants", 9), term("/home/me", 7), term("/home/me/", 9),
                                term("getBeacon", 7), term("getBeacons", 9), term("window", 7), term("Windows", 9)],
                               labels, cap=6)
        found = {entry.term: [ref.label for ref in entry.refs] for entry in entries}
        self.assertEqual(len(found["implant"] if "implant" in found else found["implants"]), 2)
        self.assertEqual(found["/home/me"], ["70", "90"])
        for kept in ("getBeacon", "getBeacons", "window", "Windows"):
            self.assertIn(kept, found)
        self.assertEqual(len(found), 6)


class SectionLabelTests(unittest.TestCase):
    def test_a_title_repeated_over_many_sections_is_neither_heading_nor_qualifier(self):
        labels = {1: {page: Label(str(page), "printed") for page in range(1, 40)}}
        label = Term("expected results", tf=12, bits=E_TITLE, surfaces=Counter({"Expected Results": 12}),
                     reason="heading", pages={(1, page): PageEvidence(1, E_TITLE, 1) for page in range(1, 37, 3)})
        found = {entry.heading for entry in make_entries([label, term("Kerberos", 7)], labels, cap=6, subs=6)}
        self.assertEqual(found, {"Kerberos"})

    def test_a_title_used_in_the_text_too_is_a_subject(self):
        labels = {1: {page: Label(str(page), "printed") for page in range(1, 40)}}
        pages = {(1, page): PageEvidence(1, E_TITLE if page % 2 else 0, 1) for page in range(1, 37, 2)}
        pages.update({(1, page): PageEvidence(2, 0, 2) for page in range(2, 37, 2)})
        subject = Term("debugging", tf=40, bits=E_TITLE, surfaces=Counter({"debugging": 40}), reason="heading",
                       pages=pages)
        self.assertIn("debugging", {entry.heading for entry in make_entries([subject], labels, cap=6)})
