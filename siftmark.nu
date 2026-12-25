use modules/core.nu reconcile
use modules/candidates.nu candidate-graph
use modules/assignment.nu [solve-graph solve-coverage]
use modules/change.nu assignment-change
use modules/ingest.nu [raw-text parse-schema parse-flat-json parse-mapped object-field-count]
use modules/policy.nu [parse-policy evaluate-policy parse-assignment-policy evaluate-assignment-policy]
use modules/summary.nu [summary-for batch-summary-for]

const ROOT = path self .
const IMPLEMENTATION = ["siftmark.nu" "modules/core.nu" "modules/ingest.nu" "modules/summary.nu"]

def fingerprints [has_policy: bool]: nothing -> record {
    let paths = if $has_policy { $IMPLEMENTATION | append "modules/policy.nu" } else { $IMPLEMENTATION }
    $paths | reduce -f {} {|relative, acc|
        let source = ([$ROOT $relative] | path join)
        let sha = (raw-text $source "implementation" | hash sha256)
        $acc | insert $relative $sha
    }
}

def source-identity [raw: string]: nothing -> record {
    {sha256: ($raw | hash sha256), bytes: ($raw | into binary | bytes length)}
}

# Hash exactly the captured UTF-8 bytes that are parsed, not a second reopen
# of the ledger. The receipt never stores local paths and is reproducible from
# the same bytes and evaluator, independently of working directory.
def receipt-for [left_raw: string, right_raw: string, schema_raw: any, grouped: bool, report: list, implementation: record, policy_raw: any, decision: any]: nothing -> record {
    let base = {
        format: "siftmark-receipt-v1"
        runtime: (version | get version)
        mode: (if $grouped { "grouped" } else { "strict" })
        sources: {
            left: (source-identity $left_raw)
            right: (source-identity $right_raw)
            schema: (if $schema_raw == null { null } else { source-identity $schema_raw })
        }
        implementation: $implementation
        report: $report
    }
    let payload = if $policy_raw == null { $base } else {
        $base | update format "siftmark-policy-receipt-v1" | update sources ($base.sources | insert policy (source-identity $policy_raw)) | insert policy $decision
    }
    let sha = ($payload | to json --raw | hash sha256)
    $payload | insert receipt_sha256 $sha
}

# Without a receipt flag the original typed JSON/report interface is unchanged.
# Verify requires the original sources, explicit mapped schema and group mode.
# Only an exact native serialization is accepted, avoiding duplicate-member or
# permissive-parser ambiguity. Receipt digest is not a signature.
def reconcile-command [left: path, right: path, schema: any, grouped: bool, receipt: bool, verify_receipt: any, expected_sha256: any, policy: any]: nothing -> record {
    if $receipt and $verify_receipt != null {
        error make {msg: "receipt and verify-receipt are mutually exclusive"}
    }
    if $expected_sha256 != null {
        if $verify_receipt == null or not ($expected_sha256 =~ '^[0-9a-f]{64}$') {
            error make {msg: "expected-sha256 requires verify-receipt and 64 lowercase hex digits"}
        }
    }
    let bind = ($receipt or $verify_receipt != null)
    let has_policy = ($policy != null)
    let before = if $bind { fingerprints $has_policy } else { {} }
    let left_raw = (raw-text $left "left")
    let right_raw = (raw-text $right "right")
    let schema_raw = if $schema == null { null } else { raw-text $schema "schema" }
    let policy_raw = if $has_policy { raw-text $policy "policy" } else { null }
    let rule = if $has_policy { parse-policy $policy_raw } else { null }
    let report = if $schema_raw == null {
        let names = [id currency amount_minor]
        let a = (parse-flat-json $left_raw $names "left")
        let b = (parse-flat-json $right_raw $names "right")
        reconcile $a $b false $grouped
    } else {
        let mapping = (parse-schema $schema_raw)
        let a = (parse-mapped $left_raw $mapping.left "left")
        let b = (parse-mapped $right_raw $mapping.right "right")
        reconcile $a $b true $grouped
    }
    let decision = if $has_policy { evaluate-policy $report $rule $grouped } else { null }
    let denied = if $has_policy { not $decision.passed } else { false }
    if not $bind {
        let result = if $has_policy { {report: $report, policy: $decision} } else { $report }
        return {encoded: ($result | to json --raw), denied: $denied}
    }
    if (fingerprints $has_policy) != $before {
        error make {msg: "implementation changed during reconciliation"}
    }
    let sealed = (receipt-for $left_raw $right_raw $schema_raw $grouped $report $before $policy_raw $decision)
    let encoded = ($sealed | to json --raw)
    if $verify_receipt == null { return {encoded: $encoded, denied: $denied} }
    let supplied = (raw-text $verify_receipt "receipt")
    if $expected_sha256 != null and $expected_sha256 != $sealed.receipt_sha256 {
        error make {msg: "receipt differs from independently supplied digest"}
    }
    if $supplied != $encoded and $supplied != ($encoded + "\n") {
        error make {msg: "receipt differs from exact native reconciliation replay"}
    }
    let verification = {verified: true, receipt_sha256: $sealed.receipt_sha256, group_count: ($report | length)}
    let result = if $has_policy { $verification | insert policy_passed $decision.passed } else { $verification }
    {encoded: ($result | to json --raw), denied: $denied, sealed: $sealed}
}

def main [left: path, right: path, --schema: path, --grouped, --receipt, --verify-receipt: path, --expected-sha256: string, --policy: path] {
    let result = try {
        reconcile-command $left $right $schema $grouped $receipt $verify_receipt $expected_sha256 $policy
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    if $result.denied {
        print $result.encoded
        exit 3
    }
    $result.encoded
}

# Candidate discovery is explicitly separate from exact reconciliation.
# Source identities bind the graph to the actual bytes, including mapped extras.
def time-policy [left_field: any, right_field: any, max_ticks: any]: nothing -> any {
    if $left_field == null and $right_field == null and $max_ticks == null { return null }
    if $left_field == null or $right_field == null or $max_ticks == null {
        error make {msg: "time window requires both declared fields and max-time-gap"}
    }
    if ($left_field | str trim | is-empty) or ($right_field | str trim | is-empty) or $max_ticks < 0 {
        error make {msg: "time window field names must be nonempty and time gap nonnegative"}
    }
    {left_field: $left_field, right_field: $right_field, max_gap_ticks: $max_ticks}
}

def candidate-command [left: path, right: path, schema: any, identifier: string, max_gap: int, pair_cap: int, time_rule: any]: nothing -> record {
    let left_raw = (raw-text $left "left")
    let right_raw = (raw-text $right "right")
    let schema_raw = if $schema == null { null } else { raw-text $schema "schema" }
    let graph = if $schema_raw == null {
        if $time_rule != null { error make {msg: "time window requires an explicit mapped schema"} }
        let names = [id currency amount_minor]
        let a = (parse-flat-json $left_raw $names "left")
        let b = (parse-flat-json $right_raw $names "right")
        candidate-graph $a $b false $identifier $max_gap $pair_cap
    } else {
        let mapping = (parse-schema $schema_raw)
        if $time_rule != null {
            if not ($time_rule.left_field in $mapping.left.extra) or not ($time_rule.right_field in $mapping.right.extra) {
                error make {msg: "time fields must occur in the declared mapped extras"}
            }
        }
        let a = (parse-mapped $left_raw $mapping.left "left")
        let b = (parse-mapped $right_raw $mapping.right "right")
        candidate-graph $a $b true $identifier $max_gap $pair_cap $time_rule
    }
    $graph | insert sources {
        left: (source-identity $left_raw)
        right: (source-identity $right_raw)
        schema: (if $schema_raw == null { null } else { source-identity $schema_raw })
    }
}


# The native operation is the authority; receipts bind its exact output,
# explicit rule/caps, captured source bytes, runtime and relevant implementation.
# Do not parse a supplied receipt to choose inputs, rules or an operation.
def graph-fingerprints [operation: string]: nothing -> record {
    let files = ["siftmark.nu" "modules/core.nu" "modules/ingest.nu" "modules/candidates.nu"]
    let paths = if $operation in ["assignment" "assignment-coverage"] { $files | append "modules/assignment.nu" } else { $files }
    $paths | reduce -f {} {|relative, acc|
        let source = ([$ROOT $relative] | path join)
        $acc | insert $relative (raw-text $source "implementation" | hash sha256)
    }
}

def graph-operation [operation: string, left: path, right: path, schema: any, identifier: string, max_gap: int, pair_cap: int, state_cap: int, time_rule: any, receipt: bool, verify_receipt: any, expected_sha256: any]: nothing -> record {
    if $receipt and $verify_receipt != null {
        error make {msg: "receipt and verify-receipt are mutually exclusive"}
    }
    if $expected_sha256 != null {
        if $verify_receipt == null or not ($expected_sha256 =~ '^[0-9a-f]{64}$') {
            error make {msg: "expected-sha256 requires verify-receipt and 64 lowercase hex digits"}
        }
    }
    let bind = ($receipt or $verify_receipt != null)
    let before = if $bind { graph-fingerprints $operation } else { {} }
    let graph = (candidate-command $left $right $schema $identifier $max_gap $pair_cap $time_rule)
    let result = if $operation == "assignment" { solve-graph $graph $state_cap } else if $operation == "assignment-coverage" { solve-coverage $graph $state_cap } else { $graph }
    if not $bind { return {encoded: ($result | to json --raw), sealed: null} }
    if (graph-fingerprints $operation) != $before {
        error make {msg: "implementation changed during graph operation"}
    }
    let payload = {
        format: (if $operation == "assignment" { "siftmark-assignment-receipt-v1" } else if $operation == "assignment-coverage" { "siftmark-assignment-coverage-receipt-v1" } else { "siftmark-candidate-graph-receipt-v1" })
        operation: $operation
        runtime: (version | get version)
        implementation: $before
        result: $result
    }
    let sha = ($payload | to json --raw | hash sha256)
    let sealed = ($payload | insert receipt_sha256 $sha)
    let encoded = ($sealed | to json --raw)
    if $verify_receipt == null { return {encoded: $encoded, sealed: $sealed} }
    let supplied = (raw-text $verify_receipt "graph receipt")
    if $expected_sha256 != null and $expected_sha256 != $sha {
        error make {msg: "graph receipt differs from independently supplied digest"}
    }
    if $supplied != $encoded and $supplied != ($encoded + "\n") {
        error make {msg: "graph receipt differs from exact native replay"}
    }
    {encoded: ({verified: true, operation: $operation, receipt_sha256: $sha} | to json --raw), sealed: $sealed}
}

def "main candidates" [left: path, right: path, --schema: path, --identifier: string = "exact", --max-gap: int = 0, --pair-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --receipt, --verify-receipt: path, --expected-sha256: string] {
    try {
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        (graph-operation "candidates" $left $right $schema $identifier $max_gap $pair_cap 0 $time_rule $receipt $verify_receipt $expected_sha256).encoded
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
}

def "main assignment" [left: path, right: path, --schema: path, --identifier: string = "exact", --max-gap: int = 0, --pair-cap: int = 100000, --state-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --receipt, --verify-receipt: path, --expected-sha256: string] {
    try {
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        (graph-operation "assignment" $left $right $schema $identifier $max_gap $pair_cap $state_cap $time_rule $receipt $verify_receipt $expected_sha256).encoded
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
}

def "main assignment-coverage" [left: path, right: path, --schema: path, --identifier: string = "exact", --max-gap: int = 0, --pair-cap: int = 100000, --state-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --receipt, --verify-receipt: path, --expected-sha256: string] {
    try {
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        (graph-operation "assignment-coverage" $left $right $schema $identifier $max_gap $pair_cap $state_cap $time_rule $receipt $verify_receipt $expected_sha256).encoded
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
}


def assignment-policy-fingerprints []: nothing -> record {
    let policy_path = ([$ROOT "modules/policy.nu"] | path join)
    graph-fingerprints "assignment-coverage" | insert "modules/policy.nu" (raw-text $policy_path "assignment policy implementation" | hash sha256)
}

# The input rules, policy, candidate graph and captured source bytes are
# always supplied by the caller, never taken from an untrusted receipt.
def assignment-review-command [left: path, right: path, schema: any, identifier: string, max_gap: int, pair_cap: int, state_cap: int, time_rule: any, policy_path: path, receipt: bool, verify_receipt: any, expected_sha256: any]: nothing -> record {
    if $receipt and $verify_receipt != null {
        error make {msg: "receipt and verify-receipt are mutually exclusive"}
    }
    if $expected_sha256 != null {
        if $verify_receipt == null or not ($expected_sha256 =~ '^[0-9a-f]{64}$') {
            error make {msg: "expected-sha256 requires verify-receipt and 64 lowercase hex digits"}
        }
    }
    let bind = ($receipt or $verify_receipt != null)
    let before = if $bind { assignment-policy-fingerprints } else { {} }
    let raw = (raw-text $policy_path "assignment policy")
    let policy = (parse-assignment-policy $raw)
    let graph = (candidate-command $left $right $schema $identifier $max_gap $pair_cap $time_rule)
    let coverage = (solve-coverage $graph $state_cap)
    let decision = (evaluate-assignment-policy $coverage $policy)
    let result = {format: "siftmark-assignment-review-v1" policy_source: (source-identity $raw)
        coverage: $coverage decision: $decision}
    let denied = (not $decision.passed)
    if not $bind { return {encoded: ($result | to json --raw), denied: $denied} }
    if (assignment-policy-fingerprints) != $before {
        error make {msg: "implementation changed during assignment review"}
    }
    let payload = {format: "siftmark-assignment-review-receipt-v1" operation: "assignment-review"
        runtime: (version | get version) implementation: $before result: $result}
    let sha = ($payload | to json --raw | hash sha256)
    let sealed = ($payload | insert receipt_sha256 $sha)
    let encoded = ($sealed | to json --raw)
    if $verify_receipt == null { return {encoded: $encoded, denied: $denied} }
    let supplied = (raw-text $verify_receipt "assignment review receipt")
    if $expected_sha256 != null and $expected_sha256 != $sha {
        error make {msg: "assignment review receipt differs from independently supplied digest"}
    }
    if $supplied != $encoded and $supplied != ($encoded + "\n") {
        error make {msg: "assignment review receipt differs from exact native replay"}
    }
    {encoded: ({verified: true operation: "assignment-review" receipt_sha256: $sha policy_passed: $decision.passed} | to json --raw), denied: $denied}
}

def "main assignment-review" [left: path, right: path, --policy: path, --schema: path, --identifier: string = "exact", --max-gap: int = 0, --pair-cap: int = 100000, --state-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --receipt, --verify-receipt: path, --expected-sha256: string] {
    let result = try {
        if $policy == null { error make {msg: "assignment-review requires an explicit policy"} }
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        assignment-review-command $left $right $schema $identifier $max_gap $pair_cap $state_cap $time_rule $policy $receipt $verify_receipt $expected_sha256
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    if $result.denied {
        print $result.encoded
        exit 3
    }
    $result.encoded
}

# Compare independently replayed assignments against identical captured inputs.
# Only explicit rule changes are allowed; neither supplied receipt chooses the
# parameters, and no unverified witness is used even when its hash is valid.
def assignment-delta [before: list, after: list]: nothing -> record {
    let old = if ($before | is-empty) { {} } else { $before | group-by {|edge| $"($edge.left_position):($edge.right_position)"} }
    let new = if ($after | is-empty) { {} } else { $after | group-by {|edge| $"($edge.left_position):($edge.right_position)"} }
    {
        removed: ($before | where {|edge|
            let key = $"($edge.left_position):($edge.right_position)"
            (try { $new | get $key | is-empty } catch { true })
        })
        added: ($after | where {|edge|
            let key = $"($edge.left_position):($edge.right_position)"
            (try { $old | get $key | is-empty } catch { true })
        })
    }
}

def assignment-snapshot [sealed: record]: nothing -> record {
    let result = $sealed.result
    {
        receipt_sha256: $sealed.receipt_sha256
        rule: $result.graph.rule
        state_cap: $result.state_cap
        objective: $result.objective
        unique: $result.unique
        optimum_count: $result.optimum_count
        optimum_count_factors: $result.optimum_count_factors
        component_count: $result.component_count
        examined_attempts: $result.examined_attempts
    }
}

def "main assignment-compare" [left: path, right: path, baseline: path, candidate: path, --schema: path, --baseline-identifier: string = "exact", --candidate-identifier: string = "exact", --baseline-max-gap: int = 0, --candidate-max-gap: int = 0, --pair-cap: int = 100000, --state-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --baseline-sha256: string, --candidate-sha256: string] {
    try {
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        let before = (graph-operation "assignment" $left $right $schema $baseline_identifier $baseline_max_gap $pair_cap $state_cap $time_rule false $baseline $baseline_sha256).sealed
        let after = (graph-operation "assignment" $left $right $schema $candidate_identifier $candidate_max_gap $pair_cap $state_cap $time_rule false $candidate $candidate_sha256).sealed
        if $before.result.graph.sources != $after.result.graph.sources or $before.implementation != $after.implementation or $before.runtime != $after.runtime {
            error make {msg: "assignment comparison requires identical captured sources and implementation"}
        }
        {
            format: "siftmark-assignment-scenario-v1"
            sources: $before.result.graph.sources
            baseline: (assignment-snapshot $before)
            candidate: (assignment-snapshot $after)
            edge_changes: (assignment-delta $before.result.graph.edges $after.result.graph.edges)
            forced_changes: (assignment-delta $before.result.forced_pairs $after.result.forced_pairs)
            possible_changes: (assignment-delta $before.result.possible_pairs $after.result.possible_pairs)
        } | to json --raw
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
}

# Seal the native graph evaluator AND the change-specific evidence algorithm.
def change-fingerprints []: nothing -> record {
    let path = ([$ROOT "modules/change.nu"] | path join)
    graph-fingerprints "assignment" | insert "modules/change.nu" (raw-text $path "change implementation" | hash sha256)
}

# Analyze distinct captures only after both are replayed against explicit inputs.
def "main assignment-change" [previous_left: path, previous_right: path, previous_receipt: path, current_left: path, current_right: path, current_receipt: path, --schema: path, --left-key: string, --right-key: string, --identifier: string = "exact", --max-gap: int = 0, --pair-cap: int = 100000, --state-cap: int = 100000, --left-time-field: string, --right-time-field: string, --max-time-gap: int, --previous-sha256: string, --current-sha256: string, --receipt, --verify-receipt: path, --expected-sha256: string] {
    try {
        if $receipt and $verify_receipt != null {
            error make {msg: "receipt and verify-receipt are mutually exclusive"}
        }
        if $expected_sha256 != null {
            if $verify_receipt == null or not ($expected_sha256 =~ '^[0-9a-f]{64}$') {
                error make {msg: "expected-sha256 requires verify-receipt and 64 lowercase hex digits"}
            }
        }
        let bind = ($receipt or $verify_receipt != null)
        let implementation = if $bind { change-fingerprints } else { {} }
        if $schema == null or $left_key == null or $right_key == null {
            error make {msg: "assignment-change requires schema and both declared stable keys"}
        }
        let time_rule = (time-policy $left_time_field $right_time_field $max_time_gap)
        let before = (graph-operation "assignment" $previous_left $previous_right $schema $identifier $max_gap $pair_cap $state_cap $time_rule false $previous_receipt $previous_sha256).sealed
        let after = (graph-operation "assignment" $current_left $current_right $schema $identifier $max_gap $pair_cap $state_cap $time_rule false $current_receipt $current_sha256).sealed
        let schema_raw = (raw-text $schema "schema")
        if $before.result.graph.sources.schema != (source-identity $schema_raw) or $after.result.graph.sources.schema != (source-identity $schema_raw) or $before.implementation != $after.implementation or $before.runtime != $after.runtime {
            error make {msg: "assignment-change requires identical captured schema and implementation"}
        }
        let mapping = (parse-schema $schema_raw)
        if not ($left_key in $mapping.left.extra) or not ($right_key in $mapping.right.extra) {
            error make {msg: "stable identity fields must be declared mapped extras"}
        }
        let evidence = (assignment-change $before.result $after.result $left_key $right_key)
        let report = {
            format: "siftmark-assignment-change-v1"
            previous: (assignment-snapshot $before)
            current: (assignment-snapshot $after)
            identity_fields: {left: $left_key, right: $right_key}
            previous_sources: $before.result.graph.sources
            current_sources: $after.result.graph.sources
            evidence: $evidence
        }
        if not $bind {
            $report | to json --raw
        } else {
            if (change-fingerprints) != $implementation {
                error make {msg: "change implementation changed during analysis"}
            }
            let payload = ($report | update format "siftmark-assignment-change-receipt-v1" | insert runtime (version | get version) | insert implementation $implementation)
            let digest = ($payload | to json --raw | hash sha256)
            let encoded = ($payload | insert receipt_sha256 $digest | to json --raw)
            if $verify_receipt == null {
                $encoded
            } else {
                let supplied = (raw-text $verify_receipt "change receipt")
                if $expected_sha256 != null and $expected_sha256 != $digest {
                    error make {msg: "change receipt differs from independently supplied digest"}
                }
                if $supplied != $encoded and $supplied != ($encoded + "\n") {
                    error make {msg: "change receipt differs from exact native replay"}
                }
                {verified: true, operation: "assignment-change", receipt_sha256: $digest} | to json --raw
            }
        }
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
}

# Compare two fully replayed snapshots using the exact currency-qualified key.
# The original lineage is part of evidence, even when the status is unchanged.
def compare-snapshots [previous: record, current: record]: nothing -> record {
    if $previous.implementation != $current.implementation or $previous.mode != $current.mode or $previous.sources.schema != $current.sources.schema or ($previous.sources.policy? != $current.sources.policy?) {
        error make {msg: "comparison requires identical evaluator, mode, schema and policy"}
    }
    let old = ($previous.report | each {|row| {id: $row.id, currency: $row.currency, side: "previous", evidence: $row}})
    let new = ($current.report | each {|row| {id: $row.id, currency: $row.currency, side: "current", evidence: $row}})
    let tagged = ($old | append $new)
    let groups = if ($tagged | is-empty) { [] } else { $tagged | group-by id currency --to-table }
    let all = ($groups | each {|group|
        let a = ($group.items | where side == "previous")
        let b = ($group.items | where side == "current")
        let before = if ($a | is-empty) { null } else { $a.0.evidence }
        let after = if ($b | is-empty) { null } else { $b.0.evidence }
        let kind = if $before == null { "added" } else if $after == null { "removed" } else if $before == $after { "unchanged" } else { "changed" }
        {id: $group.id, currency: $group.currency, change: $kind, previous: $before, current: $after}
    })
    let changes = ($all | where change != "unchanged" | sort-by id currency)
    {
        format: "siftmark-comparison-v1"
        previous_sha256: $previous.receipt_sha256
        current_sha256: $current.receipt_sha256
        previous_policy_passed: ($previous.policy?.passed?)
        current_policy_passed: ($current.policy?.passed?)
        unchanged_count: (($all | length) - ($changes | length))
        changes: $changes
    }
}

# Both receipts must match exact native full replays before any comparison is
# emitted. A denied policy is valid evidence, not a malformed receipt.
def "main compare" [previous_left: path, previous_right: path, previous_receipt: path, current_left: path, current_right: path, current_receipt: path, --schema: path, --grouped, --policy: path, --previous-sha256: string, --current-sha256: string] {
    let result = try {
        let before = (reconcile-command $previous_left $previous_right $schema $grouped false $previous_receipt $previous_sha256 $policy)
        let after = (reconcile-command $current_left $current_right $schema $grouped false $current_receipt $current_sha256 $policy)
        let report = (compare-snapshots $before.sealed $after.sealed)
        {encoded: ($report | to json --raw), denied: ($before.denied or $after.denied)}
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    if $result.denied {
        print $result.encoded
        exit 3
    }
    $result.encoded
}

# Counts are dimensional (rows versus currency-qualified groups), not monetary
# aggregates. A duplicate never disappears and currencies are never netted.
def "main summary" [left: path, right: path, --schema: path, --grouped] {
    let result = try {
        let reconciled = (reconcile-command $left $right $schema $grouped false null null null)
        let rows = ($reconciled.encoded | from json --strict)
        summary-for $rows $grouped
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    $result | to json --raw
}

# A targeted review is bound to the entire original receipt before the
# selected group is exposed. Missing and zero-value evidence stay distinct.
def "main explain" [left: path, right: path, --verify-receipt: path, --id: string, --currency: string, --schema: path, --grouped, --expected-sha256: string, --policy: path] {
    let result = try {
        if $verify_receipt == null or $id == null or ($id | str trim | is-empty) or $currency == null or not ($currency =~ '^[A-Z]{3}$') {
            error make {msg: "explain requires a receipt, nonempty id and uppercase currency"}
        }
        let verified = (reconcile-command $left $right $schema $grouped false $verify_receipt $expected_sha256 $policy)
        let selected = ($verified.sealed.report | where {|row| $row.id == $id and $row.currency == $currency})
        let found = not ($selected | is-empty)
        {encoded: ({format: "siftmark-explanation-v1", receipt_sha256: $verified.sealed.receipt_sha256,
                    found: $found, id: $id, currency: $currency,
                    evidence: (if $found { $selected.0 } else { null })} | to json --raw),
         denied: $verified.denied}
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# Review pagination is receipt-bound: changing the inputs cannot silently
# move entries across pages. Severity ordering is explicit, not inferred
# from magnitude or currency; only unresolved exceptions appear.
def "main review" [left: path, right: path, --verify-receipt: path, --schema: path, --grouped, --policy: path, --expected-sha256: string, --currency: string, --status: string, --offset: int = 0, --limit: int = 100] {
    let exceptions = [ambiguous group-mismatch changed left-only right-only]
    let result = try {
        if $verify_receipt == null or $offset < 0 or $limit < 1 or $limit > 1000 {
            error make {msg: "review requires receipt, nonnegative offset, limit 1..1000"}
        }
        if $currency != null and not ($currency =~ '^[A-Z]{3}$') {
            error make {msg: "invalid review currency"}
        }
        if $status != null and not ($status in $exceptions) {
            error make {msg: "review status must be an exception"}
        }
        let verified = (reconcile-command $left $right $schema $grouped false $verify_receipt $expected_sha256 $policy)
        let matches = ($verified.sealed.report | where {|row|
            (($row.status in $exceptions) and ($currency == null or $row.currency == $currency)
            and ($status == null or $row.status == $status))
        })
        let sorted = ($exceptions | each {|kind| $matches | where {|x| $x.status == $kind} | sort-by id currency} | flatten)
        let total = ($sorted | length)
        if $offset > $total { error make {msg: "review offset exceeds matching group count"} }
        let entries = ($sorted | skip $offset | first $limit)
        let next = $offset + ($entries | length)
        {encoded: ({format: "siftmark-review-v1", receipt_sha256: $verified.sealed.receipt_sha256,
                    total: $total, offset: $offset, next_offset: (if $next < $total { $next } else { null }),
                    entries: $entries} | to json --raw), denied: $verified.denied}
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# Compare two policy decisions only if their complete source identities,
# implementation and actual report agree. Each policy receives an
# independently reproducible receipt digest; this is not policy approval.
def "main policy-diff" [left: path, right: path, --baseline-policy: path, --candidate-policy: path, --schema: path, --grouped] {
    let result = try {
        if $baseline_policy == null or $candidate_policy == null {
            error make {msg: "policy-diff requires baseline and candidate policies"}
        }
        let before = (reconcile-command $left $right $schema $grouped true null null $baseline_policy)
        let after = (reconcile-command $left $right $schema $grouped true null null $candidate_policy)
        let a = ($before.encoded | from json --strict)
        let b = ($after.encoded | from json --strict)
        let sources_a = ($a.sources | reject policy)
        let sources_b = ($b.sources | reject policy)
        if $sources_a != $sources_b or $a.report != $b.report or $a.implementation != $b.implementation or $a.runtime != $b.runtime or $a.mode != $b.mode {
            error make {msg: "policy comparison sources or evaluator changed between replays"}
        }
        let transition = if $a.policy.passed {
            if $b.policy.passed { "still-allowed" } else { "newly-denied" }
        } else {
            if $b.policy.passed { "newly-allowed" } else { "still-denied" }
        }
        let payload = {format: "siftmark-policy-diff-v1", transition: $transition, sources: $sources_a,
                       group_count: ($a.report | length),
                       baseline: {receipt_sha256: $a.receipt_sha256, decision: $a.policy},
                       candidate: {receipt_sha256: $b.receipt_sha256, decision: $b.policy}}
        {encoded: ($payload | to json --raw), denied: $after.denied}
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# The batch manifest is portable relative to its own directory. Expand
# strictly (resolving links), then ensure the actual destination stays inside
# that directory. Never interpret an identifier as a file or a glob.
def batch-path [root: string, input: any, label: string, optional: bool = false]: nothing -> any {
    if $optional and $input == null { return null }
    if ($input | describe) != "string" {
        error make {msg: $"($label) must be a relative path"}
    }
    if ($input | str trim | is-empty) or ($input =~ '^(?:/|~|[A-Za-z]:)') or (".." in ($input | path split)) {
        error make {msg: $"($label) must remain inside the manifest directory"}
    }
    let full = ([$root $input] | path join | path expand --strict)
    let relative = ($full | path relative-to $root)
    if ($relative | is-empty) or ($relative =~ '^\.\.(?:/|$)') {
        error make {msg: $"($label) resolves outside the manifest directory"}
    }
    $full
}

def parse-batch [raw: string, root: string]: nothing -> list {
    if ($raw | into binary | bytes length) > 1048576 {
        error make {msg: "batch manifest exceeds byte budget"}
    }
    let value = ($raw | from json --strict)
    if not (($value | describe) | str starts-with "record") or ($value | columns | sort) != [jobs version] {
        error make {msg: "batch manifest has unexpected fields"}
    }
    if ($value.version | describe) != "int" or $value.version != 1 {
        error make {msg: "unsupported batch manifest version"}
    }
    let records = $value.jobs
    let kind = ($records | describe)
    if not (($kind | str starts-with "list") or ($kind | str starts-with "table")) or ($records | length) > 64 {
        error make {msg: "batch requires up to 64 ordered jobs"}
    }
    if (object-field-count $raw) != (2 + 6 * ($records | length)) {
        error make {msg: "duplicate or nested batch field"}
    }
    let jobs = ($records | each {|job|
        if not (($job | describe) | str starts-with "record") or ($job | columns | sort) != [grouped id left policy right schema] {
            error make {msg: "batch job has unexpected fields"}
        }
        if ($job.id | describe) != "string" or ($job.id | str trim | is-empty) or ($job.id | str length) > 128 {
            error make {msg: "batch job requires a bounded nonempty identifier"}
        }
        if ($job.grouped | describe) != "bool" { error make {msg: "batch grouped flag must be boolean"} }
        {id: $job.id, grouped: $job.grouped,
         left: (batch-path $root $job.left "left"), right: (batch-path $root $job.right "right"),
         schema: (batch-path $root $job.schema "schema" true), policy: (batch-path $root $job.policy "policy" true)}
    })
    if ($jobs | get id | uniq | length) != ($jobs | length) {
        error make {msg: "duplicate batch job identifier"}
    }
    $jobs
}

# A batch binds the raw manifest bytes plus every independently sealed job.
# Policy denial is evidence, not malformed input. A malformed job suppresses
# the whole response. Reused resolved source paths must agree across jobs.
def batch-reconcile [manifest: path]: nothing -> record {
    let location = ($manifest | path expand --strict)
    let root = ($location | path dirname)
    let manifest_raw = (raw-text $location "batch manifest")
    let jobs = (parse-batch $manifest_raw $root)
    let implementation = (fingerprints true)
    mut results = []
    mut observations = []
    for job in $jobs {
        let result = (reconcile-command $job.left $job.right $job.schema $job.grouped true null null $job.policy)
        let sealed = ($result.encoded | from json --strict)
        for side in [left right schema policy] {
            let source = ($job | get $side)
            if $source != null {
                let identity = ($sealed.sources | get $side)
                $observations = ($observations | append {path: $source, identity: $identity})
            }
        }
        $results = ($results | append {id: $job.id, receipt: $sealed, denied: $result.denied})
    }
    if not ($observations | is-empty) {
        for group in ($observations | group-by path --to-table) {
            if ($group.items | get identity | uniq | length) != 1 {
                error make {msg: "source changed between batch jobs"}
            }
        }
    }
    if (fingerprints true) != $implementation {
        error make {msg: "implementation changed during batch"}
    }
    let denied = ($results | where denied == true | get id)
    let payload = {format: "siftmark-batch-v1", manifest: (source-identity $manifest_raw),
                   implementation: $implementation, passed: ($denied | is-empty),
                   denied_ids: $denied, jobs: ($results | reject denied)}
    $payload | insert batch_sha256 ($payload | to json --raw | hash sha256)
}

# Reuse the exact same complete native replay and out-of-band digest gate
# for batch verification and all derived portfolio audit views.
def verified-batch [manifest: path, receipt: any, expected: any]: nothing -> record {
    if $receipt == null or ($expected != null and not ($expected =~ '^[0-9a-f]{64}$')) {
        error make {msg: "batch verification requires a receipt and optional lowercase SHA-256"}
    }
    let sealed = (batch-reconcile $manifest)
    let encoded = ($sealed | to json --raw)
    let supplied = (raw-text $receipt "batch receipt")
    if $expected != null and $expected != $sealed.batch_sha256 {
        error make {msg: "batch receipt differs from independently supplied digest"}
    }
    if $supplied != $encoded and $supplied != ($encoded + "\n") {
        error make {msg: "batch receipt differs from exact native replay"}
    }
    $sealed
}

def "main batch" [manifest: path, --verify-batch: path, --expected-sha256: string] {
    let result = try {
        if $expected_sha256 != null and $verify_batch == null {
            error make {msg: "expected-sha256 requires verify-batch and a lowercase SHA-256"}
        }
        if $verify_batch != null {
            let sealed = (verified-batch $manifest $verify_batch $expected_sha256)
            {encoded: ({verified: true, batch_sha256: $sealed.batch_sha256,
                        job_count: ($sealed.jobs | length), passed: $sealed.passed,
                        denied_ids: $sealed.denied_ids} | to json --raw), denied: (not $sealed.passed)}
        } else {
            let sealed = (batch-reconcile $manifest)
            {encoded: ($sealed | to json --raw), denied: (not $sealed.passed)}
        }
    } catch {|error|
        print --stderr $error.msg
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# A portfolio review is a view over full native batch evidence. The same ID
# and currency in two jobs remain distinct; global ordering is explicit.
# Narrowing the view cannot suppress a verified denial in an excluded job.
def "main batch-review" [manifest: path, --verify-batch: path, --expected-sha256: string, --job-id: string, --currency: string, --status: string, --offset: int = 0, --limit: int = 100] {
    let exceptions = [ambiguous group-mismatch changed left-only right-only]
    let result = try {
        if $verify_batch == null or $offset < 0 or $limit < 1 or $limit > 1000 {
            error make {msg: "batch-review requires receipt, nonnegative offset, limit 1..1000"}
        }
        if $currency != null and not ($currency =~ '^[A-Z]{3}$') {
            error make {msg: "invalid batch review currency"}
        }
        if $status != null and not ($status in $exceptions) {
            error make {msg: "batch review status must be an exception"}
        }
        let sealed = (verified-batch $manifest $verify_batch $expected_sha256)
        if $job_id != null and not ($job_id in ($sealed.jobs | get id)) {
            error make {msg: "unknown batch job identifier"}
        }
        mut sorted = []
        for kind in $exceptions {
            if $status != null and $status != $kind { continue }
            for job in $sealed.jobs {
                if $job_id != null and $job.id != $job_id { continue }
                let policy_passed = if ("policy" in ($job.receipt | columns)) { $job.receipt.policy.passed } else { null }
                let rows = ($job.receipt.report | where {|row|
                    $row.status == $kind and ($currency == null or $row.currency == $currency)
                } | sort-by id currency)
                let entries = ($rows | each {|row|
                    {job_id: $job.id, receipt_sha256: $job.receipt.receipt_sha256,
                     policy_passed: $policy_passed, evidence: $row}
                })
                $sorted = ($sorted | append $entries)
            }
        }
        let total = ($sorted | length)
        if $offset > $total { error make {msg: "batch review offset exceeds matching group count"} }
        let entries = ($sorted | skip $offset | first $limit)
        let next = $offset + ($entries | length)
        {encoded: ({format: "siftmark-batch-review-v1", batch_sha256: $sealed.batch_sha256,
                    passed: $sealed.passed, denied_ids: $sealed.denied_ids, total: $total,
                    offset: $offset, next_offset: (if $next < $total { $next } else { null }), entries: $entries} | to json --raw),
         denied: (not $sealed.passed)}
    } catch {|error|
        print --stderr ($error.rendered? | default $error.msg)
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# A compact batch audit reveals counts and policy outcomes, not original
# row contents. Identical business keys across jobs remain separate evidence.
def "main batch-summary" [manifest: path, --verify-batch: path, --expected-sha256: string] {
    let result = try {
        let sealed = (verified-batch $manifest $verify_batch $expected_sha256)
        {encoded: (batch-summary-for $sealed | to json --raw),
         denied: (not $sealed.passed)}
    } catch {|error|
        print --stderr ($error.rendered? | default $error.msg)
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# Select one exact job-qualified group after replaying all original evidence.
# A missing group is explicit; a nonexistent job or invalid input is not.
def "main batch-explain" [manifest: path, --verify-batch: path, --expected-sha256: string, --job-id: string, --id: string, --currency: string] {
    let result = try {
        if $job_id == null or ($job_id | str trim | is-empty) or $id == null or ($id | str trim | is-empty) or $currency == null or not ($currency =~ '^[A-Z]{3}$') {
            error make {msg: "batch-explain requires job id, group id and uppercase currency"}
        }
        let sealed = (verified-batch $manifest $verify_batch $expected_sha256)
        let jobs = ($sealed.jobs | where {|job| $job.id == $job_id})
        if ($jobs | is-empty) { error make {msg: "unknown batch job identifier"} }
        let job = $jobs.0
        let rows = ($job.receipt.report | where {|row| $row.id == $id and $row.currency == $currency})
        let found = not ($rows | is-empty)
        let policy_passed = if ("policy" in ($job.receipt | columns)) { $job.receipt.policy.passed } else { null }
        {encoded: ({format: "siftmark-batch-explanation-v1", batch_sha256: $sealed.batch_sha256,
                    passed: $sealed.passed, denied_ids: $sealed.denied_ids,
                    job_id: $job_id, job_receipt_sha256: $job.receipt.receipt_sha256,
                    policy_passed: $policy_passed, id: $id, currency: $currency,
                    found: $found, evidence: (if $found { $rows.0 } else { null })} | to json --raw),
         denied: (not $sealed.passed)}
    } catch {|error|
        print --stderr ($error.rendered? | default $error.msg)
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}

# Compare two independently replayed batches by literal job ID. Existing
# jobs must use comparable evaluator, mode, schema and policy identities.
def "main batch-compare" [previous_manifest: path, previous_receipt: path, current_manifest: path, current_receipt: path, --previous-sha256: string, --current-sha256: string] {
    let result = try {
        let previous = (verified-batch $previous_manifest $previous_receipt $previous_sha256)
        let current = (verified-batch $current_manifest $current_receipt $current_sha256)
        let job_ids = ($previous.jobs | get id | append ($current.jobs | get id) | uniq | sort)
        let rows = ($job_ids | each {|id|
            let old = ($previous.jobs | where {|j| $j.id == $id})
            let new = ($current.jobs | where {|j| $j.id == $id})
            if ($old | is-empty) {
                {job_id: $id, change: "added", previous_sha256: null,
                 current_sha256: $new.0.receipt.receipt_sha256, comparison: null}
            } else if ($new | is-empty) {
                {job_id: $id, change: "removed", previous_sha256: $old.0.receipt.receipt_sha256,
                 current_sha256: null, comparison: null}
            } else {
                let before = $old.0.receipt
                let after = $new.0.receipt
                let comparison = (compare-snapshots $before $after)
                {job_id: $id, change: (if $before.receipt_sha256 == $after.receipt_sha256 { "unchanged" } else { "changed" }),
                 previous_sha256: $before.receipt_sha256,
                 current_sha256: $after.receipt_sha256, comparison: $comparison}
            }
        })
        {encoded: ({format: "siftmark-batch-comparison-v1", previous_batch_sha256: $previous.batch_sha256,
                    current_batch_sha256: $current.batch_sha256,
                    previous_passed: $previous.passed, current_passed: $current.passed,
                    previous_denied_ids: $previous.denied_ids, current_denied_ids: $current.denied_ids,
                    jobs: $rows} | to json --raw),
         denied: (not ($previous.passed and $current.passed))}
    } catch {|error|
        print --stderr ($error.rendered? | default $error.msg)
        exit 2
    }
    print $result.encoded
    if $result.denied { exit 3 }
}
