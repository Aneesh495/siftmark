# Siftmark architecture

Siftmark is a local, Nushell-native reconciliation workbench for comparing
independent operational records, such as an invoice export and a settlement
export. Its primary outputs are typed mismatch tables and reproducible
row-level receipts, not a dashboard or a database service.

## Product contract

* Explicit schema mapping, rather than inferring business keys from column
  similarity.
* Integer minor currency units, currency-qualified identity, no floating-point
  money adjustment, and no silent coercion of malformed data.
* Preserve source record positions and original field values. Never silently
  discard duplicate keys or equate missing data with zero.
* Deterministic reconciliation categories for matching, changed, absent and
  ambiguous records. Every input row must be accounted for exactly once,
  even where one business identity appears multiple times.
* Reports describe differences, not verified bank settlement or approval to
  move money. Input data remains local and is never modified.

## Iterations

1. Native typed two-source reconciliation with equality controls, duplicate
   treatment, source row positions and independent fixture oracle.
2. Versioned schema and key mappings, explicit CSV/JSON ingestion, exact
   integer conversion and invalid-row diagnostics.
3. Subset/composite matching, grouped settlement and split-payment evidence;
   explain differences without concealing ambiguity.
4. Policy gate and deterministic report manifests. Bind exact input bytes and
   mapping rules to a report, independently replay the comparison.
5. Incremental comparison, artifact output, documented automation workflows
   and clean native Linux installation/checks. Explicitly distinguish observed
   reconciliation from guarantees of source authenticity.

```mermaid
flowchart LR
  A[Source A export] --> M[Explicit typed schema mapping]
  B[Source B export] --> M
  M --> K[Key and duplicate grouping]
  K --> R[Native Nushell reconciliation]
  R --> D[Differences and row lineage]
  D --> V[Policy and offline replay]
```

Progress: planning and native toolchain preflight, not a published release.

### One indexed pass

Typed validation tags each row with its ledger side and original position.
Native `group-by id currency --to-table` indexes the separate typed identity
columns, avoiding delimiter-concatenation ambiguities and repeated full-ledger
scans per unique key. The
classifier reads only the members of its group, sorts each side by position,
and sorts the resulting groups by their original identifier and currency.
The independent oracle checks the whole ordered output, including adversarial
identifiers, duplicate lineage and thousands of different keys. Benchmark
numbers include validation, grouping, JSON parsing and native process startup.
