import runpy
import unittest
from pathlib import Path

select = runpy.run_path(str(Path(__file__).resolve().parents[1] / "script/select-subnets.py"))["select"]
INTERNAL, SANDBOX = "NEXUS_INTERNAL_SUBNET", "NEXUS_SANDBOX_SUBNET"


class Subnets(unittest.TestCase):
    def test_non_equal_and_mixed_families_still_check_overlap(self):
        for existing, expected in (
            ([], [240, 241]),
            (["172.31.240.0/22"], [244, 245]),
            (["172.31.240.128/25"], [241, 242]),
            (["172.31.240.12/32", "172.31.242.99/24"], [241, 243]),
            (["2001:db8::/64", "172.31.0.0/18"], [240, 241]),
        ):
            with self.subTest(existing=existing):
                chosen = select(existing, {INTERNAL: "", SANDBOX: ""})
                self.assertEqual(list(chosen.values()), [f"172.31.{n}.0/24" for n in expected])

    def test_respects_a_manually_configured_subnet_and_allocates_only_the_missing_one(self):
        self.assertEqual(select([], {INTERNAL: "", SANDBOX: "172.31.240.0/22"}), {INTERNAL: "172.31.244.0/24"})
        self.assertEqual(select([], {INTERNAL: "172.31.240.0/24", SANDBOX: ""}), {SANDBOX: "172.31.241.0/24"})
        self.assertEqual(select([], {INTERNAL: "192.0.2.0/26", SANDBOX: "192.0.2.64/26"}), {})

    def test_refuses_self_overlap_exhaustion_and_bad_configuration(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            select([], {INTERNAL: "172.31.240.0/22", SANDBOX: "172.31.243.0/24"})
        for cidr in ("172.31.240.0/20", "172.31.0.0/16"):
            with self.subTest(cidr=cidr), self.assertRaisesRegex(ValueError, "No free Nexus subnet"):
                select([cidr], {INTERNAL: "", SANDBOX: ""})
        with self.assertRaises(ValueError):
            select([], {INTERNAL: "not-a-network", SANDBOX: ""})
