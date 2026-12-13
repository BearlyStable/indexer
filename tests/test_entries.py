from collections import Counter
import unittest

from book_indexer.build import bare_cmdlet, make_entries
from book_indexer.labels import Label
from book_indexer.terms import E_TITLE, PageEvidence, Term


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
