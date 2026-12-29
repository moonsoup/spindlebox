import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from spindlebox.cli import main
from spindlebox.extract import build_index
from spindlebox.schema import ScaIndex


def legacy_commands(root):
    # Captured by running this helper with spindlebox from git archive 9370186.
    # Fix timestamps and replace only the temporary project root for portability.
    (root / "q.py").write_text("def a(x: int) -> int: return x\n")
    os.utime(root / "q.py", (1000000000, 1000000000))
    (root / "q.rb").write_text("def a; end")
    (root / "z.php").write_text("<?php function u() {}")
    results = {}
    for command in [
        "index --no-register", "index --strict --no-register", "stale", "stale --check-new",
        "show q.a", "show q --span", "search a", "search u --json", "deps q.a",
        "deps q.a --reverse", 'report profile-coverage --ctx {"fixture_root":"."}',
    ]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr), patch("spindlebox.extract.datetime") as clock:
            clock.now.return_value = datetime(2020, 1, 1)
            code = main(command.split())
        results[command] = [code, stdout.getvalue(), stderr.getvalue()]
        if command.startswith("index"):
            results[command].append((root / ".spi/index.json").read_text())
        if command == "stale":
            (root / "new.php").touch()
            (root / "new.rb").touch()
    return json.loads(json.dumps(results).replace(str(root), "<root>"))


def test_default_commands(tmp_path, monkeypatch):
    root = tmp_path / "sample"
    root.mkdir()
    monkeypatch.chdir(root)
    expected = Path(__file__).with_name("default_commands.json")
    assert legacy_commands(root) == json.loads(expected.read_text())


def test_remember_selection(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ".spi/index.json"
    assert main(["index", "--langs", "python,ruby", "--no-register"]) == 0
    (tmp_path / "z.php").write_text("<?php function u() {}")
    (tmp_path / "z.js").write_text("function other() {}")
    assert main(["stale", "--check-new"]) == 0
    (tmp_path / "q.rb").write_text("def a; end")
    assert main(["stale", "--check-new"]) == 1
    assert main(["index", "--with-source", "--no-register"]) == 0
    item, = ScaIndex.load(path).items
    assert item.source_text == "def a; end"
    assert main(["index", "--langs", "default", "--no-register"]) == 0
    idx = ScaIndex.load(path)
    assert idx.retired_ordinals == [0]
    assert list(idx.files) == ["z.js"]
    assert idx.to_dict()["project"].keys() == build_index(tmp_path).to_dict()["project"].keys()


def test_default_ordinal_history(tmp_path):
    (tmp_path / "q.py").write_text("def a(): pass")
    first = build_index(tmp_path)
    clean = build_index(tmp_path, old_index=first)
    (tmp_path / "q.rb").write_text("def a; end")
    (tmp_path / "z.php").write_text("<?php function u() {}")
    second = build_index(tmp_path, old_index=first)
    (tmp_path / "n.py").write_text("def b(): return u()")
    actual = build_index(tmp_path, old_index=second)
    (tmp_path / "q.rb").unlink()
    (tmp_path / "z.php").unlink()
    expected = build_index(tmp_path, old_index=clean)
    assert actual.items == expected.items
    assert actual.retired_ordinals == expected.retired_ordinals == []
    assert actual.item_by_address("n.b").ordinal == 1
