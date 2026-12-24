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
