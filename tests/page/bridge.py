"""DuckDB for the offline page test: one JSON request per line in, one answer per line out.
Stands in for DuckDB-WASM, which needs a real browser. Same engine version (DuckDB 1.1)."""
import datetime
import decimal
import json
import os
import sys
import tempfile

import duckdb

TMP = tempfile.mkdtemp(prefix="apl_page_")
con = duckdb.connect()


def conv(v):
    if isinstance(v, (datetime.date, datetime.datetime)):
        return str(v)
    if isinstance(v, decimal.Decimal):
        return float(v)
    return v


for line in sys.stdin:
    m = json.loads(line)
    try:
        if m["op"] == "register":
            with open(os.path.join(TMP, m["name"]), "w") as f:
                f.write(m["text"])
            out = None
        else:
            cur = con.execute(m["sql"].replace("read_csv_auto('", "read_csv_auto('" + TMP + "/"))
            out = ([{c[0]: conv(v) for c, v in zip(cur.description, r)} for r in cur.fetchall()]
                   if cur.description else [])
        print(json.dumps({"id": m["id"], "ok": out}), flush=True)
    except Exception as e:  # report the error to the page, like DuckDB-WASM would
        print(json.dumps({"id": m["id"], "err": str(e)}), flush=True)
