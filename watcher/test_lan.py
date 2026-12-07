"""Tests for the decision logic of lan.py: reading the neighbour table and the default route,
choosing which hosts to try, and learning which MAC addresses belong to the phone.

Run: python3 -I -m unittest discover -s watcher -p 'test_lan.py'
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lan as net  # noqa: E402  (the path line above has to run first)

WINDOWS_ARP = """
Interface: 192.168.1.9 --- 0x5
  Internet Address      Physical Address      Type
  192.168.1.1           02-00-00-00-00-01     dynamic
  192.168.1.8           02-00-00-00-AA-08     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static

Interface: 192.168.56.1 --- 0xc
"""

LINUX_NEIGH = """
192.168.1.1 dev wlan0 lladdr 02:00:00:00:00:01 REACHABLE
192.168.1.8 dev wlan0 lladdr 02:00:00:00:aa:08 STALE
192.168.1.30 dev wlan0  FAILED
"""

WINDOWS_ROUTE = """
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.168.1.1      192.168.1.9     40
          0.0.0.0        128.0.0.0         On-link         10.14.0.2      5
"""

PHONE = "02:00:00:00:aa:08"
TV = "02:00:00:00:00:10"
NEW = "02:00:00:00:00:12"


class ParseNeighbours(unittest.TestCase):
    def test_windows_table_keeps_hosts_and_drops_broadcast_and_multicast(self):
        self.assertEqual(
            net.parse_neighbours(WINDOWS_ARP),
            {"192.168.1.1": "02:00:00:00:00:01", "192.168.1.8": PHONE},
        )

    def test_linux_table_keeps_entries_that_have_an_address(self):
        self.assertEqual(
            net.parse_neighbours(LINUX_NEIGH),
            {"192.168.1.1": "02:00:00:00:00:01", "192.168.1.8": PHONE},
        )


class ParseRoute(unittest.TestCase):
    def test_windows_default_route_ignores_the_vpn_half_route(self):
        self.assertEqual(net.parse_route(WINDOWS_ROUTE), ("192.168.1.1", "192.168.1.9"))

    def test_windows_lowest_metric_wins(self):
        text = WINDOWS_ROUTE + "          0.0.0.0          0.0.0.0         10.0.0.1         10.0.0.7     25\n"
        self.assertEqual(net.parse_route(text), ("10.0.0.1", "10.0.0.7"))

    def test_linux_route_get(self):
        text = "1.1.1.1 via 192.168.1.1 dev wlan0 src 192.168.1.9 uid 1000\n    cache\n"
        self.assertEqual(net.parse_route(text), ("192.168.1.1", "192.168.1.9"))

    def test_nothing_readable(self):
        self.assertEqual(net.parse_route("garbage"), (None, None))


class Plan(unittest.TestCase):
    def plan(self, probe, neigh, **kw):
        kw.setdefault("phone_macs", {PHONE})
        kw.setdefault("other_macs", {TV})
        kw.setdefault("skip", {"192.168.1.1", "192.168.1.9"})
        kw.setdefault("last_ip", "192.168.1.8")
        return net.plan(probe, neigh, **kw)

    def test_phone_at_a_new_address_is_found_by_its_mac_and_goes_first(self):
        probe = {"192.168.1.5": "refused", "192.168.1.23": "refused"}
        neigh = {"192.168.1.5": NEW, "192.168.1.23": PHONE}
        self.assertEqual(
            self.plan(probe, neigh),
            [("192.168.1.23", "refused", "phone"), ("192.168.1.5", "refused", "unknown")],
        )

    def test_a_host_known_to_be_another_device_is_never_tried_even_with_5555_open(self):
        probe = {"192.168.1.10": "open"}
        self.assertEqual(self.plan(probe, {"192.168.1.10": TV}), [])

    def test_gateway_and_this_machine_are_never_tried(self):
        probe = {"192.168.1.1": "refused", "192.168.1.9": "open"}
        self.assertEqual(self.plan(probe, {}), [])

    def test_open_fixed_port_goes_before_a_sweep_within_the_same_class(self):
        probe = {"192.168.1.4": "refused", "192.168.1.30": "open"}
        neigh = {"192.168.1.4": NEW, "192.168.1.30": "aa:bb:cc:00:00:01"}
        self.assertEqual(
            self.plan(probe, neigh),
            [("192.168.1.30", "open", "unknown"), ("192.168.1.4", "refused", "unknown")],
        )

    def test_last_address_counts_as_the_phone_when_no_mac_is_known_for_it(self):
        probe = {"192.168.1.8": "refused"}
        self.assertEqual(self.plan(probe, {}), [("192.168.1.8", "refused", "phone")])

    def test_last_address_now_held_by_another_device_is_skipped(self):
        probe = {"192.168.1.8": "refused"}
        self.assertEqual(self.plan(probe, {"192.168.1.8": TV}), [])

    def test_last_address_with_a_new_mac_is_only_unknown(self):
        probe = {"192.168.1.8": "refused"}
        self.assertEqual(self.plan(probe, {"192.168.1.8": NEW}), [("192.168.1.8", "refused", "unknown")])

    def test_addresses_sort_by_number_not_by_text(self):
        probe = {"192.168.1.10": "refused", "192.168.1.9": "refused", "192.168.1.2": "refused"}
        got = self.plan(probe, {}, skip=set(), last_ip=None)
        self.assertEqual([ip for ip, _, _ in got], ["192.168.1.2", "192.168.1.9", "192.168.1.10"])


class Learn(unittest.TestCase):
    def test_learns_the_phone_mac_and_every_other_host_alive_at_the_same_time(self):
        probe = {"192.168.1.8": "open", "192.168.1.10": "refused", "192.168.1.5": "open"}
        neigh = {"192.168.1.8": PHONE, "192.168.1.10": TV, "192.168.1.5": NEW, "192.168.1.1": "02:00:00:00:00:01"}
        phone, others = net.learn("192.168.1.8", probe, neigh, set(), set())
        self.assertEqual(phone, {PHONE})
        self.assertEqual(others, {TV, NEW})

    def test_a_table_entry_that_did_not_answer_now_is_not_learned_as_another_device(self):
        # A stale row can be the phone's own previous address under a MAC not seen yet.
        neigh = {"192.168.1.8": PHONE, "192.168.1.11": "02:00:00:00:aa:11"}
        phone, others = net.learn("192.168.1.8", {"192.168.1.8": "open"}, neigh, set(), set())
        self.assertEqual(others, set())

    def test_a_known_phone_mac_is_never_filed_under_other_devices(self):
        old = "02:00:00:00:aa:11"
        probe = {"192.168.1.8": "open", "192.168.1.11": "refused"}
        neigh = {"192.168.1.8": PHONE, "192.168.1.11": old}
        phone, others = net.learn("192.168.1.8", probe, neigh, {old}, set())
        self.assertEqual(phone, {old, PHONE})
        self.assertEqual(others, set())

    def test_a_mac_once_filed_as_another_device_moves_when_it_proves_to_be_the_phone(self):
        phone, others = net.learn("192.168.1.8", {"192.168.1.8": "open"}, {"192.168.1.8": PHONE}, set(), {PHONE, TV})
        self.assertEqual(phone, {PHONE})
        self.assertEqual(others, {TV})

    def test_no_mac_for_the_phone_address_changes_nothing_about_the_phone(self):
        phone, others = net.learn("192.168.1.8", {"192.168.1.8": "open"}, {}, {PHONE}, {TV})
        self.assertEqual((phone, others), ({PHONE}, {TV}))


class Prefixes(unittest.TestCase):
    def test_one_prefix_per_network_without_repeats_or_blanks(self):
        self.assertEqual(net.prefixes(["192.168.1.9", "192.168.1.8", None, "", "10.0.0.7"]), ["192.168.1", "10.0.0"])


class Commands(unittest.TestCase):
    def test_learn_refuses_a_phone_address_that_is_not_an_address(self):
        # What the watcher passed on 2026-12-07: a log line glued to the address. Learning from it filed the
        # phone's own MAC under the other devices.
        damaged = "2026-12-07T00:35:01Z phone serial recorded from 192.168.1.8:5555\n192.168.1.8"
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(SystemExit) as stop:
                net.main(["learn", folder, damaged])
            self.assertNotEqual(stop.exception.code, 0)
            self.assertEqual(os.listdir(folder), [])

    def test_addresses_are_told_from_anything_else(self):
        self.assertEqual(net.addresses(["192.168.1.8", "", "2026-12-07T00", "192.168.1.8\n", "999.1.1.1"]), ["192.168.1.8"])


if __name__ == "__main__":
    unittest.main()
