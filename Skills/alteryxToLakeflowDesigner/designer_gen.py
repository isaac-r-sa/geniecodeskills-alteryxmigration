#!/usr/bin/env python3
"""
designer_gen.py (v2.1, 2026-12): build a Lakeflow Designer (.designer.ipynb) file from a pipeline spec.

Emits the current operator versions with the run() bodies that the Designer UI generated (captured from
UI-saved Designer files, see designer_templates.json -> "v2"), plus the older verified 1.0.0 templates
for operators without a newer capture (pivot, limit, ai_function, transform-expressions).

Default versions:  source 3.0.0 | transform 3.0.0 (Select) | prepare 3.0.0 | filter 3.0.0 (filtered_data +
excluded_data) | join 4.0.0 (split_join default, match_case, multi-table) | aggregate 2.0.0 (COUNT_DISTINCT,
expression arguments) | combine 2.0.0 (one variadic 'data' port, union_by_name) | sort 1.0.0 | unique 1.0.0
(order by) | output 4.0.0 (overwrite/append/merge, pass-through 'result' port) | sql 1.0.0 | python 2.0.0 |
html 1.0.0 | multi_row_formula (only if captured) | legacy: pivot/limit/ai_function 1.0.0, transform 1.0.0.

Spec:
{"name": "...", "readme": "markdown", "nodes": [
   {"id": "src", "template": "source", "config": {"table_source": {"tableName": "cat.sch.t"}}},
   {"id": "prep", "template": "prepare", "config": {"actions": [{"type": "formula", "target": "x", "expression": "a+b"}]},
    "inputs": ["src"]},
   {"id": "f", "template": "filter", "config": {"condition": "x > 0"}, "inputs": ["prep"]},
   {"id": "j", "template": "join", "config": {"join_type": "left", "match_case": true,
      "conditions": [{"left_input": 0, "right_input": 1, "join_keys": [{"left": "k", "right": "k"}], "join_conditions": ""}]},
    "inputs": [{"node": "f", "output_port": "excluded_data"}, "other"]},
   {"id": "o", "template": "output", "config": {"catalog": "c", "schema": "s", "table_name": "t", "write_mode": "merge",
      "merge_keys": ["k"]}, "inputs": ["j"]}]}
Inputs: node id (default output port) or {"node", "output_port"?, "input_port"?}. "version" on a node overrides
the default version; "parent" puts the node into a group (template: group, config {}, "dimensions").
Usage: python3 designer_gen.py spec.json out.designer.ipynb
"""
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = json.load(open(os.path.join(HERE, "designer_templates.json")))
V2 = TPL.get("v2", {})                       # {"bodies": {"tmpl@ver": body}, "ports": {...}}

DEFAULT_VERSION = {"source": "3.0.0", "transform": "3.0.0", "prepare": "3.0.0", "filter": "3.0.0", "join": "4.0.0",
                   "aggregate": "2.0.0", "combine": "2.0.0", "sort": "1.0.0", "unique": "1.0.0", "output": "4.0.0",
                   "sql": "1.0.0", "python": "2.0.0", "html": "1.0.0", "multi_row_formula": "1.0.0",
                   "pivot": "1.0.0", "limit": "1.0.0", "ai_function": "1.0.0", "markdown": None, "group": None,
                   "inline_udo": "1.0.0"}
PORTS = {"source": ["data"], "transform": ["transformed_data"], "prepare": ["prepared_data"],
         "filter": ["filtered_data", "excluded_data"], "join": ["joined_data", "left_unmatched", "right_unmatched"],
         "aggregate": ["aggregated_data"], "combine": ["combined_data"], "sort": ["sorted_data"], "unique": ["unique_data"],
         "output": ["result"], "sql": ["result"], "python": ["result"], "html": [], "multi_row_formula": ["result"],
         "pivot": ["pivoted_data"], "limit": ["limited_data"], "ai_function": ["ai_data"], "inline_udo": ["data"]}
LEGACY_PORTS = {"filter": ["filtered_data"], "join": ["joined_data"], "output": [], "transform": ["transformed_data"]}
LIST_INPUT = {"sql", "python", "combine", "html"}
META = '{"is_preview": False, "is_focused_preview": False, "is_disabled": False}'


def _y_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return json.dumps(v)
    return json.dumps(str(v), ensure_ascii=False)


def _y(v, ind):
    pad, out = " " * ind, []
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, str) and "\n" in x:
                out.append(f"{pad}{k}: |-")
                out += [f"{pad}  {line}" if line else "" for line in x.split("\n")]
            elif isinstance(x, (dict, list)) and x:
                out.append(f"{pad}{k}:")
                out += _y(x, ind + 2)
            elif isinstance(x, (dict, list)):
                out.append(f"{pad}{k}: {'{}' if isinstance(x, dict) else '[]'}")
            else:
                out.append(f"{pad}{k}: {_y_scalar(x)}")
    elif isinstance(v, list):
        for x in v:
            if isinstance(x, dict) and x:
                sub = _y(x, ind + 2)
                sub[0] = f"{pad}- " + sub[0].lstrip()
                out += sub
            elif isinstance(x, str) and "\n" in x:
                out.append(f"{pad}- |-")
                out += [f"{pad}  {line}" for line in x.split("\n")]
            else:
                out.append(f"{pad}- {_y_scalar(x)}")
    return out


def _py(v, ind=0):
    pad, pad2 = " " * ind, " " * (ind + 4)
    if v is None:
        return "None"
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[]" if not v else "[\n" + ",\n".join(pad2 + _py(x, ind + 4) for x in v) + "\n" + pad + "]"
    if isinstance(v, dict):
        return "{}" if not v else "{\n" + ",\n".join(f"{pad2}{json.dumps(k)}: {_py(x, ind + 4)}" for k, x in v.items()) + "\n" + pad + "}"
    raise TypeError(type(v))


def _ver(n):
    if "version" in n:
        return n["version"]
    t, c = n["template"], n.get("config", {})
    # backwards compatibility: specs written for the Nov-2 generator keep their verified 1.0.0 bodies
    if t == "transform" and "expressions" in c:
        return "1.0.0"
    if t == "join" and ("expressions" in c or isinstance(c.get("join_conditions"), str)) and "conditions" not in c:
        return "1.0.0"
    if t == "output" and "output_type" not in c:
        return "1.0.0"
    if t == "filter" and "condition_model" not in c:
        return "1.0.0"
    if t == "aggregate" and any("alias" not in a for a in c.get("aggregations", [])):
        return "1.0.0"
    return DEFAULT_VERSION.get(t)


def _ports(n):
    t, v = n["template"], _ver(n)
    if v == "1.0.0" and t in LEGACY_PORTS:
        return LEGACY_PORTS[t]
    if t == "filter" and v and v.startswith("1"):
        return ["filtered_data"]
    return PORTS[t]


def _body(n):
    t, v = n["template"], _ver(n)
    key = f"{t}@{v}"
    if key in V2.get("bodies", {}):
        return V2["bodies"][key]
    if t in TPL["bodies"] and (v == "1.0.0" or v is None):
        return TPL["bodies"][t]
    raise ValueError(f"{n['id']}: no verified body for {key}. Capture it from a UI-saved Designer file first.")


def _norm_inputs(node, by_id):
    res = []
    for i, inp in enumerate(node.get("inputs", [])):
        d = {"node": inp} if isinstance(inp, str) else dict(inp)
        up = by_id[d["node"]]
        d.setdefault("output_port", _ports(up)[0])
        if "input_port" not in d:
            d["input_port"] = (["left", "right"][i] if node["template"] == "join" and _ver(node) in ("1.0.0", "3.0.0", "4.0.0") and len(node["inputs"]) == 2
                               else ("data_%d" % i if node["template"] == "combine" and _ver(node) is None else "data"))
        res.append(d)
    return res


def _layout(nodes, by_id):
    depth, lanes = {}, {}
    def dep(nid):
        if nid not in depth:
            ins = [i if isinstance(i, str) else i["node"] for i in by_id[nid].get("inputs", [])]
            depth[nid] = 0 if not ins else 1 + max(dep(x) for x in ins)
        return depth[nid]
    for n in nodes:
        if n["template"] == "group":
            continue
        d = dep(n["id"]); lane = lanes.get(d, 0); lanes[d] = lane + 1
        n.setdefault("x", 300 * d); n.setdefault("y", 155 * lane + 360)


def _python_body(n):
    body = _body(n)
    head_end = body.find('    result = data[0] if data else spark.createDataFrame([], "col: string")')
    tail = body.find('\n# generated from the system\nif "ld_display_outputs"')
    if head_end < 0 or tail < 0:
        raise ValueError("python 2.0.0 body layout changed: re-capture it")
    head = body[:head_end] + '    result = data[0] if data else spark.createDataFrame([], "col: string")\n\n'
    user = "\n".join(("    " + l) if l else "" for l in n["config"].get("code", "").split("\n"))
    return head + user + '\n\n    return {"result": result}\n' + body[tail:]


def _code_cell(n, inputs):
    t, v, cfg = n["template"], _ver(n), dict(n.get("config", {}))
    hdr = {"id": n["id"], "template": t}
    if v:
        hdr["templateVersion"] = v
    hdr["name"] = n.get("name", n["id"])
    if n.get("parent"):
        hdr["parentId"] = n["parent"]
    hdr["position"] = {"x": n["x"], "y": n["y"]}
    hdr["description"] = {"text": n.get("desc", ""), "hash": ""}
    hdr["previewMode"] = "full" if t == "output" else "1000"
    hdr["config"] = cfg
    hdr["input"] = [{"node": i["node"], "input_port": i["input_port"], "output_port": i["output_port"]} for i in inputs]
    yaml_txt = "\n".join(_y(hdr, 0))

    if t == "inline_udo":
        u = n["_udo"]
        hdr["template"] = "inline_udo_" + u["uuid"]
        pre = V2["bodies"]["sort@1.0.0"]
        body, wcfg = "# generated from the system\n" + u["code"].rstrip() + "\n" + pre[pre.find('\n# generated from the system\nif "ld_display_outputs"'):], cfg
    elif t == "python" and v == "2.0.0":
        body, wcfg = _python_body(n), {"is_preview": False}
    elif t == "python":
        user = cfg.get("code", "")
        body = TPL["bodies"]["python_head"] + "\n" + "\n".join(("    " + l) if l else "" for l in user.split("\n")) + '\n\n    return {"result": result}'
        wcfg = {}
    else:
        body, wcfg = _body(n), cfg

    if t in LIST_INPUT and not (t == "combine" and v is None):
        srcs = [{"node": i["node"], "output_port": i["output_port"], "name": i["node"], "df_name": i["node"]} for i in inputs]
        lst = "[\n" + ",\n".join(f'        ctx["{i["node"]}.{i["output_port"]}"]' for i in inputs) + "\n    ]" if inputs else "[]"
        inputs_txt = "{\n    \"data\": " + lst + ",\n    \"data__sources\": " + _py(srcs, 4) + "\n}"
    elif inputs:
        inputs_txt = "{\n" + ",\n".join(f'    "{i["input_port"]}": ctx["{i["node"]}.{i["output_port"]}"]' for i in inputs) + "\n}"
    else:
        inputs_txt = "{}"
    wiring = ("# generated from the system\nctx = globals().setdefault(\"ctx\", {})\n"
              f"config = {_py(wcfg)}\n" + (f'config["meta_state"] = {META}\n' if v and v != "1.0.0" or t == "sql" else "")
              + f"inputs = {inputs_txt}\nout = run(config, inputs, spark)\n")
    for p in _ports(n):
        wiring += f'ctx["{n["id"]}.{p}"] = out["{p}"]\n'
    src = f'"""\n{yaml_txt}\n"""\n\n{body}\n\n{wiring}'
    meta = json.loads(json.dumps(TPL["code_cell_metadata"]))
    meta["application/vnd.databricks.v1+cell"]["nuid"] = str(uuid.uuid4())
    return {"cell_type": "code", "execution_count": 0, "metadata": meta, "outputs": [], "source": src.splitlines(keepends=True)}


def _md_cell(nid, md, x, y, w=760, h=330, template="markdown", parent=None):
    hdr = {"id": nid, "template": template, "name": nid}
    if parent:
        hdr["parentId"] = parent
    hdr.update({"position": {"x": x, "y": y}, "dimensions": {"width": w, "height": h}, "config": {"md": md} if template == "markdown" else {}})
    src = "---\n" + "\n".join(_y(hdr, 0)) + "\n---"
    meta = json.loads(json.dumps(TPL["md_cell_metadata"]))
    meta["application/vnd.databricks.v1+cell"]["nuid"] = str(uuid.uuid4())
    return {"cell_type": "markdown", "metadata": meta, "source": src.splitlines(keepends=True)}


import re as _re
_IDENT = _re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _prepare_specs(nodes, by_id):
    """Spec fixes learned in the 2026-12 complex tests (see CHANGELOG_2026-12.md)."""
    for n in nodes:
        for inp in n.get("inputs", []):
            d = {"node": inp} if isinstance(inp, str) else inp
            up = by_id.get(d["node"])
            if up is None:
                raise ValueError(f"{n['id']}: input node {d['node']!r} does not exist")
            # a consumer of excluded_data needs Filter 3.0.0: without condition_model the filter would fall back to
            # 1.0.0, which has no excluded_data port (KeyError '<id>.excluded_data' at run time)
            if up["template"] == "filter" and d.get("output_port") == "excluded_data":
                up.setdefault("version", "3.0.0")
            if isinstance(inp, str) and up["template"] == "filter" and _re.search(r"(rej|err|default|dflt|excl)", n["id"], _re.I):
                sys.stderr.write(f"CHECK {n['id']}: reads {up['id']}.filtered_data (plain id = the MATCHING rows). If this is a Router "
                                 f"DEFAULT / reject branch, use {{'node': '{up['id']}', 'output_port': 'excluded_data'}}.\n")
        # Aggregate 2.0.0: columnExpr / group_bys without "type" are resolved with F.col(); an expression such as
        # CASE WHEN ... or MIN_BY(...) then fails with UNRESOLVED_COLUMN. Default: identifiers -> column, else expr.
        if n["template"] == "aggregate" and _ver(n) == "2.0.0":
            c = n.setdefault("config", {})
            for e in [a.setdefault("columnExpr", {}) for a in c.get("aggregations", [])] + list(c.get("group_bys", [])):
                if isinstance(e, dict) and "type" not in e and e.get("expr"):
                    e["type"] = "column" if _IDENT.match(e["expr"]) else "expr"
    for n in nodes:
        for inp in n.get("inputs", []):
            if isinstance(inp, dict) and inp.get("output_port") and inp["output_port"] not in _ports(by_id[inp["node"]]):
                raise ValueError(f"{n['id']}: {inp['node']} ({by_id[inp['node']]['template']}@{_ver(by_id[inp['node']])}) "
                                 f"has no output port {inp['output_port']!r}; ports: {_ports(by_id[inp['node']])}")


def build(spec):
    nodes = [dict(n) for n in spec["nodes"]]
    by_id = {n["id"]: n for n in nodes}
    for n in nodes:
        if n["template"] not in DEFAULT_VERSION:
            raise ValueError(f"{n['id']}: unknown template {n['template']}")
        if n["template"] == "output" and len(n.get("inputs", [])) != 1:
            raise ValueError(f"{n['id']}: output needs exactly one input")
    _prepare_specs(nodes, by_id)
    _layout(nodes, by_id)
    order, seen = [], set()
    def visit(nid):
        if nid in seen:
            return
        for i in by_id[nid].get("inputs", []):
            visit(i if isinstance(i, str) else i["node"])
        seen.add(nid); order.append(nid)
    for n in nodes:
        if n["template"] != "group":
            visit(n["id"])
    cells = []
    udos = {}
    for name, u in (spec.get("inline_udos") or {}).items():
        u = dict(u); u.setdefault("uuid", str(uuid.uuid5(uuid.NAMESPACE_URL, spec["name"] + "/" + name)).replace("-", "_"))
        udos[name] = u
        op = {"schema": "user-defined-operator-v0.3.0", "type": "python-run-function", "name": name, "description": u.get("description", ""),
              "config": {"type": "object", "properties": u.get("properties", {}), "required": list(u.get("properties", {}))}, "version": "1.0.0",
              "ports": {"input": [{"name": "data", "title": "Input Data", "mime": "application/vnd.databricks.dataframe"}],
                        "output": [{"name": "data", "title": "Output Data", "mime": "application/vnd.databricks.dataframe"}]},
              "run_function": {"type": "inline", "code": u["code"].rstrip() + "\n"}}
        hdr = {"id": "inline_udo_" + u["uuid"], "template": "inline_udo", "name": name, "config": {"operator": op}}
        meta = json.loads(json.dumps(TPL["md_cell_metadata"])); meta["application/vnd.databricks.v1+cell"]["nuid"] = str(uuid.uuid4())
        cells.append({"cell_type": "markdown", "metadata": meta, "source": ("---\n" + "\n".join(_y(hdr, 0)) + "\n---").splitlines(keepends=True)})
    for n in nodes:
        if n["template"] == "inline_udo":
            n["_udo"] = udos[n["udo"]]
    if spec.get("readme"):
        cells.append(_md_cell("readme", spec["readme"], 0, -40, spec.get("readme_w", 900), spec.get("readme_h", 360)))
    for n in nodes:
        if n["template"] == "group":
            d = n.get("dimensions", {"width": 900, "height": 400})
            cells.append(_md_cell(n["id"], "", n.get("x", 0), n.get("y", 0), d["width"], d["height"], "group"))
    for nid in order:
        cells.append(_code_cell(by_id[nid], _norm_inputs(by_id[nid], by_id)))
    md = json.loads(json.dumps(TPL["nb_metadata"]))
    nbm = md["application/vnd.databricks.v1+notebook"]
    nbm["notebookName"] = spec["name"] + ".designer.ipynb"
    nbm["environmentMetadata"] = {"base_environment": "", "dependencies": spec.get("dependencies", []), "environment_version": "5"}
    return {"cells": cells, "metadata": md, "nbformat": TPL.get("nbformat") or 4, "nbformat_minor": TPL.get("nbformat_minor") or 0}


if __name__ == "__main__":
    nb = build(json.load(open(sys.argv[1])))
    json.dump(nb, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
    print("wrote", sys.argv[2], "cells:", len(nb["cells"]))
