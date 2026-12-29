import json
import subprocess
import sys

import pytest

from spindlebox.cli import main
from spindlebox.extract import build_index, ts_util
from spindlebox.extract.js_lang import extract_js_file
from spindlebox.extract.profile_registry import profile_for
from spindlebox.extract.structure import structure
from spindlebox.reporting import collect_profile_coverage


def test_js_alias():
    fn, = extract_js_file("x.js", "function f(){}", "js")
    assert fn.name == "f"


@pytest.mark.parametrize("lang", ["java", "c"])
def test_missing_required_grammar(tmp_path, monkeypatch, lang):
    monkeypatch.setattr(ts_util, "_LANGS", {})
    module = f"tree_sitter_{lang}"
    monkeypatch.setitem(sys.modules, module, None)
    (tmp_path / f"x.{lang}").touch()
    for run in (lambda: build_index(tmp_path),
                lambda: collect_profile_coverage({"fixture_root": tmp_path})):
        with pytest.raises(ModuleNotFoundError) as exc:
            run()
        assert exc.value.name == module


def test_missing_grammar_is_module_error():
    assert issubclass(ts_util.MissingGrammar, ModuleNotFoundError)


def test_legacy_coverage_excludes_call_variants(tmp_path, monkeypatch):
    def coverage():
        rows = collect_profile_coverage({"fixture_root": tmp_path})["rows"]
        return next(row for row in rows if row["language"] == "c")

    before = coverage()
    monkeypatch.setitem(profile_for("c").calls, "variants", {"extra_call": {}})
    assert coverage() == before


def test_mixed_fresh_and_reindex(tmp_path):
    path = tmp_path / "app.py"
    path.write_text("import vendor\ndef run(n: str): return helper(n)\ndef tail(): pass")
    original = build_index(tmp_path)
    (tmp_path / "app.PHP").write_text("<?php function run(int $n) { helper($n); }")
    (tmp_path / "app.RB").write_text("def run(n); tail(); end")
    (tmp_path / "vendor.rb").write_text("def helper(n); run(n); end")
    for old in (None, original):
        mixed = build_index(tmp_path, langs=["default", "ruby", "php"], old_index=old)
        assert [i.to_dict() for i in mixed.items[:2]] == [i.to_dict() for i in original.items]
        assert {i.address for i in mixed.items[2:]} == {"app.run~2", "app.run~3", "vendor.helper"}
        assert [i.ordinal for i in mixed.items] == list(range(5))
    path.unlink()
    updated = build_index(tmp_path, old_index=mixed)
    assert {0, 1} <= set(updated.retired_ordinals)


def test_calls_and_imports_are_isolated(tmp_path):
    (tmp_path / "a.py").write_text("import vendor\ndef local(): return helper(), other()")
    (tmp_path / "b.js").write_text("function other() {}")
    (tmp_path / "vendor.rb").write_text("def helper; local(); render(); end")
    (tmp_path / "view.php").write_text("<?php function render(){ local(); helper(); }")
    items = {i.name: i for i in build_index(tmp_path, langs=["python", "javascript", "ruby", "php"]).items}
    assert items["local"].deps.calls == ["external:helper", "b.other"]
    assert items["local"].deps.external_packages == ["vendor"]
    assert items["helper"].deps.calls == ["external:local", "external:render"]
    assert items["render"].deps.calls == ["external:local", "external:helper"]


def test_callback_table_cannot_bind_to_ruby(tmp_path):
    (tmp_path / "app.py").write_text("handlers = {'run': run}\n")
    (tmp_path / "other.rb").write_text("def run; end")
    assert not build_index(tmp_path, langs=["python", "ruby"]).fn_tables


@pytest.mark.parametrize("lang", ["ruby", "php"])
def test_deep_walk_and_file_isolation(tmp_path, lang):
    expr = "(" * 1200 + "1" + ")" * 1200
    file, source = ("deep.rb", f"def f; {expr}; end") if lang == "ruby" else (
        "deep.php", f"<?php function f(){{ return {expr}; }}")
    (tmp_path / file).write_text(source)
    (tmp_path / "ok.py").write_text("def ok(): pass")
    idx = build_index(tmp_path, langs=["python", "ruby", "php"])
    assert "ok" in {i.name for i in idx.items}
    if not any(i.name == "f" for i in idx.items):
        assert any(file in e and "deep" in e.lower() for e in idx.parse_errors)


def test_structure_shares_line_candidates(tmp_path):
    path = tmp_path / "many.php"
    sizes = []
    for count in (100, 200, 400):
        path.write_text("<?php " + "fn()=>1;" * count)
        doc = structure(build_index(tmp_path, langs=["php"]), tmp_path, path.name)
        sizes.append(len(json.dumps(doc)))
        assert len(doc["items"]) == count
        assert len(doc["spans"]) == 1
        assert all(i["span_id"] == 0 and "candidates" not in i for i in doc["items"])
        assert doc["spans"][0]["candidates"] == [n["id"] for n in doc["nodes"] if n["named"]]
    assert sizes[2] < 5 * sizes[0]


@pytest.mark.parametrize(("file", "source"), [
    ("x.rb", "#!/usr/bin/env ruby\n# -*- coding: ISO-8859-1 -*-\ndef f; end"),
    ("x.php", "<?php declare(ENCODING = 'ISO-8859-1'); function f() {}"),
    ("x.php", "<?php DeClAre(EnCoDiNg = 'latin1'); function f() {}"),
    ("x.php", "<?php declare(encoding='ISO-8859-1'); function f() {}"),
    ("x.rb", "# encoding: latin1\ndef café; end"),
    ("x.php", "<?php function café() {}"),
])
def test_unsupported_encoding(tmp_path, file, source):
    (tmp_path / file).write_bytes(source.encode("latin1"))
    idx = build_index(tmp_path, langs=["python", "ruby", "php"])
    assert not idx.items and file in idx.files
    assert any(file in e and "UTF-8" in e for e in idx.parse_errors)


def test_deep_namespace_does_not_break_serialization(tmp_path):
    namespace = "\\".join(["N"] * 1200)
    (tmp_path / "deep.php").write_text(f"<?php namespace {namespace}; function f() {{}}")
    (tmp_path / "ok.py").write_text("def ok(): pass")
    idx = build_index(tmp_path, langs=["python", "ruby", "php"])
    assert any(i.name == "ok" for i in idx.items)
    assert any("deep.php" in e and "nesting" in e for e in idx.parse_errors)
    json.dumps(idx.to_dict())


def test_reindex_added_python_keeps_context_keys(tmp_path):
    (tmp_path / "a.php").write_text("<?php function f(int $n): int { return $n; }")
    clean = build_index(tmp_path)
    old = build_index(tmp_path, langs=["python", "php"])
    (tmp_path / "b.py").write_text("def f(n: str) -> str: return n")
    python, = build_index(tmp_path, old_index=clean).items
    mixed = build_index(tmp_path, old_index=old)
    added = mixed.item_by_address("b.f")
    assert added.ctx_adapter == python.ctx_adapter
    assert (python.ordinal, added.ordinal) == (0, 1)


@pytest.mark.parametrize(("file", "source"), [
    ("ok.rb", "# coding: UTF-8\ndef café; end"),
    ("ok.php", "<?php declare(EnCoDiNg = 'UTF-8'); function café() {}"),
    ("ok.php", "<?php declare(encoding='UTF-8'); function café() {}"),
    ("ok.php", """<?php function café() { return "declare(encoding='latin1')"; }"""),
])
def test_utf8_declarations(tmp_path, file, source):
    (tmp_path / file).write_text(source, encoding="utf-8")
    item, = build_index(tmp_path, langs=["python", "javascript", "ruby", "php"]).items
    assert item.name == "café"


def test_python_grammar_api():
    with pytest.raises(ValueError):
        ts_util.get_language("python")


def test_walk_order():
    def descendants(node, stop):
        for child in node.children:
            yield child
            if child.type not in stop:
                yield from descendants(child, stop)

    root = ts_util.parse("javascript", "function f(){a(); function g(){b()} c()} d()").root_node
    assert list(ts_util.walk(root)) == [root, *descendants(root, set())]
    for stop in (set(), {"function_declaration"}, {"arguments"}):
        assert list(ts_util.walk_own(root, stop)) == list(descendants(root, stop))


@pytest.mark.parametrize("name", ['("' + "." * 1050 + '")::A', "(a" + ".b" * 201 + ")::A"])
def test_real_group_depth(tmp_path, name):
    from spindlebox.validate import validate_index

    (tmp_path / "bad.rb").write_text(f"def extra; end\nclass {name}\n def f; end\nend")
    (tmp_path / "ok.py").write_text("def ok(): pass")
    idx = build_index(tmp_path, langs=["python", "ruby"])
    assert [i.name for i in idx.items] == ["ok"]
    assert any("bad.rb" in e and "nesting" in e for e in idx.parse_errors)
    validate_index(idx)
    json.dumps(idx.to_dict())


def test_group_path_and_kind(tmp_path):
    (tmp_path / "pkg.rb").write_text("def keep; end\ndef f; end")
    previous = build_index(tmp_path, langs=["python", "ruby"])
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/f.py").write_text("def f(): pass")
    for old in (previous, None):
        idx = build_index(tmp_path, langs=["python", "ruby"], old_index=old)
        assert idx.groups[0].kind == "package"
        assert {i.address for i in idx.items} == {"pkg.keep", "pkg.f.f", "pkg.f~2"}


def test_ambiguous_and_context_edges(tmp_path, monkeypatch, capsys):
    from spindlebox.callgraph import build_graph
    from spindlebox.cli import main
    from spindlebox.gaps import _dead_items, _reverse_call_map
    from spindlebox.workflows import _build_edges

    monkeypatch.chdir(tmp_path)
    for path in ("a.py", "b.py"):
        (tmp_path / path).write_text("def work(): pass")
    for path in ("x.rb", "y.rb"):
        (tmp_path / path).write_text("def work; end")
    (tmp_path / "c.py").write_text("def start(): return work()")
    (tmp_path / "r.rb").write_text("def go; work(); end")
    (tmp_path / "k.php").write_text("<?php function sink($start_result) {} function work() {}")
    (tmp_path / "j.js").write_text("function receive(start_result) {}")
    idx = build_index(tmp_path, langs=["python", "javascript", "ruby", "php"])
    graph = build_graph(idx)
    assert graph["c.start"] == {"a.work": "indirect", "b.work": "indirect", "j.receive": "ctx"}
    assert graph["r.go"] == {"x.work": "indirect", "y.work": "indirect"}
    assert _reverse_call_map(idx.items)["a.work"] == {"c.start"}
    assert {"k.sink", "k.work"} <= {d["address"] for d in _dead_items(idx)}
    assert dict(_build_edges(idx.items, 0)["c.start"]) == {
        "a.work": 0.25, "b.work": 0.25, "j.receive": 0.4}
    idx.save(tmp_path / ".spi/index.json")
    assert main(["deps", "a.work", "--reverse"]) == 0
    out = capsys.readouterr().out
    assert "c.start" in out and "r.go" not in out


@pytest.mark.parametrize("error", [RecursionError, ValueError])
def test_group_construction_failure_skips_whole_file(tmp_path, monkeypatch, error):
    from spindlebox import extract

    original = extract.Group

    def make_group(**kwargs):
        if kwargs["path"] == "bad.C":
            raise error("invalid group")
        return original(**kwargs)

    monkeypatch.setattr(extract, "Group", make_group)
    (tmp_path / "bad.rb").write_text("def extra; end\nclass C\n def f; end\nend")
    (tmp_path / "ok.py").write_text("def ok(): pass")
    idx = build_index(tmp_path, langs=["python", "ruby"])
    assert [i.name for i in idx.items] == ["ok"]
    assert [g.path for g in idx.groups] == ["ok"]
    assert any("bad.rb" in e for e in idx.parse_errors)


def test_group_kind_with_reversed_history(tmp_path):
    (tmp_path / "pkg.py").write_text("def a(): pass")
    old = build_index(tmp_path, langs=["default", "ruby"])
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/mod.py").write_text("def b(): pass")
    fresh = build_index(tmp_path, langs=["default", "ruby"])
    assert build_index(tmp_path, old_index=old).groups[0].kind == fresh.groups[0].kind == "package"


@pytest.mark.parametrize(("file", "template"), [
    ("x.c", "int f(){return EXPR;}"),
    ("x.java", "class A {int f(){return EXPR;}}"),
    ("x.js", "function f(){return EXPR;}"),
])
def test_deep_legacy_expression(tmp_path, file, template):
    expr = "(" * 1350 + "2" + ")" * 1350
    (tmp_path / file).write_text(template.replace("EXPR", expr))
    assert [item.name for item in build_index(tmp_path).items] == ["f"]


def test_coverage_only_adds_explicit_optional_languages(tmp_path, capsys):
    ctx = {"fixture_root": str(tmp_path)}

    def report():
        code = main(["report", "profile-coverage", "--ctx", json.dumps(ctx)])
        return code, capsys.readouterr()

    baseline = report()
    assert baseline[0] == 0
    rows = collect_profile_coverage(ctx)["rows"]
    for langs in (["java"], ["unknown", None], "java", "ruby", 42, None):
        ctx["langs"] = langs
        assert report() == baseline
        assert collect_profile_coverage(ctx)["rows"] == rows
    for langs in (["ruby"], ["php"], ["ruby", "php"]):
        ctx["langs"] = ["java", *langs]
        actual = collect_profile_coverage(ctx)["rows"]
        assert [r for r in actual if r["language"] not in langs] == rows
        assert sorted(r["language"] for r in actual if r["language"] in langs) == sorted(langs)


@pytest.mark.parametrize("selection", ["py,", "bogus"])
def test_unknown_language_diagnostic(tmp_path, capsys, selection):
    known = ["python", "javascript", "typescript", "go", "rust", "bash", "c", "java"]
    message = f"unknown language '{selection.split(',')[-1]}' (known: {known})"
    assert main(["index", str(tmp_path), "--langs", selection, "--no-register"]) == 1
    assert capsys.readouterr().err == f"spindlebox: {message}\n"
    with pytest.raises(ValueError) as exc:
        build_index(tmp_path, langs=selection.split(","))
    assert str(exc.value) == message


def test_python_without_tree_sitter(tmp_path):
    (tmp_path / "sample.py").write_text("def run(): pass")
    subprocess.run([sys.executable, "-c", """
import sys
sys.modules["tree_sitter"] = None
from spindlebox.extract import build_index
item, = build_index(sys.argv[1], langs=["py"]).items
assert item.name == "run"
""", str(tmp_path)], check=True)


@pytest.mark.parametrize(("header", "skip"), [
    ("# vim: set fileencoding=Shift_JIS :", True),
    ("#!/bin/ruby\n# FiLeEnCoDiNg: Shift_JIS", True),
    ("# EnCoDiNg=Shift_JIS", True),
    ("# CoDiNg: Shift_JIS", True),
    ('# coding: "Shift_JIS"', True),
    ("# -*- coding: 'Shift_JIS' -*-", True),
    ('# -*- coding: "UTF-8" -*-', False),
    ("# comment\n# fileencoding=Shift_JIS", False),
    ("#!/bin/ruby\n# comment\n# coding: Shift_JIS", False),
    ("# fileencoding=utf-8", False),
])
def test_ruby_encoding_header(tmp_path, header, skip):
    (tmp_path / "x.rb").write_text(header + "\ndef f; end")
    index = build_index(tmp_path, langs=["ruby"])
    assert bool(index.parse_errors) == skip
    assert [item.name for item in index.items] == ([] if skip else ["f"])


def test_ruby_attribute_assignment(tmp_path):
    (tmp_path / "x.rb").write_text("""
class X
  def x; @x; end
  def x=(v); @x = v; end
  def y; @y; end
  def write; self.x = 1; end
  def other(obj); obj.x = 1; end
  def missing; self.y = 1; end
  def update; self.x += 1; end
  def read; self.x; end
end
""")
    calls = {i.name: i.deps.calls for i in build_index(tmp_path, langs=["ruby"]).items}
    assert calls["write"] == calls["other"] == ["x.X.x="]
    assert "x.X.y" not in calls["missing"]
    assert calls["update"] == ["x.X.x", "x.X.x="]
    assert calls["read"] == ["x.X.x"]
