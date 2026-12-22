"""Grounding check for lines the model proposes (added in v2).

Why this exists
  v1 checks every line against the distributor's records: the product exists,
  the unit matches, the quantity is normal for this customer, any stated price
  equals the contract. Those checks catch a model that invents a product. They
  do not catch a believable mistake: medium gloves read as large, or "two cases"
  read as 12. Both pass every record check and go in as a wrong order.

  On the 1,200-email volume set, the mid model let 11 such orders through in v1
  (see evals/RESULTS.md). Each one costs the customer about 20 minutes to fix and
  costs us a credit.

What it checks
  For each line the model proposes, the product and the quantity have to be
  found together in the email, in the same clause ("two cases of medium gloves").
  The product is found through data/product_aliases.csv (the words customers use
  for each product, kept per distributor during onboarding) and the customer's
  own item codes. For "same as last time" emails, a line is grounded if it
  matches the customer's last order, unless the email names that product with a
  new quantity.

  A line that can't be grounded sends the email to a person with a draft and the
  reason (not_grounded:SKU). Nothing is ever entered on a guess.

What it costs
  Some correct orders get held because the customer wrote something the alias
  list doesn't know ("TP", "sani gel") or a quantity that is ambiguous ("a couple
  of"). Those are false holds: 3 minutes of review instead of 0. The scorecard
  tracks them as a counter-metric (C1) so this check can't quietly eat the gains.

This module reads text only. It never calls a model and never changes a line.
"""
import csv
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.normpath(os.path.join(HERE, "..", "data"))

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
}
# Phrases that mean a number. Checked before single words, longest first.
NUMBER_PHRASES = [("half a dozen", 6), ("two dozen", 24), ("a dozen", 12), ("dozen", 12)]
# Phrases that sound like a number but aren't one. "A couple" can mean 2 or 3.
AMBIGUOUS = [r"\ba couple of\b", r"\ba couple\b", r"\ba few\b", r"\bsome\b"]
# Numbers that describe the product, not how many: 12 oz, 5 litre, 35 qt, 800 ft, 70%.
MEASURE = re.compile(r"\b\d+(\.\d+)?\s?(oz|l|litre|liter|litres|liters|ml|ft|qt|in|x\s?\d+)\b|\d+(\.\d+)?\s?%")
MONEY = re.compile(r"\$\s?\d[\d,]*(\.\d+)?")
CLAUSE_SPLIT = re.compile(r",\s+|;|\n|\s+and\s+|\s+plus\s+|\s+&\s+|[.?!](?:\s+|$)")
REPEAT = re.compile(r"\b(repeat (our|the|my) (last|previous) order|same as last (time|week|order)|"
                    r"same order as last|usual order|same again|same as before|last order again)\b")


def load_aliases(path=None):
    """{sku: [alias, ...]}, lower case."""
    out = {}
    with open(path or os.path.join(DATA, "product_aliases.csv"), newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["sku"], []).append(r["alias"].strip().lower())
    return out


def _alias_patterns(aliases, extra=None):
    """(compiled pattern, sku, alias) for every alias, longest alias first."""
    pairs = [(a, s) for s, al in aliases.items() for a in al]
    pairs += [(a.lower(), s) for a, s in (extra or {}).items()]
    pairs.sort(key=lambda p: -len(p[0]))
    return [(re.compile(r"(?<![\w-])" + re.escape(a) + r"(?![\w-])"), s, a) for a, s in pairs]


def products_in(clause, patterns):
    """SKUs named in a clause, and the clause with those names blanked out.

    Longest alias wins, so "lids for the 12 oz cups" names the lids, not the cups.
    """
    found, text = set(), clause
    for pat, sku, _ in patterns:
        def blank(m):
            found.add(sku)
            return " " * len(m.group(0))
        text = pat.sub(blank, text)
    return found, text


def numbers_in(text):
    """Quantities written in a piece of text, as a set of ints. Empty if ambiguous."""
    t = re.sub(r"\([^)]*\)", " ", text)                         # "(the 5 litre one)" describes, doesn't count
    t = MONEY.sub(" ", t)
    t = MEASURE.sub(" ", t)
    for pat in AMBIGUOUS:
        t = re.sub(pat, " ", t)
    nums = set()
    for phrase, n in NUMBER_PHRASES:
        if re.search(r"\b" + phrase + r"\b", t):
            nums.add(n)
            t = re.sub(r"\b" + phrase + r"\b", " ", t)
    for m in re.finditer(r"\b(\d+)\s?x\b|\bx\s?(\d+)\b|\b(\d+)\b", t):
        nums.add(int(next(g for g in m.groups() if g)))
    for w, n in NUMBER_WORDS.items():
        if re.search(r"\b" + w + r"\b", t):
            nums.add(n)
    if not nums and re.search(r"\b(a|an)\s+(case|box|jug|pack|tub|roll|bag|broom|mop|kit)\b", t):
        nums.add(1)
    return nums


def clauses(body):
    return [c.strip() for c in CLAUSE_SPLIT.split(body.lower()) if c and c.strip()]


def check(body, lines, catalog, aliases, customer_codes=None, last_order=None):
    """Return a list of flags, one per line that can't be grounded in the email.

    body            the email text
    lines           the model's lines: [{"sku", "qty", "uom"}, ...]
    catalog         {sku: row}; lines with unknown SKUs are left to the record checks
    aliases         from load_aliases()
    customer_codes  {customer_code: sku} for this customer
    last_order      [{"sku", "qty", "uom"}, ...] for this customer
    """
    extra = dict(customer_codes or {})
    extra.update({s.lower(): s for s in catalog})            # the SKU itself, for tables and lists
    patterns = _alias_patterns(aliases, extra)
    mentions = {}                                             # sku -> set of numbers seen with it
    for c in clauses(body):
        skus, rest = products_in(c, patterns)
        nums = numbers_in(rest)
        for s in skus:
            mentions.setdefault(s, set()).update(nums)

    repeat = bool(REPEAT.search(body.lower()))
    last = {(l["sku"], int(l["qty"])) for l in (last_order or [])}
    flags = []
    for ln in lines:
        sku, qty = ln["sku"], int(ln["qty"])
        if sku not in catalog:
            continue                                          # the record checks flag unknown products
        if sku in mentions and mentions[sku]:
            ok = qty in mentions[sku]                         # named with a number: that number rules
        elif repeat:
            ok = (sku, qty) in last
        else:
            ok = False                                        # product or quantity not in the email
        if not ok:
            flags.append(f"not_grounded:{sku}")
    if repeat and not flags:
        named = {s for s in mentions if mentions[s]}
        missing = {s for s, _ in last} - {l["sku"] for l in lines} - named
        flags += [f"missing_from_repeat:{s}" for s in sorted(missing)]
    return flags
