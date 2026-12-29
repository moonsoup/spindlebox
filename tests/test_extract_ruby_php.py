import pytest

from spindlebox.extract import build_index


@pytest.mark.parametrize(("file", "source"), [
    ("demo.rb", """class Counter
  def self.create(n = 1)
    helper(n)
  end
  def set(n)
    @value = n
    self.notify(n)
  end
end"""),
    ("demo.php", """<?php
class Counter {
  public static function create(int $n = 1): int { return helper($n); }
  public function set($n) { $this->value = $n; $this->notify($n); }
}"""),
])
def test_class_structure(tmp_path, file, source):
    (tmp_path / file).write_text(source)
    index = build_index(tmp_path, langs=["ruby", "php"], with_source=True)
    create, setter = index.items
    assert create.group == setter.group == "demo.Counter"
    assert create.static and not setter.static
    assert create.signature.params[0].name == "n"
    assert create.signature.params[0].default == "1"
    assert create.deps.calls == ["external:helper"]
    assert setter.state_capture == "mutates_instance"
    assert any(call.endswith(".notify") for call in setter.deps.calls)
    if file.endswith(".php"):
        assert create.signature.returns_raw == "int"
        assert create.signature.params[0].raw_type == "int"


def test_structure(tmp_path):
    from spindlebox.extract.structure import structure

    path = tmp_path / "demo.rb"
    path.write_bytes("def greet(x)\r\n  puts('é', x)\r\nend\r\n".encode())
    index = build_index(tmp_path, langs=["ruby", "php"])
    doc = structure(index, tmp_path, path.name)
    assert not doc["has_errors"]
    assert doc["items"][0]["address"] == index.items[0].address
    assert any(doc["nodes"][n]["native"] == "method" for n in doc["spans"][doc["items"][0]["span_id"]]["candidates"])
    assert any(path.read_bytes()[n["start"]:n["end"]] == b"puts" for n in doc["nodes"])
    path.write_text("def greet(")
    with pytest.raises(ValueError, match="changed"):
        structure(index, tmp_path, path.name)
    assert structure(build_index(tmp_path, langs=["ruby", "php"]), tmp_path, path.name)["has_errors"]


def test_php_arrow_and_updates(tmp_path):
    (tmp_path / "demo.php").write_text("""<?php
class Counter {
    function bump() { ++$this->value; }
    function transform() { return fn(int $n): int => helper($n); }
}
""")
    index = build_index(tmp_path, langs=["ruby", "php"])
    assert next(i for i in index.items if i.name == "bump").state_capture == "mutates_instance"
    arrow = next(i for i in index.items if i.kind == "closure")
    assert arrow.deps.calls == ["external:helper"]
    assert arrow.signature.params[0].norm_type == arrow.signature.returns_norm == "i64"


def test_ruby_keyword_and_endless_method(tmp_path):
    (tmp_path / "demo.rb").write_text("def greet(name: 'world') = hello(name)\n")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    param, = item.signature.params
    assert (param.name, param.kind, param.default) == ("name", "keyword", "'world'")
    assert item.deps.calls == ["external:hello"]


def test_ruby_class_method_and_private_block(tmp_path):
    (tmp_path / "demo.rb").write_text("""class Batch
  def self.make(rows:, limit: 2) = build(rows, limit)
  private
  def collect(rows, &handler)
    rows.each do |row|
      @last = normalize(row)
      handler.call(@last)
    end
  end
  private def last = @last
end
""")
    make, collect, last = build_index(tmp_path, langs=["ruby", "php"]).items
    assert make.static and make.group == "demo.Batch"
    assert [(p.name, p.kind, p.default) for p in make.signature.params] == [
        ("rows", "keyword", None), ("limit", "keyword", "2")]
    assert make.deps.calls == ["external:build"]
    assert [p.name for p in collect.signature.params] == ["rows", "handler"]
    assert collect.deps.calls == ["external:rows.each", "external:normalize", "external:handler.call"]
    assert collect.state_capture == "mutates_instance"
    assert last.address == "demo.Batch.last" and last.state_capture == "reads_instance"


def test_php_nullable_promotion(tmp_path):
    (tmp_path / "demo.php").write_text("""<?php
class User {
    function __construct(private readonly ?string $name = null) {}
    function name(): ?string { return $this->name; }
}
""")
    init, name = build_index(tmp_path, langs=["ruby", "php"]).items
    param, = init.signature.params
    assert (param.name, param.raw_type, param.default) == ("name", "?string", "null")
    assert param.norm_type == name.signature.returns_norm == "option<str>"
    assert init.state_capture == "mutates_instance"
    assert name.state_capture == "reads_instance"


def test_php_namespaces_trait_and_static_calls(tmp_path):
    (tmp_path / "demo.php").write_text(r"""<?php
namespace App\Stats;
trait Counts {
    function tick() { $this->count++; self::log(); \App\Audit::record(); }
    private static function log(): void {}
}
namespace Other;
function tick() { return fn(?int $n): ?int => Counts::adjust($n); }
""")
    items = {i.address: i for i in build_index(tmp_path, langs=["ruby", "php"]).items}
    tick = items["demo.App.Stats.Counts.tick"]
    assert tick.state_capture == "mutates_instance"
    log = items["demo.App.Stats.Counts.log"]
    assert log.static and tick.deps.calls == [log.address, "external:App.Audit.record"]
    assert items["demo.Other.tick"].deps.calls == []
    arrow, = [i for i in items.values() if i.kind == "closure"]
    assert arrow.deps.calls == ["external:Counts.adjust"]
    assert arrow.signature.params[0].norm_type == arrow.signature.returns_norm == "option<i64>"


def test_ruby_singleton_class_and_brace_block(tmp_path):
    (tmp_path / "demo.rb").write_text("""class Batch
  class << self
    def clean_all(rows:) = rows.map { |row| clean(row) }
  end
  def mapper = ->(x) { convert(x) }
end
""")
    items = build_index(tmp_path, langs=["ruby", "php"]).items
    clean, = [i for i in items if i.name == "clean_all"]
    assert clean.static and clean.address == "demo.Batch.clean_all"
    assert clean.deps.calls == ["external:rows.map", "external:clean"]
    mapper, = [i for i in items if i.name == "mapper"]
    arrow, = [i for i in items if i.kind == "closure"]
    assert not mapper.static and mapper.deps.calls == []
    assert arrow.parent == mapper.address and arrow.deps.calls == ["external:convert"]


def test_php_braced_namespaces(tmp_path):
    (tmp_path / "demo.php").write_text(r"""<?php
namespace App\Jobs { function run() { return \App\Tools\go(); } }
namespace { function run() {} }
""")
    local, global_fn = build_index(tmp_path, langs=["ruby", "php"]).items
    assert local.address == "demo.App.Jobs.run" and local.kind == "function"
    assert local.group == "demo.App.Jobs"
    assert local.deps.calls == ["external:App.Tools.go"]
    assert global_fn.address == "demo.run"


def test_ruby_operator_identity(tmp_path):
    ops = ["<=>", "<", "<=", "<<", "==", "[]", "[]=", "+@", "!"]
    methods = []
    for op in ops:
        args = "" if op in ("+@", "!") else "(k, v)" if op == "[]=" else "(v)"
        methods.append(f"def {op}{args}; end")
    (tmp_path / "a.rb").write_text("class A\n" + "\n".join(methods) + "\nend")
    assert [(i.name, i.address) for i in build_index(tmp_path, langs=["ruby", "php"]).items] == [
        (op, f"a.A.{op}") for op in ops]


def test_ruby_receivers(tmp_path):
    (tmp_path / "a.rb").write_text("def f; @log.info(1); @@log.info(2); end")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    assert item.deps.calls == ["external:@log.info", "external:@@log.info"]


def test_ruby_class_state(tmp_path):
    (tmp_path / "a.rb").write_text("class A\ndef inc; @@n += 1; end\ndef n; @@n; end\nend")
    inc, read = build_index(tmp_path, langs=["ruby", "php"]).items
    assert (inc.state_capture, read.state_capture) == ("mutates_captured", "reads_captured")


def test_ruby_forwarding(tmp_path):
    (tmp_path / "a.rb").write_text("def relay(...); target(...); end")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    assert [(p.name, p.kind) for p in item.signature.params] == [("...", "variadic")]


@pytest.mark.parametrize(("statement", "state"), [
    ("self::$a[0] = 1", "mutates_captured"),
    ("self::$a[1]++", "mutates_captured"),
    ("--self /* gap */ :: $a[1]", "mutates_captured"),
    ("$this /* gap */ ->value++", "mutates_instance"),
    ("--$this /* gap */ ->value[0]", "mutates_instance"),
    ("[$x, $this->a] = $y", "mutates_instance"),
    ("[$this->key /* gap */ => $value] = $a", "reads_instance"),
    ("$a[$this->x] = 1", "reads_instance"),
    ("$this -> count++", "mutates_instance"),
    ("$this -> count += 1", "mutates_instance"),
    ("$this->x =& $y", "mutates_instance"),
    ("self :: $count++", "mutates_captured"),
    ("static :: $x =& $y", "mutates_captured"),
])
def test_php_mutation(tmp_path, statement, state):
    (tmp_path / "a.php").write_text(f"<?php class A {{ function f() {{ {statement}; }} }}")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    assert item.state_capture == state


def test_php_builtin_case(tmp_path):
    (tmp_path / "a.php").write_text("<?php function f(INT $n, MyType $v): ?StRiNg {}")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    assert [p.norm_type for p in item.signature.params] == ["i64", "obj:MyType"]
    assert item.signature.returns_norm == "option<str>"


def test_php_literal_and_bottom_types(tmp_path):
    (tmp_path / "a.php").write_text("<?php function f(TRUE $t, False $f, NULL $n): NEVER {}")
    item, = build_index(tmp_path, langs=["ruby", "php"]).items
    assert [p.norm_type for p in item.signature.params] == ["bool", "bool", "unit"]
    assert item.signature.returns_norm == "any"


@pytest.mark.parametrize(("statement", "state"), [
    ("@@items[0] = 1", "mutates_captured"),
    ("@@n, @x = 0, 1", "mutates_instance"),
    ("x, @a = 1, 2", "mutates_instance"),
    ("x, (@a, y) = 1, [2, 3]", "mutates_instance"),
    ("x[@a] = 2", "reads_instance"),
])
def test_ruby_targets(tmp_path, statement, state):
    (tmp_path / "a.rb").write_text(f"class A\ndef f; {statement}; end\nend")
    item, = build_index(tmp_path, langs=["ruby"]).items
    assert item.state_capture == state


def test_promoted_reference(tmp_path):
    (tmp_path / "a.php").write_text(
        "<?php class C { function __construct(public int &$n) {} function foo(int &$n) {} }")
    idx = build_index(tmp_path, langs=["php"])
    assert len(idx.items) == 2
    for item in idx.items:
        param, = item.signature.params
        assert (param.name, param.norm_type) == ("n", "i64")
        assert item.ctx_adapter.param_map == {"n": "ctx.n"}
