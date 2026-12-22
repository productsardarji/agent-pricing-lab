"""Unit tests for the v2 grounding check (agent/grounding.py).

  python3 -m unittest discover tests
"""
import os
import sys
import unittest

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "agent"))
import grounding as g  # noqa: E402
import order_agent as oa  # noqa: E402
from llm import FakeModel  # noqa: E402

REF = oa.Reference()
ALIASES = g.load_aliases()
PATTERNS = g._alias_patterns(ALIASES, {s.lower(): s for s in REF.catalog})


def line(sku, qty):
    return {"sku": sku, "qty": qty, "uom": REF.catalog[sku]["uom"]}


def check(body, lines, codes=None, last=None):
    return g.check(body, lines, REF.catalog, ALIASES, customer_codes=codes, last_order=last)


class Numbers(unittest.TestCase):
    def test_words_digits_and_dozens(self):
        self.assertEqual(g.numbers_in("send two cases"), {2})
        self.assertEqual(g.numbers_in("send 10 cases"), {10})
        self.assertEqual(g.numbers_in("a dozen mop heads"), {12})
        self.assertEqual(g.numbers_in("half a dozen brooms"), {6})
        self.assertEqual(g.numbers_in("two dozen cups"), {24})
        self.assertEqual(g.numbers_in("glass cleaner x4"), {4})
        self.assertEqual(g.numbers_in("a case of wipes"), {1})

    def test_vague_quantities_are_not_numbers(self):
        self.assertEqual(g.numbers_in("a couple of cases"), set())
        self.assertEqual(g.numbers_in("some brooms"), set())

    def test_sizes_prices_and_notes_are_not_quantities(self):
        self.assertEqual(g.numbers_in("cleaner (the 5 litre one)"), set())
        self.assertEqual(g.numbers_in("bags, 35 x 50 in"), set())
        self.assertEqual(g.numbers_in("at $36.90 like last time"), set())


class Products(unittest.TestCase):
    def test_every_alias_names_its_own_product(self):
        # If one alias sits inside another product's alias, the longer one must win.
        for sku, aliases in ALIASES.items():
            for a in aliases:
                found, _ = g.products_in(a, PATTERNS)
                self.assertEqual(found, {sku}, f"alias '{a}' should name {sku}, named {found}")

    def test_longest_name_wins(self):
        found, rest = g.products_in("five cases of lids for the 12 oz cups", PATTERNS)
        self.assertEqual(found, {"HL-1603"})
        self.assertEqual(g.numbers_in(rest), {5})          # the 12 in "12 oz" belongs to the product name

    def test_sizes_are_told_apart(self):
        self.assertEqual(g.products_in("extra large nitrile gloves", PATTERNS)[0], {"HL-1004"})
        self.assertEqual(g.products_in("large nitrile gloves", PATTERNS)[0], {"HL-1003"})
        self.assertEqual(g.products_in("medium gloves", PATTERNS)[0], {"HL-1002"})


class Check(unittest.TestCase):
    BODY = "Hi team, could you send us two cases of medium gloves and 6 boxes of ear plugs? Thanks!"

    def test_right_lines_pass(self):
        self.assertEqual(check(self.BODY, [line("HL-1002", 2), line("HL-1502", 6)]), [])

    def test_neighbouring_size_is_caught(self):
        self.assertEqual(check(self.BODY, [line("HL-1003", 2), line("HL-1502", 6)]), ["not_grounded:HL-1003"])

    def test_wrong_count_is_caught(self):
        self.assertEqual(check(self.BODY, [line("HL-1002", 12), line("HL-1502", 6)]), ["not_grounded:HL-1002"])

    def test_quantities_are_not_swapped_between_products(self):
        self.assertEqual(sorted(check(self.BODY, [line("HL-1002", 6), line("HL-1502", 2)])),
                         ["not_grounded:HL-1002", "not_grounded:HL-1502"])

    def test_unknown_names_are_held_not_guessed(self):
        self.assertEqual(check("Could we get two cases of TP?", [line("HL-1103", 2)]), ["not_grounded:HL-1103"])

    def test_one_quantity_for_two_products_is_held(self):
        # A known false hold: "3 cases each of small and medium gloves" splits into two clauses.
        flags = check("We need 3 cases each of small and medium gloves.", [line("HL-1001", 3), line("HL-1002", 3)])
        self.assertEqual(len(flags), 2)

    def test_table_rows_and_customer_codes_ground(self):
        self.assertEqual(check("HL-1603 | 10 | CS", [line("HL-1603", 10)]), [])
        self.assertEqual(check("- CPH-778 x 4", [line("HL-1003", 4)], codes={"CPH-778": "HL-1003"}), [])

    def test_repeat_order_matches_last_order(self):
        last = [line("HL-1002", 2), line("HL-1101", 4)]
        self.assertEqual(check("Same as last time please.", [line("HL-1002", 2), line("HL-1101", 4)], last=last), [])
        self.assertEqual(check("Same as last time please.", [line("HL-1002", 3), line("HL-1101", 4)], last=last),
                         ["not_grounded:HL-1002"])
        self.assertEqual(check("Same as last time please.", [line("HL-1002", 2)], last=last),
                         ["missing_from_repeat:HL-1101"])

    def test_repeat_with_a_change_uses_the_new_number(self):
        last = [line("HL-1002", 2), line("HL-1101", 4)]
        body = "Same as last time, but make the medium nitrile gloves six cases."
        self.assertEqual(check(body, [line("HL-1002", 6), line("HL-1101", 4)], last=last), [])
        self.assertEqual(check(body, [line("HL-1002", 2), line("HL-1101", 4)], last=last), ["not_grounded:HL-1002"])


class InTheAgent(unittest.TestCase):
    def test_v1_enters_a_believable_mistake_and_v2_holds_it(self):
        cust = REF.customers["maplegrovedental.example"]
        e = {"email_id": "T2", "from": "a@maplegrovedental.example", "subject": "Order", "format": "prose",
             "body": "Could you send us two cases of medium nitrile gloves?"}
        wrong = [{"is_order": True, "lines": [{"sku": "HL-1003", "qty": 2, "uom": "CS"}]}]
        v1 = oa.run(e, REF, model=FakeModel(list(wrong)), version="v1")
        v2 = oa.run(e, REF, model=FakeModel(list(wrong)), version="v2")
        self.assertEqual(v1["decision"], "touchless")
        self.assertEqual(v2["decision"], "review")
        self.assertEqual(v2["flags"], ["not_grounded:HL-1003"])
        self.assertEqual(cust["customer_id"], v2["customer_id"])


if __name__ == "__main__":
    unittest.main()
