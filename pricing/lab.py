"""Run the pricing workbench and scorecard (pricing/workbench.sql) with DuckDB in Python.

The demo page runs the same SQL in the browser. This module is used by
make_margin_case.py, make_scorecard.py and the evals.

  python3 pricing/lab.py                    # print every result with the default settings
  python3 pricing/lab.py model_tier=large   # change any setting from data/pricing_defaults.csv
  python3 pricing/lab.py agent_version=v1 sample=golden
"""
import os
import re
import sys

import duckdb

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SQL = os.path.join(ROOT, "pricing", "workbench.sql")


def statements():
    """Split workbench.sql into (name, sql) pairs on its '-- name:' markers."""
    with open(SQL) as f:
        text = f.read()
    parts = re.split(r"^-- name:\s*(\w+)\s*$", text, flags=re.M)
    return [(parts[i], parts[i + 1].strip().rstrip(";")) for i in range(1, len(parts), 2)]


def connect(**overrides):
    con = duckdb.connect()
    d = os.path.join(ROOT, "data")
    for table, f in [("runs", "runs.csv"), ("model_prices", "model_prices.csv"),
                     ("customer_tiers", "customer_tiers.csv"), ("targets", "targets.csv"),
                     ("p", "pricing_defaults.csv")]:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv_auto('{os.path.join(d, f)}')")
    # every number setting is a decimal, so a control can set 0.3 or 12.5
    for name, typ in con.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'p'").fetchall():
        if typ in ("BIGINT", "INTEGER", "DOUBLE", "DECIMAL"):
            con.execute(f"ALTER TABLE p ALTER {name} TYPE DOUBLE")
    for k, v in overrides.items():
        val = f"'{v}'" if isinstance(v, str) else v
        con.execute(f"UPDATE p SET {k} = {val}")
    return con


def run_all(con):
    """Run every statement; return {name: list of dict rows} for the SELECTs."""
    out = {}
    for name, sql in statements():
        cur = con.execute(sql)
        body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        if body.lstrip().upper().startswith(("SELECT", "WITH")):
            cols = [c[0] for c in cur.description]
            out[name] = [dict(zip(cols, row)) for row in cur.fetchall()]
    return out


def lab(**overrides):
    return run_all(connect(**overrides))


if __name__ == "__main__":
    ov = {}
    for a in sys.argv[1:]:
        k, v = a.split("=", 1)
        try:
            v = float(v)
        except ValueError:
            pass
        ov[k] = v
    for name, rows in lab(**ov).items():
        print(f"\n== {name}")
        for r in rows:
            print("  ", r)
