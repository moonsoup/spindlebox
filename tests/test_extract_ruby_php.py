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
    index = build_index(tmp_path, with_source=True)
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
    index = build_index(tmp_path)
    doc = structure(index, tmp_path, path.name)
    assert not doc["has_errors"]
    assert doc["items"][0]["address"] == index.items[0].address
    assert any(doc["nodes"][n]["native"] == "method" for n in doc["items"][0]["candidates"])
    assert any(path.read_bytes()[n["start"]:n["end"]] == b"puts" for n in doc["nodes"])
    path.write_text("def greet(")
    with pytest.raises(ValueError, match="changed"):
        structure(index, tmp_path, path.name)
    assert structure(build_index(tmp_path), tmp_path, path.name)["has_errors"]


def test_php_arrow_and_updates(tmp_path):
    (tmp_path / "demo.php").write_text("""<?php
class Counter {
    function bump() { ++$this->value; }
    function transform() { return fn(int $n): int => helper($n); }
}
""")
    index = build_index(tmp_path)
    assert next(i for i in index.items if i.name == "bump").state_capture == "mutates_instance"
    arrow = next(i for i in index.items if i.kind == "closure")
    assert arrow.deps.calls == ["external:helper"]
    assert arrow.signature.params[0].norm_type == arrow.signature.returns_norm == "i64"


def test_ruby_keyword_and_endless_method(tmp_path):
    (tmp_path / "demo.rb").write_text("def greet(name: 'world') = hello(name)\n")
    item, = build_index(tmp_path).items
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
    make, collect, last = build_index(tmp_path).items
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
    init, name = build_index(tmp_path).items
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
    items = {i.address: i for i in build_index(tmp_path).items}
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
    items = build_index(tmp_path).items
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
    local, global_fn = build_index(tmp_path).items
    assert local.address == "demo.App.Jobs.run" and local.kind == "function"
    assert local.group == "demo.App.Jobs"
    assert local.deps.calls == ["external:App.Tools.go"]
    assert global_fn.address == "demo.run"
