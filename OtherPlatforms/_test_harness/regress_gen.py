"""Build every spec with an OLD and a NEW designer_gen.py and compare the generated cells.
Usage: OLD_GEN=/path/old/designer_gen.py [NEW_GEN=...] python3 regress_gen.py spec1.json ...
The old generator needs its designer_templates.json next to it."""
import json, sys, glob, os, importlib.util, io, contextlib, re
def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
old = load(os.environ["OLD_GEN"], "g_old")   # e.g. git show HEAD:<skill>/designer_gen.py > /tmp/g/designer_gen.py (+ templates)
new = load(os.environ.get("NEW_GEN", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "informaticaToLakeflowDesigner", "designer_gen.py")), "g_new")
def norm(nb):
    return ["".join(c["source"]) for c in nb["cells"]]
files = sys.argv[1:]
same = diff = 0
for f in files:
    sp = json.load(open(f))
    if "nodes" not in sp: continue
    try: a = norm(old.build(json.loads(json.dumps(sp))))
    except Exception as e: a = ["OLD ERROR " + str(e)]
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try: b = norm(new.build(json.loads(json.dumps(sp))))
        except Exception as e: b = ["NEW ERROR " + str(e)]
    if a == b: same += 1; w = err.getvalue().strip(); print("SAME", f, ("| " + w[:200]) if w else "")
    else:
        diff += 1; print("DIFF", f)
        for x, y in zip(a, b):
            if x != y:
                xs, ys = x.splitlines(), y.splitlines()
                for i,(l1,l2) in enumerate(zip(xs, ys)):
                    if l1 != l2: print("   -", l1[:160]); print("   +", l2[:160]); break
                else: print("   len", len(xs), len(ys))
        if len(a) != len(b): print("   cells", len(a), len(b), b[0][:300] if b and b[0].startswith("NEW") else "")
print("same", same, "diff", diff)
