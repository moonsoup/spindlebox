"""SPIndlestacks: reports defined as data, run as ctx-normalized op chains.

A report is a *stack* — a small JSON file in ``reporting_stacks/`` naming an
ordered chain of registered ops, exactly the SPIndleframe calling convention:
every op is ``ctx in → ctx out``, declares ``requires``/``provides`` ctx keys,
and the chain is validated (stack check) before it runs. Collectors put
``title`` / ``columns`` / ``rows`` into ctx; renderers turn those into
``output``. Adding a report = one stack file, plus a collector only if no
existing op computes what you need.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from spindlebox import findings_model, registry
from spindlebox.facts import projects as facts_projects
from spindlebox.schema import ScaIndex

STACK_DIR = Path(__file__).parent / "reporting_stacks"

REPORT_OPS: dict[str, dict] = {}


def report_op(name: str, requires: set[str] = frozenset(), provides: set[str] = frozenset()):
    def wrap(fn):
        REPORT_OPS[name] = {"fn": fn, "requires": set(requires), "provides": set(provides)}
        return fn
    return wrap


# ------------------------------------------------------------------ stacks

def list_stacks() -> dict[str, dict]:
    out = {}
    for path in sorted(STACK_DIR.glob("*.stack.json")):
        data = json.loads(path.read_text())
        out[data["report"]] = data
    return out


def all_stacks() -> dict[str, dict]:
    """The built-in stacks plus every installed plugin's, the latter named
    `<plugin>:<report>` so a plugin cannot shadow a built-in report."""
    from spindlebox import plugins

    return {**list_stacks(), **plugins.stacks()}


def check_stack(stack: dict) -> list[str]:
    """Compile-time validation: ops exist, ctx chain satisfied, ends with output."""
    errors = []
    have = set(stack.get("ctx", {})) | {"format"}
    for name in stack["stages"]:
        op = REPORT_OPS.get(name)
        if op is None:
            errors.append(f"unknown op '{name}' (have: {sorted(REPORT_OPS)})")
            continue
        missing = op["requires"] - have
        if missing:
            errors.append(f"op '{name}' requires {sorted(missing)} — not provided upstream")
        have |= op["provides"]
    if "output" not in have:
        errors.append("stack never provides 'output' (no renderer stage?)")
    return errors


def run_stack(stack: dict, overrides: dict | None = None) -> dict:
    errors = check_stack(stack)
    if errors:
        raise ValueError("; ".join(errors))
    ctx = {**stack.get("ctx", {}), **(overrides or {})}
    ctx.setdefault("format", stack.get("default_format", "md"))
    for name in stack["stages"]:
        ctx = REPORT_OPS[name]["fn"](ctx)
    return ctx


# ----------------------------------------------------------------- findings
#
# Beside the tabular reports: a result shape that can say a check did not run.
# See findings_model for why a table cannot.

@report_op("render.findings", requires={"results", "format"}, provides={"output"})
def render_findings(ctx):
    ctx["output"] = findings_model.render(ctx["results"], ctx.get("format", "md"),
                                         skipped=ctx.get("skipped"))
    return ctx


@report_op("findings.to_table", requires={"results"},
           provides={"title", "columns", "rows"})
def findings_to_table(ctx):
    """Flatten findings for the formats that want a grid, keeping the checks
    that did not run as rows of their own rather than dropping them."""
    columns, rows = findings_model.to_rows(ctx["results"], ctx.get("skipped"))
    ctx["title"] = ctx.get("title") or "Findings"
    ctx["columns"], ctx["rows"] = columns, rows
    return ctx


@report_op("select.projects", provides={"projects", "skipped"})
def select_projects(ctx):
    """Which projects this run is about; see facts.projects for precedence."""
    return facts_projects.select_projects(ctx)


# -------------------------------------------------------------- collectors

def _iter_indexes(ctx) -> list[tuple[str, ScaIndex]]:
    """(name, index) for the selected project, or every registered project."""
    wanted = ctx.get("project")
    out = []
    for name, entry in sorted(registry.list_projects().items()):
        if wanted and name != wanted:
            continue
        path = Path(entry["index"])
        if not path.exists():
            continue
        out.append((name, ScaIndex.from_dict(json.loads(path.read_text()))))
    return out


@report_op("collect.catalog", requires={"catalog"}, provides={"title", "columns", "rows"})
def collect_catalog(ctx):
    """A project's curated list joined to its live index.

    The catalog lives with the project (`<root>/spindle/<name>.catalog.json`, or ctx `catalog_path`):
    a `select` (file globs, kinds, optional name regex) says which items MUST be classified, and
    `entries` classify them by address with the catalog's `fields`. Every selected item without an
    entry is UNCLASSIFIED, every entry whose address is gone is STALE, so the list cannot quietly
    fall behind the code. `ignore` names selected items that deliberately need no entry.
    """
    import fnmatch
    import re

    name = ctx.get("catalog")
    if not name:
        raise ValueError("catalog report needs ctx 'catalog' (the catalog name)")
    wanted = ctx.get("project")
    rows, fields_all = [], []
    counts = {"classified": 0, "UNCLASSIFIED": 0, "STALE": 0, "ignored": 0}
    title = name
    for proj, entry in sorted(registry.list_projects().items()):
        if wanted and proj != wanted:
            continue
        root = Path(entry.get("root", "."))
        path = Path(ctx["catalog_path"]) if ctx.get("catalog_path") else root / "spindle" / f"{name}.catalog.json"
        if not path.is_file():
            rows.append({"project": proj, "status": "NO CATALOG", "address": "", "where": str(path)})
            continue
        cat = json.loads(path.read_text())
        title = cat.get("title", name)
        fields = list(cat.get("fields", []))
        fields_all += [f for f in fields if f not in fields_all]
        sel = cat.get("select", {})
        globs, excl = sel.get("files", ["*"]), sel.get("exclude_files", [])
        kinds = set(sel.get("kinds", ["function", "method"]))
        name_re = re.compile(sel["names"]) if sel.get("names") else None
        idx_path = Path(entry["index"])
        items = ScaIndex.from_dict(json.loads(idx_path.read_text())).items if idx_path.exists() else []
        by_addr = {it.address: it for it in items}
        entries, ignore = cat.get("entries", {}), cat.get("ignore", {})
        for it in items:
            if it.kind not in kinds or not any(fnmatch.fnmatch(it.file, g) for g in globs):
                continue
            if any(fnmatch.fnmatch(it.file, g) for g in excl) or (name_re and not name_re.search(it.name)):
                continue
            where = f"{it.file}:{it.span[0]}"
            if it.address in entries:
                status = "classified"
            elif it.address in ignore:
                status = "ignored"
            else:
                status = "UNCLASSIFIED"
            counts[status] += 1
            row = {"project": proj, "status": status, "address": it.address, "where": where}
            row.update({f: entries.get(it.address, {}).get(f, ignore.get(it.address, "") if f == fields[0] and status == "ignored" else "")
                        for f in fields})
            rows.append(row)
        for addr, e in entries.items():
            if addr not in by_addr:
                counts["STALE"] += 1
                rows.append({"project": proj, "status": "STALE", "address": addr, "where": "(not in index)", **{f: e.get(f, "") for f in fields}})
    order = {"UNCLASSIFIED": 0, "STALE": 1, "NO CATALOG": 2, "classified": 3, "ignored": 4}
    rows.sort(key=lambda r: (order.get(r["status"], 9), r.get(fields_all[0], "") if fields_all else "", r["address"]))
    summary = " · ".join(f"{n} {k}" for k, n in counts.items() if n or k == "classified")
    ctx.update(title=f"{title} — {summary}", columns=["project", "status", "address", "where", *fields_all], rows=rows)
    return ctx


@report_op("collect.typing_health", requires=set(), provides={"title", "columns", "rows"})
def collect_typing_health(ctx):
    """Where 'any' hides: untyped fraction per project, worst files named."""
    rows = []
    for name, idx in _iter_indexes(ctx):
        slots = 0
        anys = 0
        by_file: dict[str, list[int]] = {}
        for item in idx.items:
            f = by_file.setdefault(item.file, [0, 0])
            for p in item.signature.params:
                slots += 1
                f[0] += 1
                if "any" in p.norm_type:
                    anys += 1
                    f[1] += 1
            slots += 1
            f[0] += 1
            if "any" in item.signature.returns_norm:
                anys += 1
                f[1] += 1
        worst = sorted(by_file.items(), key=lambda kv: -kv[1][1])[:3]
        rows.append({
            "project": name,
            "items": len(idx.items),
            "type_slots": slots,
            "untyped_pct": round(100 * anys / slots, 1) if slots else 0.0,
            "worst_files": "; ".join(f"{f} ({a}/{t})" for f, (t, a) in worst if a),
        })
    ctx.update(title="Typing health — untyped ('any') share per project",
               columns=["project", "items", "type_slots", "untyped_pct", "worst_files"],
               rows=rows)
    return ctx


@report_op("collect.dup_candidates", requires=set(), provides={"title", "columns", "rows"})
def collect_dup_candidates(ctx):
    """Same signature class + same normalized name in different projects."""
    seen: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for name, idx in _iter_indexes(ctx):
        for item in idx.items:
            if item.kind not in ("function", "method"):
                continue
            key = (item.sig_class, item.name.lower().replace("_", ""))
            seen.setdefault(key, []).append((name, item.address))
    rows = []
    for (sig, _), where in sorted(seen.items()):
        projects = {p for p, _ in where}
        if len(projects) < 2:
            continue
        rows.append({
            "sig_class": sig,
            "count": len(where),
            "projects": ", ".join(sorted(projects)),
            "addresses": "; ".join(f"{p}:{a}" for p, a in where[:4]),
        })
    ctx.update(title="Duplicate candidates — same shape + name across projects",
               columns=["sig_class", "count", "projects", "addresses"], rows=rows)
    return ctx


@report_op("collect.compile_matrix", requires=set(), provides={"title", "columns", "rows"})
def collect_compile_matrix(ctx):
    """Project × output language: does a skeleton generate? (compile is the harness's job)"""
    from spindlebox.generate import BACKENDS, GenOptions
    rows = []
    for name, idx in _iter_indexes(ctx):
        row = {"project": name, "items": len(idx.items)}
        for lang in sorted(BACKENDS):
            try:
                files = BACKENDS[lang]().generate(idx, GenOptions())
                row[lang] = f"ok ({sum(len(f.content.splitlines()) for f in files)} lines)"
            except Exception as e:  # noqa: BLE001 — report, don't crash the report
                row[lang] = f"FAIL: {type(e).__name__}"
        rows.append(row)
    langs = sorted({k for r in rows for k in r} - {"project", "items"})
    ctx.update(title="Compile matrix — skeleton generation per output language",
               columns=["project", "items", *langs], rows=rows)
    return ctx


@report_op("collect.score_history", requires={"state_dir"}, provides={"title", "columns", "rows"})
def collect_score_history(ctx):
    """Hardening-harness score-per-run history from a pulled state directory."""
    rows = []
    for path in sorted(Path(ctx["state_dir"]).expanduser().glob("score-r-*.json")):
        try:
            s = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        row = {k: s.get(k) for k in (
            "run_id", "tier", "score", "threshold", "green", "stages", "failures",
            "spindlebox_version")}
        # A score is a percentage of what was MEASURED: criteria whose stages all
        # skipped leave the denominator entirely, so 100.0 can mean 100% of 90 weight.
        # Carrying the coverage stops a skip from reading as a pass. Older records
        # predate these keys and render blank rather than being back-filled.
        ew, pw = s.get("evaluated_weight"), s.get("profile_weight")
        row["measured"] = f"{ew:g}/{pw:g}" if ew is not None and pw else None
        row["unevaluated"] = ", ".join(sorted(
            name for name, c in (s.get("criteria") or {}).items()
            if not c.get("evaluated"))) or None
        rows.append(row)
    ctx.update(title="Score history — every harness run",
               columns=["run_id", "tier", "score", "measured", "unevaluated", "threshold",
                        "green", "stages", "failures", "spindlebox_version"],
               rows=rows)
    return ctx


@report_op("collect.profile_coverage", requires=set(), provides={"title", "columns", "rows"})
def collect_profile_coverage(ctx):
    """Which profile-declared node types the fixture corpus actually exercises.

    A declared-but-never-parsed node type means a differential/extraction path
    no test has ever run — the exact gap that let the javascript profile go
    untested until a real .js fixture existed.
    """
    from spindlebox.extract.base import EXT_MAP, normalize_langs
    from spindlebox.extract.profile_registry import all_profiles, grammar_name
    from spindlebox.extract.ts_util import MissingGrammar, parse

    fixture_root = Path(ctx.get("fixture_root", "tests/fixtures"))
    selected = set(normalize_langs(None))
    langs = ctx.get("langs")
    if isinstance(langs, list):
        selected.update(name.strip().lower() for name in langs if isinstance(name, str))
    files_by_lang: dict[str, list[Path]] = {}
    for p in sorted(fixture_root.rglob("*")):
        if p.is_file() and ".spi" not in p.parts:
            files_by_lang.setdefault(EXT_MAP.get(p.suffix.lower(), ""), []).append(p)
    rows = []
    profiles = all_profiles()
    for lang in sorted(profiles.keys() & selected):
        prof = profiles[lang]
        if not prof.walker:
            continue
        declared: set[str] = set(prof.declarations) | set(prof.containers)
        declared |= set(prof.params.get("nodes", {})) | set(prof.declare.get("nodes", {}))
        declared |= set(prof.writes.get("assign", ())) | set(prof.writes.get("update", ()))
        if prof.calls.get("node"):
            declared.add(prof.calls["node"])
        if prof.calls.get("cover_variants"):
            declared.update(prof.calls.get("variants", {}))
        declared |= {r["node"] for r in prof.imports}

        files = files_by_lang.get(lang, [])
        observed: set[str] = set()
        unavailable = None
        for f in files:
            gname = grammar_name(lang, f.name, prof.grammar)
            try:
                stack = [parse(gname, f.read_text(errors="replace")).root_node]
            except MissingGrammar as e:
                unavailable = str(e)
                break
            while stack:
                n = stack.pop()
                observed.add(n.type)
                stack.extend(n.children)
        missing = sorted(declared - observed)
        rows.append({
            "language": lang,
            "fixture_files": len(files),
            "declared": len(declared),
            "exercised": len(declared) - len(missing),
            "missing": unavailable or ", ".join(missing) or "—",
        })
    ctx.update(title="Profile coverage — declared node types vs fixture corpus",
               columns=["language", "fixture_files", "declared", "exercised", "missing"],
               rows=rows)
    return ctx


# --------------------------------------------------------------- renderers

def _cell(v) -> str:
    return "" if v is None else str(v)


@report_op("render.table", requires={"title", "columns", "rows", "format"}, provides={"output"})
def render_table(ctx):
    """One renderer, four formats: md (default), csv, html, json."""
    fmt, title, cols, rows = ctx["format"], ctx["title"], ctx["columns"], ctx["rows"]
    if fmt == "json":
        ctx["output"] = json.dumps({"title": title, "rows": rows}, indent=1) + "\n"
    elif fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
        ctx["output"] = buf.getvalue()
    elif fmt == "html":
        head = "".join(f"<th>{c}</th>" for c in cols)
        body = "\n".join(
            "<tr>" + "".join(f"<td>{_cell(r.get(c))}</td>" for c in cols) + "</tr>"
            for r in rows)
        ctx["output"] = (
            f"<!doctype html>\n<meta charset=\"utf-8\">\n<title>{title}</title>\n"
            "<style>body{font:14px/1.5 system-ui;margin:2rem}"
            "table{border-collapse:collapse}th,td{border:1px solid #999;"
            "padding:4px 10px;text-align:left}th{background:#eee}</style>\n"
            f"<h1>{title}</h1>\n<table><tr>{head}</tr>\n{body}\n</table>\n")
    else:  # md
        lines = [f"# {title}", "", "| " + " | ".join(cols) + " |",
                 "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(_cell(r.get(c)) for c in cols) + " |" for r in rows]
        ctx["output"] = "\n".join(lines) + "\n"
    return ctx
