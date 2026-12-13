from types import SimpleNamespace
import unittest

from book_indexer.layout import is_listing


def page(*texts):
    return [SimpleNamespace(text=text) for text in texts]


class ListingTests(unittest.TestCase):
    def test_contents_with_dotted_leaders(self):
        lines = page("Contents", *(f"Chapter {n} . . . . . . . . . . . . {n * 7}" for n in range(1, 13)))
        self.assertTrue(is_listing(lines))
        self.assertTrue(is_listing(page(*(f"Section {n} ................ {n + 3}" for n in range(1, 13)))))

    def test_back_of_book_index(self):
        lines = page(*(f"term{n}, {n * 5}, {n * 5 + 20}" for n in range(1, 15)))
        self.assertTrue(is_listing(lines))

    def test_cracker_status_output_is_not_a_listing(self):
        lines = page("Session..........: hashcat", "Status...........: Cracked", "Hash.Mode........: 5600 (NetNTLMv2)",
                     "Hash.Target......: user::DOMAIN:1122334455667788", "Time.Started.....: Mon Sep 1 (2 secs)",
                     "Time.Estimated...: Mon Sep 1 (2 secs)", "Guess.Base.......: File (rockyou.txt)",
                     "Guess.Queue......: 1/1 (100.00%)", "Speed.#1.........:   120 kH/s", "Recovered........: 1/1 (100.00%)",
                     "Progress.........: 14344385/14344385 (100.00%)", "Started: Mon Sep 1", "Stopped: Mon Sep 1")
        self.assertFalse(is_listing(lines))

    def test_network_adapter_output_is_not_a_listing(self):
        lines = page("Host Name . . . . . . . . . . . . : dc01", "Primary Dns Suffix  . . . . . . . : corp.example",
                     "Node Type . . . . . . . . . . . . : Hybrid", "IP Routing Enabled. . . . . . . . : No",
                     "IPv4 Address. . . . . . . . . . . : 10.0.0.5", "Subnet Mask . . . . . . . . . . . : 255.255.255.0",
                     "Default Gateway . . . . . . . . . : 10.0.0.1", "DNS Servers . . . . . . . . . . . : 10.0.0.2",
                     "NetBIOS over Tcpip. . . . . . . . : Enabled")
        self.assertFalse(is_listing(lines))

    def test_log_lines_ending_in_the_same_number_are_not_a_listing(self):
        lines = page(*('10.0.0.1 - - [01/Sep/2025] "GET / HTTP/1.1" 200 512 "-" "curl/7.58.0"' for _ in range(30)))
        self.assertFalse(is_listing(lines))


if __name__ == "__main__":
    unittest.main()
