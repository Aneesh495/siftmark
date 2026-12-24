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
