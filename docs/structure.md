# Syntax evidence for the SPI

Ruby and PHP are off by default. Enable either or both with `index --langs`. To inspect native syntax for one indexed file, run

```sh
spindlebox index /path/to/project --langs default,ruby,php
python -m spindlebox.extract.structure --root /path/to/project src/example.rb > example.structure.json
```

The optional export reads raw bytes and checks their hash against the SPI. It parses one file at a time without executing it. Version 2 includes the grammar name, grammar version when available, file hash, parse error flag and three collections. This version changes only the optional export. When Ruby or PHP is enabled, the SPI stores the selected languages in `project.langs`.

* Each node records its local ID, parent, field, native type, named flag, missing/error markers and half-open byte offsets. Read those offsets against the original bytes, including CRLF.
* Each entry in `spans` holds a one-based inclusive line pair in `span` and the IDs of all named nodes on that exact span in `candidates`. Zero or multiple matches are possible.
* Each entry in `items` retains its SPI address, ordinal and kind. Its `span_id` is a zero-based index into `spans`. Version 1 repeated the span and candidate list on every item. Version 2 stores them once even when hundreds of declarations share one line. Follow `spans[item.span_id].candidates` and look up each ID in `nodes`. Even a unique match needs a declaration check before automated rewriting.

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
Operator names such as `<=>` and `[]=` remain literal. The signature models
argument forwarding (`...`) as a single variadic parameter named `...`.
The SPI does not record visibility or expand the forwarded arguments.

Calls and instance-variable accesses inside ordinary brace and `do ... end`
blocks belong to the enclosing callable. Calls include simple receivers such
as `@log.info(1)` and `@@log.info(1)`. A `->` lambda has its own item.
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
call and normalizes both annotations to `option<i64>`. Built-in type lookup
ignores case and raw annotations retain their spelling. Complex types such
as unions and intersections can fall back to `any`.

Constructor promotion marks instance mutation. Both `public int &$n` and
`int &$n` give a parameter named `n`.
Direct assignments and prefix or postfix updates such as `++$this->count`
and `$this -> count++` also count as mutation, as do reference assignments
such as `$this->x =& $y`. Spaces and comments can separate the receiver and operator.
Properties do not become SPI type records. Static calls such as
`\App\Audit::record()` use dotted names before resolution.

### Shared limits

Call targets are estimates based on names and groups. A unique final name
can match an unrelated declaration. Ruby calls resolve only to Ruby items
and PHP calls only to PHP items. The original languages still share a lookup
pool. Calls and edges through shared context keys can join those languages.
Both kinds of edge stay within a pool, including for ambiguous calls,
reverse dependencies, workflows and dead-code checks.
Import aliases, inheritance, dynamic dispatch and complex receivers are
not resolved. State classification is
syntactic and does not infer closure captures or effects of callees.
The SPI represents Ruby class variables (`@@count`) and PHP static properties
(`self::$count`) with `reads_captured` or `mutates_captured`. It has no separate
class-state label. Indexed writes such as `@@items[0] = 1` and `self::$a[1]++`
count as mutations. In multiple assignment, an instance write takes precedence,
as in `@@n, @x = 0, 1`. Variables used only as indices are reads.

Use UTF-8 for both languages. Indexing reports and skips invalid UTF-8,
non-UTF-8 declarations in Ruby header comments or PHP `declare(encoding=...)`
statements (case insensitive), and files that hit the extraction recursion
limit or exceed 200 dotted group levels, including the file path.
For Ruby, we check the first line for a comment, or the second line
after a shebang. We match the first case-insensitive `coding` followed by
`:` or `=` and an encoding name, allowing whitespace around the separator
and a quote before the name.
This includes `encoding` and `fileencoding`. Only `UTF-8` and `UTF8` are
accepted, in any case.
These checks do not bound total parsing time or memory.

Neither profile extracts callback tables or provides execution, translation
or an output backend. Tree-sitter can recover partial syntax from invalid
input. Check `has_errors` in the export before using its spans.
