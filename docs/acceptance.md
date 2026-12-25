# First native reconciliation acceptance

The fixtures deliberately cover an exact match, a changed minor-unit amount,
a right-only key, two distinct currency-qualified keys with the same invoice
ID, and a duplicated left key. A correct receipt preserves all ten source
positions exactly once across six business-key groups. An ambiguous duplicate
is not reported as matched even if the amount is identical. A shuffled source
must retain the same business classification and amounts, while row positions
correctly follow the original source order.

Reject empty/non-string IDs, invalid currency tokens, non-integer amounts,
missing fields and inconsistent record shape. Monetary adjustment is outside
the first comparison; an unmatched row never implies a financial instruction.

## Mapped CSV/JSON acceptance

The independent Python oracle covers distinct source headers, zero-padded
identifiers, signed 64-bit endpoints, reordered columns, quoted/doubled quotes,
embedded line breaks, null/boolean/integer extras, source positions, duplicate
ambiguity, and a deterministic 7,004-row mapped stress test. It confirms that
inputs remain byte-identical. Invalid mappings, repeated headers/fields,
malformed or ragged CSV, noncanonical/overflowing money, unsupported JSON types
and nonregular input files fail without an output report. The built-in
Nushell interpreter is the runtime; Python only generates fixtures and checks
the results.

## Opt-in group settlement acceptance

The independent Python arbitrary-precision oracle validates one-to-many,
many-to-one and many-to-many groups, currency boundaries, missing versus
zero totals, mismatches and full mapped source lineage. All distinct
permutations of large cancelling signed terms must produce the same
representable result. Unrepresentable totals and differences must reject the
entire report. A large single group exercises 5,001 retained rows; the
default comparison must still report ambiguous duplicates with the original
shape. Inputs remain byte-identical.

## Native receipt replay acceptance

Compare native compact JSON SHA-256 against an independent Python encoder,
including Unicode IDs, CRLF source bytes, no final newline, strict/grouped
mode and explicit mapped schema. Verify from an unrelated directory and exact
source copy; reject altered source bytes, schema encoding, mode, evaluator,
malformed/nonregular receipts, a wrong independent digest, and a forged
report with a freshly computed checksum. Verify zero-group receipts without
inventing data. The original comparison output must be byte-compatible and
all source files remain untouched.

## Review-policy acceptance

An independent Python arbitrary-precision oracle tests 48 seeded mixed
currency cases across strict and grouped modes, plus exact threshold
boundaries, cancelling positive/negative discrepancies, very large signed
operands, duplicate/malformed policy fields, unconfigured currencies, missing
versus zero, mapped CSV/JSON, and empty input. An excess must deny with a
complete native result and never overflow or silently net across currencies.
An invalid policy emits no report. Exact policy bytes and evaluator are
bound in evidence; a denial receipt verifies as a denial and a rehashed
false decision fails replay.

## Source-verified snapshot change-set acceptance

Two original input pairs and exact replayable receipts must be supplied.
An independent Python dictionary keyed by (id, currency) compares full
native groups and verifies both receipt digests, sorted changes, and
unchanged counts. Test twelve seeded randomized strict/grouped snapshot
pairs, empty inputs, same-status changes including mapped source values,
semantically unchanged input with different raw bytes, and added/removed
groups. Reject tampering on either side, even after independently rehashing,
an incorrect expected digest, or incompatible source/mode/policy evidence
without partial output. Either valid denial must retain exit 3 and both
policy verdicts. Native comparison is not an incremental source scan.

## Source distribution acceptance

`make package` uses an explicit manifest. When adding a shipped source file,
update that manifest in the same change. The standard suite checks that
untracked fixture JSON stays out, that a copied source tree produces the same
archive bytes, and that a symlinked installation in a directory with spaces
produces byte-identical receipts, replays, compares and preserves denial codes.
Missing/wrong runtime and symlinked source files fail closed; replay rejects a
changed evaluator. CI independently extracts the archive and uses its own
offline bootstrap from the verified upstream asset, runs the complete native
suite and compares a second source distribution byte-for-byte.

## Installed auditor acceptance

The deterministic source archive ships the audit suite. The installed CLI
is exercised through a symlink from outside its installation directory for
summary, exact group explanation, exception review pagination, and
same-evidence policy sensitivity. Native tests cover empty sources, grouped
duplicates, exact identifier/currency separation, malformed sources,
arbitrary schema-aware reports, changed or tampered receipts, policy denial,
and signed-integer bounds. A successful audit never authorizes a payment.

Ordered batch acceptance compares each mixed strict/grouped/mapped/policy job
against an independently invoked native receipt. Tests reject duplicate
jobs/fields, invalid flags, symlinks escaping the manifest directory, tampered
sources and raw manifest drift. Empty batches are explicitly valid; a malformed
job suppresses every partial result.


## Change analysis receipt and closure oracle

The standard source and relocated suites compare native change closure
against an independent union-edge fixed point across 200 deterministic
generated controls and one 1,000-component sparse capture. The CLI tests
also exercise source digests, both assignment receipt digests, native
implementation binding, deterministic output, detached expected digest,
and rejection of altered comparison evidence or incompatible flags.
These are synthetic diagnostics, not measurements of financial quality.
