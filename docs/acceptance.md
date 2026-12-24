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
