import unittest

from book_indexer.terms import is_identifier, is_noise


class NoiseTests(unittest.TestCase):
    def test_addresses_and_random_tokens_are_noise(self):
        for heading in ("jane.roe@example.com", "SVbIG18I3eFbDXXqNGcAoeEBopvbb46IiTZVE0Rrfz", "O53XOLLEMF2GCCQ"):
            with self.subTest(heading=heading):
                self.assertTrue(is_noise(heading))

    def test_names_people_look_up_are_not(self):
        for heading in ("CommonsCollections5", "RestaurantOperationsSoapBinding", "Access-Control-Allow-Origin",
                        "pickle.HIGHEST_PROTOCOL", "ABC542", "SHA256", "AES256", "2021-Injection", "@pack_received",
                        "event ID 4624", "john.smith", "HTMLDivElement.set"):
            with self.subTest(heading=heading):
                self.assertFalse(is_noise(heading))


if __name__ == "__main__":
    unittest.main()


class IdentifierTests(unittest.TestCase):
    def test_names_built_from_several_words_are_identifiers(self):
        for name in ("DisableRestrictedAdmin", "getUserName", "FileNotFoundError", "AADIntReconAsOutsider",
                     "TLSClientConfig", "initWithURL", "denyNonFastForwards", "Sha256HashValue"):
            with self.subTest(name=name):
                self.assertTrue(is_identifier(name))

    def test_two_word_names_random_strings_and_ordinary_text_are_not(self):
        for text in ("PowerShell", "GitHub", "JavaScript", "ValueError", "Mimikatz", "SpamSpam",
                     "PswpPLuBSr", "MTyBlWXFCR", "ojG6rs6hPB09j9R", "xC9OR04c", "ICUvax2T9va5",
                     "AAAAB3NzaC1yc2EAAAADAQABAAABAQCB007n", "aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ",
                     "aaaBBBccc", "snake_case_name", "has-hyphen-parts", "$VariableNameHere", "plainlowercaseword"):
            with self.subTest(text=text):
                self.assertFalse(is_identifier(text))
