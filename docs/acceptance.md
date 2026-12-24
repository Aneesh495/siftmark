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
