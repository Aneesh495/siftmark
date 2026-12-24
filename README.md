# Siftmark

A Nushell-native typed reconciliation workbench for comparing operational
exports. It works locally with explicit rules and preserves every input row.
A mismatch is never treated as a financial instruction.

[Architecture](docs/architecture.md) · [Acceptance plan](docs/acceptance.md)

## Run the initial comparison

```sh
make bootstrap
make test
make demo
```

Linux x86_64 GNU bootstrap downloads the official pinned Nushell 0.118.0
archive, verifies the SHA-256, extracts only the runtime, and checks its
version. Supply the original verified archive through `NU_ARCHIVE` for an
offline bootstrap. On other platforms, use a separately installed pinned
Nushell and `make test NU=/path/to/nu`.

The program accepts two JSON arrays of flat records with `id`, `currency`
and signed integer `amount_minor` fields, returning an ordered JSON array of
currency-qualified comparison groups. A duplicate key is ambiguous, never
silently matched; unmatched and changed rows retain source row positions
(zero-based). The strict JSON parser, structural field count and typed
core reject duplicate object fields, comments, trailing commas, noninteger
amounts and unknown field shapes. Currency tokens require uppercase three
letters; ISO code validity, foreign exchange and grouped settlement rules
are future work.

```sh
.build/nu --no-config-file siftmark.nu fixtures/invoices.json fixtures/settlements.json
```

The independent Python tests are verification only; all reconciliation and
input validation are executed by native Nushell. The current comparison is
bounded to exact keys with no aggregation or automatic adjustments.

### Wide-ledger reconciliation

The core builds one native Nushell group index over both ledgers. The group uses the native two-column identifier and currency key, so
delimiters, quotes and Unicode in identifiers cannot collide. Each group retains the original
per-ledger positions, including duplicates. Output groups are sorted by the
original identifier and currency; the index avoids scanning both full ledgers
for every distinct key. Run `make bench` for an end-to-end native CLI benchmark
with deterministic wide synthetic ledgers, repeated timings, and independent
Python-oracle verification of every result. No fixed runtime or speedup is
claimed across machines.

### Map different CSV and JSON exports

Use an explicit version-one mapping when the sources have different column
names. Nothing is inferred from an ID's appearance or from a file suffix.

```sh
make mapped-demo
.build/nu --no-config-file siftmark.nu fixtures/mapped-invoices.csv \
  fixtures/mapped-settlements.json --schema fixtures/mapped-schema.json
```

Each side declares `format` (`csv` or `json`), three source fields for
`id`, `currency`, and `amount_minor`, and an explicit list of `extra`
columns (which may be empty). See [the fixture mapping](fixtures/mapped-schema.json).
Names must be distinct, nonempty and match each input row/header exactly.
The comparison's business key remains the pair (ID, currency); this version
does not infer composite keys or aggregate duplicate rows.

CSV has a header, comma delimiters, quoted cells with doubled quotes, and LF
or CRLF record separators. Quoted line breaks are preserved; ragged rows,
malformed quotes, blank records and duplicate/unexpected headers fail before
comparison. All cells are first read as text, so `0007` remains distinct
from `7`. Amounts must be canonical signed base-ten integer text (no leading
zero padding, plus sign, whitespace, decimals or exponent); JSON amounts
must already be integers. Both must fit signed 64-bit minor units. JSON extras
may be strings, signed integers, booleans, or null; nested and floating extras
are deliberately rejected rather than coerced. Only regular valid UTF-8 files
are read.

Mapped results add the original decoded source record as `source` on each
lineage row. CSV amounts therefore remain their original strings in this
record, alongside the typed `amount_minor` used for comparison. Input
positions count data records (not physical CSV lines); every row is retained
exactly once, including duplicates and quoted multiline records. This preserves
decoded field values, not exact serialized bytes. A later receipt binds the
raw source bytes, mapping and result; this command never writes or modifies
the inputs. The original two-JSON-file command and output remain unchanged.
