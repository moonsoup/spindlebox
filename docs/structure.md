# Syntax evidence for the SPI

This change adds Ruby and PHP to the normal SPIndlebox indexer. Install the updated project with `python -m pip install -e .` in a virtual environment. Reindex to include new files. To inspect native syntax for one indexed file, run

```sh
spindlebox index /path/to/project
python -m spindlebox.extract.structure --root /path/to/project src/example.rb > example.structure.json
```

The optional export reads raw bytes and checks their hash against the SPI. It parses one file at a time without executing it. Version 1 includes the grammar name, grammar version when available, file hash, parse error flag and two collections.

* Each node records its local ID, parent, field, native type, named flag, missing/error markers and half-open byte offsets. Read those offsets against the original bytes, including CRLF.
* Each item retains its SPI address, ordinal, kind and line span. Candidates are all named nodes with that exact line span. Zero or multiple matches are possible. Even a unique span match needs a declaration check before automated rewriting.

## Extending a cross-language catalog

Distinguish the grammar, node definitions, profile and observed syntax. A grammar describes possible syntax. Its matching upstream node-types.json describes allowed fields and children. A language profile maps selected forms to SPI concepts. The export records observed syntax. An unrecognized node remains available for later analysis.

For a downstream catalog, key an observation by project, indexed path, file hash, grammar release and node ID. Join a function through its SPI address and retain all candidates until resolved. Store inferred call targets separately with the resolver version and supporting evidence. Use the pinned grammar package version when the parser reports no semantic version. Rebuild on grammar or profile changes even if file hashes match.

To add another language, pin the grammar, register its extensions and field rules in a profile, and exercise the parity, emergent and meta fixtures. Verify calls, defaults, receiver state, syntax errors and source spans on real examples before claiming coverage. Emitter and translation support require separate work.

## Coverage limits

### Ruby (`.rb`)

The index records methods, including endless definitions, and marks `def self.make`
and methods inside `class << self` as static. In `def make(rows:, limit: 2)`,
`rows` and `limit` are keyword parameters and only `limit` has a default.
Methods after `private` and inline `private def` declarations remain indexed.
The SPI does not record visibility.

Calls and instance-variable accesses inside ordinary brace and `do ... end`
blocks belong to the enclosing callable. A `->` lambda has its own item.
The index retains a named `&block` parameter without distinguishing it from
a positional parameter. A bare name such as `total` can denote a variable
or a call and is not counted as a call. Singleton methods use the lexical
group, without resolving arbitrary receiver objects.

### PHP (`.php`)

Use an opening `<?php` tag. Both `namespace App\Stats;` and braced namespaces
contribute dotted address and group components. Traits own their declared
methods. The index does not copy them into classes that use the trait.
Functions, methods, anonymous functions and arrows retain parameter and
return annotations. For example, `fn(?int $n): ?int => double($n)` owns the
call and normalizes both annotations to `option<i64>`. Complex types such
as unions and intersections can fall back to `any`.

Constructor promotion retains the parameter and marks instance mutation.
Direct assignments and prefix or postfix updates such as `++$this->count`
and `$this->count++` also count as mutation. Properties do not become SPI
type records. Static calls such as `\App\Audit::record()` use dotted names
before resolution.

### Shared limits

Call targets are estimates based on names and groups. A unique final name
can match an unrelated declaration. Import aliases, inheritance, dynamic
dispatch and complex receivers are not resolved. State classification is
syntactic and does not infer closure captures or effects of callees.
Neither profile extracts callback tables or provides execution, translation
or an output backend. Tree-sitter can recover partial syntax from invalid
input. Check `has_errors` in the export before using its spans.
