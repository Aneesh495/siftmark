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
3. Explicit exact-key grouped settlement and split-payment evidence;
   explain differences without inventing individual allocations. Inferred
   cross-key/composite matches remain out of scope.
4. Policy gate and deterministic report manifests. Bind exact input bytes and
   mapping rules to a report, independently replay the comparison.
5. Source-verified snapshot comparison, artifact output, documented automation workflows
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

The native CLI implements all five stages: typed ingestion, exact settlement
groups, source-bound receipts, review policies, full-replay change sets, and
a relocatable Linux source distribution. The deployment boundary is the local
installation, not a server or financial execution service.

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

## Explicit ingestion boundary

```text
versioned schema (per-side format, 3 distinct field mappings, allowed extras)
                  │
                  ├── strict JSON parse + duplicate/nested field count
                  └── strict CSV grammar + header-as-record + row width
                              │
               canonical typed row + whole decoded source record
                              │
              indexed native comparison + position/source lineage
```

All three business columns remain typed, exact and currency-qualified. CSV
never infers numeric IDs: only the declared minor-unit field is converted,
after verifying canonical integer text and signed 64-bit range. JSON uses
native integer values. Extras are explicitly declared and carried intact, not
silently ignored. This version accepts only flat scalar JSON extras in a
lossless supported subset. A malformed file, mapping, header, or row returns
an error before any report. The original decoded source is preserved per
lineage item; optional receipts bind exact source byte identity and mapping
provenance.


## Group totals with exact signed arithmetic

Default comparison still treats every duplicate group as ambiguous. In
explicit grouped mode the native core separates nonnegative and negative
amounts per ledger side and consumes a term opposite to the running total
while possible. Addition is guarded at both signed endpoints. Once one
sign is exhausted, the remaining sum is monotone: an overflow therefore
means the actual final total cannot be represented. The reported difference
also has an independent subtraction guard, avoiding negating the minimum
signed integer. Source lineage is unaffected by the summation order.

A missing ledger side has a null total and difference, not a fabricated
zero. Equal group totals describe a balanced group, without establishing
which rows correspond or whether payment occurred. No fuzzy cross-key
allocation, cross-currency conversion, or data modification.


## Source-bound native receipt

```
exact source snapshots + mode + schema + evaluator fingerprints
                     |                 |
               native ingestion --> indexed reconciliation
                     |                 |
             byte identities + complete native report
                     |
               compact JSON + SHA-256
                     |
          independent full offline replay
```

The CLI captures valid UTF-8 input snapshots once and parses those same
strings. Hashes refer to their exact bytes, not normalized decoded records.
The implementation fingerprints cover the CLI and both native modules and
are checked before and after reconciliation. Receipt verification requires
the original sources, recomputes the complete canonical native payload, and
compares the entire serialization, rejecting duplicate keys, modified lines,
forged rehashed outputs and alternate schema bytes without permissive receipt
parsing. An independent digest can identify one exact artifact. No private
source data are transmitted; report lineage is local and may itself be
sensitive. Hashing is not signing and is not a payment instruction.

## Review policy boundary

An explicitly selected policy is parsed from the same captured byte snapshot
that is fingerprinted. Strict native JSON and structural field counts reject
duplicate fields; all budgets are exact nonnegative signed-64 integers.
The reconciler still produces the original groups and lineage unchanged.
The policy layer counts every exception status and then partitions the
report by currency, evaluating only measured comparisons. Each group is
tested against the remaining absolute budget *before* taking its magnitude,
so a signed minimum or overflowing mathematical difference cannot wrap
into approval. No signed netting or cross-currency cancellation is allowed.
Missing and ambiguous groups remain unmeasured, with separate status budgets.

Policy receipts use a separate version identifier and bind exact policy
bytes and the policy implementation in addition to the original
reconciliation fingerprints. Denial is a valid result, not a parser error.
Replay checks the complete native serialization and independently supplied
digest where provided, then returns the same decision. Neither outcome is
financial authorization.

## Snapshot comparison after exact replay

The comparison entry point first runs the existing native receipt verifier on
each original input pair. A verified receipt's captured report is passed
directly to comparison; neither receipt is reopened or parsed permissively.
Both snapshots must share evaluator fingerprints, mode, and exact mapping and
policy identities. A single native group index joins the two reports by
(id, currency). Unlike a status-only comparison, it compares complete group
records, including positions, decoded source fields and amounts. Missing
groups are null. The report explicitly preserves both receipt digests and
policy verdicts. Either policy denial is a valid review result with exit 3;
malformed or inconsistent evidence fails before output. This still performs
two complete reconciliations: the index avoids repeated scans of the
verified group reports, not replay of the original sources.

## Distribution boundary

The shell launcher only resolves its installation and enforces the pinned
interpreter version. It delegates every reconciliation and comparison to the
same native Nushell CLI. A source-only USTAR/gzip archive contains explicitly
listed paths with fixed metadata; a separately checksum-verified upstream
Nushell archive supplies the runtime. A clean extraction needs neither Git nor
an existing repository checkout. The test runner is not required for normal CLI
execution.

## Independent review views

The original reconciliation report remains the authoritative group evidence.
The audit commands are projections over the same typed report, not additional
matching algorithms:

```text
source bytes + schema + grouped mode
       |
       v
 exact native reconciliation  ---> summary (row/group/status counts)
       |
       v
 receipt (source + evaluator + report + optional policy)
       |                |
       v                v
 exact replay        policy-diff (two independently bound evaluations)
       |
       +--> explain (single id/currency)
       +--> review (ordered, filtered exception pages)
```

A review page is tied to the original receipt digest and cannot silently shift
if a source is edited. Every comparison preserves the complete report and
source identities; different policies may change decisions, but not the
matching result. Receipts are version-bound to evaluator bytes. Upgrading
Siftmark requires an explicit fresh reconciliation or retention of the
original evaluator for historical replay. A digest proves deterministic
equality, not authority, signature, or permission to authorize a payment.

## Ordered batch receipts

A batch manifest declares an ordered set of independent reconciliations.
Each path is resolved relative to the manifest directory, each job passes the
existing strict ingestion/reconciliation/policy pipeline, and each result
retains its own sealed receipt. The enclosing digest binds the raw manifest,
evaluator and ordered receipts. A reused resolved path is compared across
its captured source identities; source drift or malformed inputs abort the
whole batch. A policy denial is evidence, not malformed input.

```text
bounded manifest -> validate all names and paths
       -> ordered native reconciliations (sealed receipts)
       -> compare reused source identities and evaluator
       -> batch digest + complete result or no output
```


### Batch review view

The portfolio queue is downstream of `verified-batch`, shared by batch
verification and batch review. The full ordered receipt is replayed, including
all policies and raw source identities, before narrowing the result. Within
a page, each entry preserves job ID and per-job receipt digest. Exception
priority, manifest order and literal currency-qualified IDs determine stable
pages, independently of amounts. A filter never changes full-batch denial.

The compact single and batch summary projections share the pure native
`modules/summary.nu` implementation. It owns status counts, lineage row
counts, currency partitions and the aggregate counts across jobs. The
entrypoint still owns capture and full receipt replay; the summaries only
consume already reconciled records. The module is included in implementation
fingerprints. `make native-test` runs direct Nushell controls for empty,
currency-separated, ambiguous, grouped, large cancellation and batch
cases; `make test` adds the independent Python entrypoint oracle suite.

Direct native ingest/policy controls also exercise the module boundary without
CLI serialization: literal identifiers, exact signed integer limits, source
lineage, duplicate fields, cumulative policy-budget exhaustion, ambiguity and
group cancellation. Python's independent arbitrary-precision oracle remains
part of the full test suite. Both native fixtures travel in the source archive.

### Disjoint candidate specialization

When each active left and right endpoint occurs in exactly one edge, cardinality-first optimality forces every edge. The native specialized solver builds the same canonical component evidence, two charged attempts per edge, exact two-limb penalty, and unique optimum as the general enumerator; isolated endpoints remain in the original graph. All connected or ambiguous cases retain the general search. The optional native profiler comparison evaluates the unchanged general algorithm and specialization on the identical graph in one process, checks complete serialized equality, and measures both paths with warm-up excluded. Timings characterize this synthetic sparse family only, not arbitrary ledger workloads.
