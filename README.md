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
letters; ISO code validity and foreign exchange are outside the current scope.

```sh
.build/nu --no-config-file siftmark.nu fixtures/invoices.json fixtures/settlements.json
```

The independent Python tests are verification only; all reconciliation and
input validation are executed by native Nushell. The current comparison is
bounded to exact keys and, by default, no aggregation or automatic adjustments.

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
does not infer composite keys or aggregate duplicate rows by default.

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
decoded field values, not exact serialized bytes. The optional receipt
below binds the exact raw source bytes, mapping and result. The command
never writes or modifies the inputs. The original two-JSON-file command and output remain unchanged.


### Explicit grouped settlement evidence

```sh
.build/nu --no-config-file siftmark.nu fixtures/split-invoices.json \
  fixtures/split-settlements.json --grouped
```

Opt in with `--grouped` (also supported with `--schema`) when repeated
entries for the *same* exact ID and currency are legitimate split or
consolidated settlements. This is **group-level comparison only**: no
payment-to-invoice allocation is inferred, even when the totals balance.

Reports include `left_total_minor`, `right_total_minor`, and
`difference_minor` (left minus right). A missing side is null, not zero;
the difference is null when either side is absent. Groups with rows on
both sides and multiple rows on at least one side are `group-balanced`
or `group-mismatch`. The one-to-one and one-sided categories remain
unchanged. Every original row and position remains visible. Without the
flag, duplicate groups remain ambiguous, and the original report shape
is unchanged.

Each group total and each non-null difference must fit signed 64-bit
minor units. Opposite signs are cancelled before monotone accumulation
so a representable total is not rejected simply because a different
source order would overflow an intermediate sum. Unrepresentable results
fail the comparison without a partial report. No floating-point arithmetic,
cross-currency netting, payment instructions, or automatic write-back.


### Source-bound reconciliation receipts

```sh
.build/nu --no-config-file siftmark.nu fixtures/split-invoices.json \
  fixtures/split-settlements.json --grouped --receipt > evidence.json

.build/nu --no-config-file siftmark.nu fixtures/split-invoices.json \
  fixtures/split-settlements.json --grouped --verify-receipt evidence.json
```

The receipt encloses the same comparison result, plus its explicit mode,
Nushell version, byte lengths and SHA-256 digests of both source exports and
the optional schema, and exact fingerprints of the three evaluator files.
It includes a `receipt_sha256` covering the native compact JSON payload
before that digest is attached. No original file paths are recorded.
Repeated comparison of identical bytes using the same evaluator and runtime
creates byte-identical output, independently of working directory.

Verification requires the same original source bytes, schema (if supplied),
and reconciliation mode. It reads the original sources into immutable text
snapshots, recomputes the native report and receipt, checks optional
`--expected-sha256 HEX` against an independently acquired digest, and compares
the supplied receipt to the exact expected serialization (with or without
one trailing LF). Reformatting a receipt, changing even whitespace in an input
or schema, using a different evaluator, or rehashing a false report fails
verification. The verifier returns a concise verified digest and group
count on success, and an error without a report otherwise.

This is reproducible local evidence, not a signature, identity proof, approval
to move money, or a guarantee that the source records themselves are true.
Receipts can contain original operational records; keep them private unless
the data is explicitly suitable for sharing. Hashes bind the captured input
snapshots; the evaluator fingerprints are checked before and after execution,
not a remote attestation or protection from an adversarial local process.

### Explicit review policy (optional)

A version-one local JSON policy must define a nonnegative integer budget
for each exception status (`ambiguous`, `changed`, `group-mismatch`,
`left-only`, `right-only`) and an absolute discrepancy budget in minor
units for each observed currency. For example:

```sh
.build/nu --no-config-file siftmark.nu fixtures/invoices.json \
  fixtures/settlements.json --policy fixtures/policy-review.json
# This fixture intentionally exits 3, with a complete review report.
```

The policy compares **cumulative absolute differences** per currency, not
a signed net that could conceal opposite discrepancies. It counts only
unambiguous comparable records or, explicitly with `--grouped`, comparable
group totals. Missing and ambiguous groups have no measured difference;
their status budgets control whether they are allowed. A zero matched
amount is still measured. All observed currencies must be configured,
even if they have no measured groups; an unconfigured currency denies the
policy. Unused configured currencies do not affect a decision. Currency
codes are uppercase three-letter tokens, not a claim of ISO registration.

The result is `{report, policy}` with the original report, status counts,
policy budgets, separate measured/unmeasured group counts by currency,
and structured violations. If the absolute total exceeds the currency
budget, the report names the first group that exceeds it and leaves the
total unknown rather than risk overflowing a signed 64-bit quantity.
An entirely unmeasured currency also has a null total, distinguished by
`within_budget: null` and its comparable/unmeasured counts. A measured
zero has total zero. Grouped reconciliation still rejects unrepresentable
group totals or signed differences as malformed evidence; strict policy
comparison can identify a nonrepresentable difference as exceeding any
representable absolute budget.

No policy leaves the existing JSON array untouched. A valid allowed policy
exits 0, a valid denial exits 3 with the complete report, and malformed
evidence or a verification mismatch exits 2 without partial JSON.
Command-line parser errors are reported by Nushell itself.

A policy receipt has format `siftmark-policy-receipt-v1`, additionally
binds the policy's exact source bytes and native evaluator, and includes
the complete policy decision. Verification must supply the same policy
file and comparison mode; an otherwise valid denied receipt replays with
exit 3. The independently supplied digest identifies the artifact, not
its authenticity.

```sh
.build/nu --no-config-file siftmark.nu fixtures/invoices.json \
  fixtures/settlements.json --policy fixtures/policy-review.json --receipt > review.json
# Expected exit 3 for this sample.
.build/nu --no-config-file siftmark.nu fixtures/invoices.json \
  fixtures/settlements.json --policy fixtures/policy-review.json \
  --verify-receipt review.json
```

An allowed result only means the supplied review thresholds were met.
The tool does not authorize, initiate, approve or mutate any payment.

### Compare two verified snapshots

Create a receipt for each time point using the same runtime, evaluator,
mapping, mode and optional review policy. Supply each original pair of
exports alongside its receipt:

```sh
.build/nu --no-config-file siftmark.nu fixtures/invoices.json fixtures/settlements.json \
  --receipt > previous.json
.build/nu --no-config-file siftmark.nu fixtures/split-invoices.json fixtures/split-settlements.json \
  --receipt > current.json
.build/nu --no-config-file siftmark.nu compare \
  fixtures/invoices.json fixtures/settlements.json previous.json \
  fixtures/split-invoices.json fixtures/split-settlements.json current.json
```

Both complete receipts are verified by native replay, before the indexed
comparison runs. If independently acquired receipts' digests are available,
pass `--previous-sha256 HEX` and `--current-sha256 HEX`. The comparison result
includes both verified receipt digests, both policy verdicts (null without a
policy), an unchanged group count, and sorted added, removed or changed
groups with the complete previous and current evidence. A group whose status
is unchanged can still change because of row positions, amounts, or mapped
source fields. Byte-only changes that preserve the complete decoded group
are reflected in receipt digests, not invented group changes. IDs remain
currency-qualified; absent groups are null.

The shared `--schema`, `--grouped` and `--policy` flags apply to both
snapshots. Different evaluator, schema, mode or policy identities, mismatched
receipts or malformed data fail without partial results (exit 2). A valid
comparison exits 3 if either review policy denied its snapshot; both results
remain inspectable. It exits 0 otherwise. This is a change-set over two full
replays, not an incremental engine that avoids reading original data, nor
permission to make a financial adjustment.

### Relocatable Linux source distribution

`make package` creates `dist/siftmark-source.tar.gz` and `dist/SHA256SUMS`.
The archive contains the Nushell evaluator, launch script, fixtures, documentation
and verification suite, not a bundled interpreter or Git checkout. Builds from
the same source bytes produce the same archive bytes (fixed member order,
metadata and gzip timestamp).

```sh
(cd dist && sha256sum -c SHA256SUMS)
tar -xzf dist/siftmark-source.tar.gz -C /your/install/location
cd /your/install/location/siftmark
# Optional NU_ARCHIVE=/absolute/path/to/verified-Nushell-release.tar.gz for offline installation.
make bootstrap
make test
./bin/siftmark fixtures/invoices.json fixtures/settlements.json --receipt
```

The launcher also works through a symlink from any working directory. Paths
passed by the caller remain relative to that directory. The Linux x86-64 GNU
runtime is downloaded or supplied separately, checked against the pinned public
release SHA-256 and version, and installed beneath the extracted directory.
It is not placed on PATH globally. Policy denial (3) and malformed evidence (2)
retain their original exit codes, including through the launcher.

### Audit a reconciliation at a glance

`bin/siftmark summary invoices.json settlements.json` returns exact group and
source-row counts by currency and reconciliation status. Add `--schema` or
`--grouped` as with the original command. Counts include duplicate members and
zero-amount entries; they are not monetary totals and never net currencies.
Empty ledgers produce zero counts and an empty currency list. Use the full
report for per-group evidence.

### Inspect one source-verified group

`bin/siftmark explain invoices.json settlements.json --verify-receipt receipt.json --id INV-01 --currency USD`
replays the complete original receipt before selecting an exact currency-qualified
identifier (not a regex or path). Supply the original schema, mode and policy
flags as needed and optionally `--expected-sha256`. Missing evidence is reported
with `found: false` and `evidence: null`; a present zero amount is still evidence.
An invalid or tampered receipt produces no output. A valid denied policy still
returns the selected evidence with exit 3.

### Review unresolved groups in stable pages

`bin/siftmark review invoices.json settlements.json --verify-receipt receipt.json --limit 20`
selects only exceptions from the complete verified reconciliation. The fixed
review order is ambiguous, group-mismatch, changed, left-only, right-only,
then identifier and currency. Optional `--currency` and `--status` narrow the
queue; pass the returned `next_offset` as `--offset` until it is null. All
pages require the same original receipt and source bytes. This is a review
ordering, not a cross-currency risk calculation. A policy denial returns
exit 3 with usable evidence; invalid input aborts without output.

### Evaluate policy changes against identical evidence

`bin/siftmark policy-diff invoices.json settlements.json --baseline-policy old.json --candidate-policy new.json`
evaluates the two explicit policies independently and refuses comparison if the
source identities, evaluator or full report differ between the replays. It
returns both decisions and their independently reproducible receipt digests,
and labels the transition as newly-allowed, newly-denied, still-allowed or
still-denied. Exit 3 reflects the **candidate** denial, not the baseline;
exit 2 means invalid evidence or configuration. The command does not change
either policy or approve payments.

### Reconcile a portfolio of ledger pairs as one batch

Create a manifest relative to the files it describes:

```json
{"version":1,"jobs":[
  {"id":"day-1","left":"invoices.json","right":"settlements.json",
   "schema":null,"grouped":false,"policy":null},
  {"id":"day-2","left":"day2/invoices.json","right":"day2/settlements.json",
   "schema":null,"grouped":true,"policy":"review-policy.json"}
]}
```

Run `bin/siftmark batch manifest.json > batch.json`. Every job yields the
same complete native receipt as an independent reconciliation, ordered exactly
as declared. The manifest itself and all evaluator bytes are bound to the
batch digest. Reused resolved source paths must retain the same captured
identity across jobs. This is not a transactional filesystem snapshot:
individual inputs are captured separately, and any observed drift rejects
the complete result. Paths must remain under the manifest directory after
resolution; duplicate identifiers and manifests over 64 jobs are rejected.
A malformed job aborts without emitting any partial output, while all policy
denials are included in a complete valid batch (exit 3).
Run `bin/siftmark batch manifest.json --verify-batch batch.json` to validate
an exact native replay and optionally bind the independently obtained
`--expected-sha256`. Existing single-pair commands remain unchanged; a batch
digest is evidence of exact replay, not a signature or payment approval.


### Review exceptions across all verified batch jobs

```sh
bin/siftmark batch fixtures/batch.json > batch.json
bin/siftmark batch-review fixtures/batch.json --verify-batch batch.json --limit 20
```

The entire manifest and receipt are replayed before exposing any review page.
Every entry contains its exact job identifier, job receipt digest, policy
outcome (null when no policy was declared), and complete currency-qualified
group evidence. Same-key groups in different jobs stay distinct. Sort order
is exception status (ambiguous, group-mismatch, changed, left-only, right-only),
then original manifest order and literal ID/currency. Filter by `--job-id`,
`--currency`, or `--status`; an unknown job rejects rather than returning a
misleading empty page. Use `--offset` with the returned `next_offset`, and the
same original manifest, receipt and optional `--expected-sha256` for all pages.
Invalid evidence suppresses all output; any denied job leaves the result at
exit 3 even if a filter excludes it. It is not a monetary aggregate or payment
approval.

### Summarize a verified batch without row contents

`bin/siftmark batch-summary manifest.json --verify-batch batch.json` replays
the exact batch and produces ordered job counts and aggregate status/source-row
counts. The aggregate counts job-qualified groups; the same identifier and
currency in two jobs are two distinct groups. Each job exposes its receipt
digest and policy verdict (null if no policy was supplied), not original row
identifiers, amounts or mapped values. An empty batch gives explicit zero
counts. No monetary totals or cross-currency netting are computed. A valid
denial retains exit 3 and any replay failure exits 2 with no partial output.
An independently obtained digest can be supplied with `--expected-sha256`.

### Explain one exact batch group

`bin/siftmark batch-explain manifest.json --verify-batch batch.json --job-id day-1 --id INV-01 --currency USD`
replays the full batch, then exposes one literal job-qualified group and its
complete original evidence. A missing group is explicit (`found: false`,
`evidence: null`); an unknown job is an error. The batch and job receipt
digests and policy verdicts accompany the result. Any batch-wide policy
denial retains exit 3, even when inspecting an unrelated matched group.

### Compare two independently verified batches

`bin/siftmark batch-compare old-manifest.json old-batch.json new-manifest.json new-batch.json`
replays both batches completely. It lists added and removed jobs and compares
shared jobs by literal job ID, not manifest position. Shared jobs must have
identical evaluator, mode, schema and policy identities; incompatible
evidence fails without a partial result. Each shared job includes the
existing full snapshot comparison, including row lineage, and its old and
new receipt digests. Receipt-byte changes can mark a job changed even if
decoded group evidence is unchanged. Denial in either batch retains exit 3.
Optional `--previous-sha256` and `--current-sha256` bind independently
obtained batch digests.

The verified batch summary also reports currency-specific group counts,
original left/right row counts and status counts across all jobs. It does
not combine amounts across currencies, and identical keys in different
jobs remain separate evidence. An empty batch has an empty currency list.


### Candidate discovery (opt-in)

`siftmark candidates LEFT RIGHT --identifier exact --max-gap 0` builds a
review-only bipartite graph with original row positions and individual
integer amount gaps. Use `--identifier any` only when the declared comparison
should consider nonidentical identifiers within the same currency. The
nonnegative `--max-gap` is in minor units. A gap outside signed-64 range
cannot fit any supported tolerance and is not an edge. The graph retains
every original vertex, including isolated rows and mapped source fields.
It binds the captured source bytes and explicit rule without choosing a
match or issuing a financial instruction. `--pair-cap` (default 100000,
maximum 500000) limits examined pairs across eligible key buckets; exceeding
the cap fails without returning a partial graph. The original strict and
grouped reconciliation commands are unchanged.


### Exact bounded assignment witness

`siftmark assignment LEFT RIGHT --identifier exact --max-gap 0` enumerates
injective candidate matchings under a declared work cap. It maximizes the
number of paired records, then minimizes the sum of their integer gaps.
The total is encoded as exact base-one-billion limbs, preserving sums above
the signed-64 input range. The output provides two different witnesses if
the optimum is ambiguous, the count of all optimal matchings, their union
of possible pairs, and the intersection of forced pairs. It is diagnostic
only: no matching is approved, no source rows are changed, no funds moved.
The solver indexes incident edges and separates connected bipartite
components; each component permits 24 active vertices per side and shares
one state-attempt budget of 1–250000 (default 100000). Component optima add
in cardinality and exact penalty, and their optimal sets combine as a
Cartesian product. The report includes deterministic component evidence
and `optimum_count_factors` (non-unit factors, empty product 1).
`optimum_count` is a signed-64 integer when representable and null otherwise;
the factors are always exact, including counts above signed-64 range.
An alternate witness changes the first ambiguous component only. Oversized
connected components and exhausted shared budgets fail closed; no
arbitrary-scale or approximate optimizer claim is made.


For mapped exports with explicitly declared integer time-tick extra columns,
both candidate and assignment commands accept
`--left-time-field LEFT_EXTRA --right-time-field RIGHT_EXTRA --max-time-gap TICKS`.
All three flags are required together; the schema must declare both names.
The window is inclusive, stays within each currency, excludes gaps beyond
signed-64 range and preserves the decoded source values. Exact integer ticks
or canonical integer strings are accepted; timestamps, missing values and
fractional ticks are rejected rather than inferred. The assignment objective
continues to minimize amount gap among eligible edges; time is only a gate.

### Replayable candidate and assignment evidence

Both diagnostic operations support explicit source-bound receipts without
altering their normal output:

```sh
siftmark assignment left.json right.json --max-gap 2 --state-cap 100 --receipt > assignment.json
siftmark assignment left.json right.json --max-gap 2 --state-cap 100 --verify-receipt assignment.json
siftmark candidates left.json right.json --max-gap 2 --receipt > candidates.json
siftmark candidates left.json right.json --max-gap 2 --verify-receipt candidates.json
```

The receipt binds the exact captured source and optional schema bytes, all
declared rule parameters, the native result, the relevant implementation
file fingerprints and Nushell version. Supply the same operation, sources
and rule/caps on replay; optional `--expected-sha256` checks a separately held
lowercase digest. Supplied JSON is never interpreted to choose a rule and
only the exact native serialization (optionally one final newline) is
accepted. Tampered or rehashed evidence fails even without an expected
digest. A digest is an identity check, not a signature or an approval to
perform financial transactions.

### Compare two assignment scenarios

Create both receipts from the same captured inputs and implementation while
explicitly changing the identifier rule and/or amount-gap limit:

```sh
siftmark assignment left.json right.json --max-gap 0 --receipt > baseline.json
siftmark assignment left.json right.json --max-gap 2 --receipt > candidate.json
siftmark assignment-compare left.json right.json baseline.json candidate.json \
  --baseline-max-gap 0 --candidate-max-gap 2
```

The comparison replays both exact native receipts before reporting changed
eligible, forced and possible edges, each scenario's exact objective and
ambiguity factors, and both receipt identities. Supply identical relevant
schema, time window and work caps for both scenarios; optional independent
baseline/candidate SHA-256 checks bind externally held identities.
The output describes changed evidence under declared rules, not a decision
to accept a match or move funds.

### Changes between independently captured assignments

Use the same explicit mapped schema, candidate rule and caps to create each
`assignment --receipt`; declare a stable, unique nonblank row identity as
an extra field on each side. Compare separate captures:

```sh
bin/siftmark assignment-change before-left.json before-right.json before-receipt.json     after-left.json after-right.json after-receipt.json     --schema mapping.json --left-key source_key --right-key source_key
```

Both receipts are replayed independently. Identity is qualified by side and
currency, so physical row reorder does not fabricate changes. Changed source
evidence and changed candidate, forced or possible pairs seed a least-fixed-
point traversal through both old and new component memberships, including
bridges which merge or split components. Isolated changed rows are retained.
The output lists affected keys (canonical JSON triples), affected component
objectives and exact optimum counts, and untouched component counts. This is
an explanation of complete recomputation, not an incremental speedup claim or
a recommendation to alter financial records.


For an immutable comparison artifact, add `--receipt` to the same
`assignment-change` invocation. Store the exact output and its digest
separately. Replay with the same explicit capture paths, rule, identity
fields and caps, replacing `--receipt` with
`--verify-receipt change.json --expected-sha256 <digest>`. Both assignment
receipts must still independently replay; the new comparison receipt
also binds the change-analysis implementation, runtime, source identities,
and full closure evidence. It is not a signature or an authorization to
make adjustments. Regenerate the underlying assignment receipts when
changing evaluator versions.


### Native assignment stage profiling

Run `.build/nu --no-config-file scripts/profile_assignment.nu 1000 --repetitions 3`
(or sizes 2,000, 5,000 and 10,000). On the controlled sparse disjoint
fixture, the native profiler captures graph construction, assignment from
that exact graph, and JSON serialization separately using Nushell's
monotonic timer, retaining the actual computed values. Each repetition
must produce the same graph/result digests as the excluded warm-up.
Fixture generation, hashing, process startup and final formatting are
not included. The report includes the fixture and implementation hashes,
runtime and exact result. The standard test independently constructs the
entire expected result and checks both source and relocated executions.
Do not extrapolate this workload to dense connected components or treat
different runner timings as controlled speedup evidence.


### Coverage across all optimal assignments

`siftmark assignment-coverage LEFT RIGHT` returns a separate
`siftmark-assignment-coverage-v1` envelope with the unchanged assignment result
and its native serialization digest. For each input side, positions are split
into guaranteed (covered in every optimum), possible-not-guaranteed (covered in
some but not all), and never (covered in no optimum, including isolated rows).
A guaranteed row does not imply a forced pair: one row and two equal candidates
can give a guaranteed left row with no forced edge. The same explicit
candidate and state bounds apply; no partial certainty is returned on failure.
The operation also supports its own exact replay receipt. This is diagnostic
evidence, not settlement authorization.


### Explicit assignment-review diagnostics

`siftmark assignment-review LEFT RIGHT --policy POLICY.json` evaluates the
same exact optimum-coverage diagnostic against explicit per-currency limits,
without making or authorizing any settlement. The version 1 assignment
policy is distinct from the strict reconciliation policy:

```json
{
  "version": 1,
  "assignment_budgets": {
    "USD": {
      "max_ambiguous_components": 0,
      "max_optional_left": 0,
      "max_optional_right": 0,
      "max_total_gap_minor": 100,
      "max_unmatched_left": 0,
      "max_unmatched_right": 0
    }
  }
}
```

The result records each observed currency's exact optimum gap (base-1e9
limbs), cardinality, guaranteed/optional/never-covered rows and unmatched
count. A guaranteed row is not a guaranteed pair; optional coverage is
different from the count unmatched in each optimum. An observed currency
without an explicit budget is denied; configured but absent currencies are
listed separately. There is no cross-currency arithmetic or selected-witness
dependence. Exit 3 means a valid diagnostic exceeded a policy limit; exit 2
means malformed/invalid input. `--receipt` and `--verify-receipt` bind
the exact captured policy bytes, native coverage, inputs and implementation;
the digest is not a signature. Replaying a denied diagnostic also exits 3.
No operation executes or approves a transaction.

The bundled `fixtures/assignment-policy-review.json` is a synthetic example
for the two bundled fixture files at an explicit 100-minor-unit candidate limit.
This is a reproducible diagnostic exercise, not an authorization or actual financial data.

```sh
bin/siftmark assignment-review fixtures/invoices.json fixtures/settlements.json \\
  --identifier exact --max-gap 100 --policy fixtures/assignment-policy-review.json --receipt
```

The standard package acceptance replays this exact example through the relocated
symlink entrypoint, compares source and installed receipts, and checks valid
policy denial, changed captured source/policy and cross-operation rejection.
