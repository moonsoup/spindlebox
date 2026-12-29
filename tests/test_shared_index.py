import subprocess
import sys
from pathlib import Path

from spindlebox.extract import build_index
from spindlebox.extract.structure import structure


def test_search_empty_output(tmp_path, monkeypatch):
    monkeypatch.setenv("SPINDLEBOX_HOME", str(tmp_path))
    cmd = [sys.executable, "-m", "spindlebox", "search", "absent", "--all-projects"]
    assert subprocess.check_output(cmd + ["--json"]) == b"no matches\n"
    assert subprocess.check_output(cmd).strip() == b"no matches"


def test_uppercase_tsx_uses_typescript(tmp_path):
    file = "component.TSX"
    (tmp_path / file).write_text("function Card(x: unknown) { return <string>x; }")
    index = build_index(tmp_path)
    doc = structure(index, tmp_path, file)
    assert doc["grammar"] == "typescript"
    assert not doc["has_errors"]
    assert index.items[0].name == "Card"


def test_index_without_ruby_and_php(tmp_path, monkeypatch, capsys):
    from shutil import copytree

    from spindlebox.cli import main
    from spindlebox.extract import ts_util
    from spindlebox.schema import ScaIndex

    monkeypatch.setattr(ts_util, "_LANGS", {})
    for module in ("tree_sitter_ruby", "tree_sitter_php"):
        monkeypatch.setitem(sys.modules, module, None)
    copytree(Path(__file__).parent / "fixtures/miniproj_parity", tmp_path, dirs_exist_ok=True)
    (tmp_path / "extra.rb").write_text("def extra; end")
    assert main(["index", str(tmp_path), "--langs", "default,ruby,php", "--no-register"]) == 0
    warning = capsys.readouterr().err
    assert warning.count("  skipped: ") == 3
    assert "3 file(s) skipped" in warning and "'--strict' fails on them" in warning
    index = ScaIndex.load(tmp_path / ".spi/index.json")
    assert {i.language for i in index.items} == {
        "python", "javascript", "typescript", "go", "rust", "bash", "java", "c",
    }
    assert len(index.parse_errors) == 3
    for path in [*tmp_path.rglob("*.rb"), *tmp_path.rglob("*.php")]:
        package = "tree-sitter-ruby" if path.suffix == ".rb" else "tree-sitter-php"
        message = f"{path.relative_to(tmp_path)} (install {package})"
        assert f"  skipped: {message}" in warning.splitlines()
        assert message in index.parse_errors


def test_structure_rejects_indexed_metadata():
    import pytest

    root = Path(__file__).parent / "fixtures/miniproj_fntables/python"
    with pytest.raises(ValueError, match="no syntax grammar"):
        structure(build_index(root), root, "pyproject.toml")


def test_structure_ambiguous_span_and_stale_bytes(tmp_path):
    import pytest

    path = tmp_path / "demo.py"
    path.write_bytes("def greet(): return 'é'\r\n".encode())
    index = build_index(tmp_path)
    doc = structure(index, tmp_path, path.name)
    candidates = [doc["nodes"][n] for n in doc["spans"][doc["items"][0]["span_id"]]["candidates"]]
    assert len(candidates) > 1
    assert any(n["native"] == "function_definition" for n in candidates)
    assert any(path.read_bytes()[n["start"]:n["end"]] == "'é'".encode() for n in candidates)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    with pytest.raises(ValueError, match="changed"):
        structure(index, tmp_path, path.name)
