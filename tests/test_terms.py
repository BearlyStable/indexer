import unittest

from book_indexer.terms import is_noise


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
