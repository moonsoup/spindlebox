"""Optional syntax evidence for a single indexed file. Does not change the SPI."""
import argparse
import hashlib
import json
from pathlib import Path

from tree_sitter import Language, Parser

from spindlebox.extract.base import EXT_MAP
from spindlebox.extract.profile_registry import grammar_name
from spindlebox.extract.ts_util import MissingGrammar, get_language
from spindlebox.schema import ScaIndex
from spindlebox.staleness import DIGEST_CHARS


def structure(index: ScaIndex, root: Path, file: str) -> dict:
    """Join native syntax to SPI addresses by exact line span, retaining ambiguity."""
    path = (root / file).resolve()
    if file not in index.files or not path.is_relative_to(root.resolve()):
        raise ValueError("expected an indexed file inside the project")
    source = path.read_bytes()
    digest = "sha256:" + hashlib.sha256(source).hexdigest()[:DIGEST_CHARS]
    if digest != index.files[file]["hash"]:
        raise ValueError("source changed since indexing")
    language = EXT_MAP.get(Path(file).suffix.lower())
    if language is None:
        raise ValueError(f"no syntax grammar for indexed file {file}")
    grammar = grammar_name(language, file)
    if grammar == "python":
        import tree_sitter_python
        parser_language = Language(tree_sitter_python.language())
    else:
        parser_language = get_language(grammar)
    tree = Parser(parser_language).parse(source)
    nodes = []
    spans = {}
    pending = [(tree.root_node, None, None)]
    while pending:
        node, parent, field = pending.pop()
        number = len(nodes)
        nodes.append(dict(id=number, parent=parent, field=field, native=node.type,
                          named=node.is_named, start=node.start_byte, end=node.end_byte,
                          missing=node.is_missing, error=node.is_error))
        if node.is_named:
            span = (node.start_point.row + 1, node.end_point.row + 1)
            spans.setdefault(span, []).append(number)
        for i in reversed(range(node.child_count)):
            pending.append((node.child(i), number, node.field_name_for_child(i)))
    span_ids = {}
    records = []
    items = []
    for item in index.items:
        if item.file != file:
            continue
        span = tuple(item.span)
        if span not in span_ids:
            span_ids[span] = len(records)
            records.append(dict(span=span, candidates=spans.get(span, [])))
        items.append(dict(address=item.address, ordinal=item.ordinal, kind=item.kind,
                          span_id=span_ids[span]))
    return dict(version=2, spans=records, file=file, hash=digest, language=language, grammar=grammar,
                grammar_version=parser_language.semantic_version,
                has_errors=tree.root_node.has_error, nodes=nodes, items=items)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", help="indexed path relative to the project root")
    cli.add_argument("--root", type=Path, default=Path.cwd())
    args = cli.parse_args()
    try:
        spi = ScaIndex.load(args.root / ".spi/index.json")
        print(json.dumps(structure(spi, args.root, args.file)))
    except (MissingGrammar, ValueError, OSError) as e:
        cli.error(str(e))
