#!/usr/bin/env python3
"""Validator copy for dku_03_marketing (shared common/validate.py is NOT edited).
Why: common/validate.py compares ROUND(x,2) strings, so a value that is exactly on a .xx5 boundary
in the reference (e.g. avg 91.795) fails when the engine's double differs by 1 ulp. The brief's
stated rule is numeric tolerance 0.01, so this copy compares |a-b| <= 0.01 per numeric column.
Also: '' and NULL are both treated as empty (DSS semantics), on BOTH sides.
Rows are matched on their non-numeric columns (multiset), numeric columns compared with tolerance.
Usage: MIG_SCHEMA=cat.sch validate_tol.py table [table ...]   (expected CSV = <repo>/expected/<table>.csv)"""
import csv, os, sys
from collections import defaultdict

COMMON = os.path.expanduser("~/lakeflow_migration_skills_work/complex_2026_12/common")
sys.path.insert(0, COMMON)
from run_sql import run  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(os.path.dirname(HERE), "expected")
S = os.environ["MIG_SCHEMA"]
NUMERIC = ("int", "bigint", "double", "decimal", "float", "long", "smallint", "tinyint")
TOL = 0.01


def norm_str(v):
    return "" if v is None else str(v).strip()


def norm_ts(v):
    """'2026-03-01T09:00:00Z' and '2026-03-01 09:00:00' both -> '2026-03-01 09:00:00'."""
    if v is None or v == "":
        return ""
    return str(v).strip().replace("T", " ").rstrip("Z")[:19]


def fmt_num(v):
    return None if v is None or v == "" else float(v)


def main(tables):
    results = []
    for t in tables:
        _, desc = run(f"DESCRIBE TABLE {S}.{t}", show=False)
        schema = [(r[0], r[1].lower()) for r in desc if r[0] and not r[0].startswith("#")]
        cols = [c for c, _ in schema]
        types = {c.lower(): ty for c, ty in schema}
        exp_path = os.path.join(EXP, f"{t}.csv")
        with open(exp_path, newline="", encoding="utf-8") as f:
            rd = csv.DictReader(f)
            exp_cols = rd.fieldnames
            exp_rows = list(rd)
        missing = [c for c in exp_cols if c.lower() not in types]
        if missing:
            results.append((t, "COLUMNS", f"missing in actual: {missing}"))
            continue
        _, act_rows_raw = run(f"SELECT {', '.join('`%s`' % c for c in exp_cols)} FROM {S}.{t}", show=False)
        ncols = exp_cols
        is_num = {c: types[c.lower()].split("(")[0] in NUMERIC for c in ncols}
        str_cols = [c for c in ncols if not is_num[c]]
        ts_cols = {c for c in str_cols if types[c.lower()].startswith("timestamp")}
        num_cols = [c for c in ncols if is_num[c]]

        def split_row(vals, is_actual):
            d = dict(zip(ncols, vals)) if is_actual else vals
            key = tuple((norm_ts(d[c]) if c in ts_cols else norm_str(d[c])) for c in str_cols)
            nums = tuple(fmt_num(d[c]) if d[c] not in (None, "") else None for c in num_cols)
            return key, nums

        act = defaultdict(list)
        for r in act_rows_raw:
            k, n = split_row(r, True)
            act[k].append(n)
        exp = defaultdict(list)
        for r in exp_rows:
            k, n = split_row({c: (None if r[c] == "" else r[c]) for c in ncols}, False)
            exp[k].append(n)

        def eq(a, b):
            for x, y in zip(a, b):
                if x is None or y is None:
                    if (x is None) != (y is None):
                        return False
                elif abs(x - y) > TOL + 1e-9:
                    return False
            return True

        only_a, only_e, bad_num = 0, 0, []
        for k in set(act) | set(exp):
            A, E = list(act.get(k, [])), list(exp.get(k, []))
            for e in list(E):
                m = next((a for a in A if eq(a, e)), None)
                if m is None:
                    only_e += 1
                    if len(bad_num) < 4:
                        bad_num.append(("expected", k, e))
                else:
                    A.remove(m)
                    E.remove(e)
            only_a += len(A)
            for a in A[:max(0, 4 - len(bad_num))]:
                bad_num.append(("actual", k, a))
            only_e += 0
        n_act = sum(len(v) for v in act.values())
        ok = only_a == 0 and only_e == 0
        results.append((t, "PASS" if ok else "FAIL",
                        f"actual {n_act} rows | expected {len(exp_rows)} rows | only-in-actual {only_a} | only-in-expected {only_e}"))
        if not ok:
            print(f"--- {t}: differing rows (numeric cols {num_cols})")
            for side, k, n in bad_num[:6]:
                print("  ", side, k, n)
    print()
    for t, s, m in results:
        print(f"{s:5s} {t:28s} {m}")
    print(f"\n{sum(1 for _, s, _ in results if s == 'PASS')}/{len(results)} outputs match")
    return results


if __name__ == "__main__":
    main(sys.argv[1:])
