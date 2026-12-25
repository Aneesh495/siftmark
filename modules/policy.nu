use ingest.nu object-field-count

const STATUSES = [ambiguous changed group-mismatch left-only right-only]

def record-value [value: any]: nothing -> bool {
    ($value | describe) | str starts-with "record"
}

def budget [value: any, label: string]: nothing -> int {
    if ($value | describe) != "int" or $value < 0 {
        error make {msg: $"($label) must be a nonnegative signed 64-bit integer"}
    }
    $value
}

export def parse-policy [raw: string]: nothing -> record {
    let policy = ($raw | from json --strict)
    if not (record-value $policy) {
        error make {msg: "policy must be a JSON object"}
    }
    if ($policy | columns | sort) != [currency_budgets_minor status_budgets version] {
        error make {msg: "policy has unexpected fields"}
    }
    if ($policy.version | describe) != "int" or $policy.version != 1 {
        error make {msg: "unsupported policy version"}
    }
    let statuses = $policy.status_budgets
    let currencies = $policy.currency_budgets_minor
    if not (record-value $statuses) or not (record-value $currencies) {
        error make {msg: "policy budgets must be records"}
    }
    if ($statuses | columns | sort) != $STATUSES {
        error make {msg: "policy must declare every exception status budget exactly once"}
    }
    for name in $STATUSES {
        budget ($statuses | get $name) $"status budget ($name)" | ignore
    }
    for name in ($currencies | columns) {
        if not ($name =~ '^[A-Z]{3}$') {
            error make {msg: $"invalid policy currency ($name)"}
        }
        budget ($currencies | get $name) $"currency budget ($name)" | ignore
    }
    # Root has three keys; both dictionaries contain only exact scalar
    # integer values. Counting structural colons catches duplicate keys.
    if (object-field-count $raw) != (3 + ($STATUSES | length) + ($currencies | columns | length)) {
        error make {msg: "duplicate or nested policy field"}
    }
    $policy
}

def comparable [row: record]: nothing -> bool {
    not ($row.status in [ambiguous left-only right-only])
}

# Strict reconciliation never subtracts the amounts. For policy comparison,
# a mathematically nonrepresentable signed difference necessarily exceeds
# any possible nonnegative signed-64 absolute budget; return null to mark
# that known excess, not to imply an absent group.
def strict-delta [row: record]: nothing -> any {
    let a = $row.left.0.amount_minor
    let b = $row.right.0.amount_minor
    let lower = -9223372036854775808
    let upper = 9223372036854775807
    if ($b > 0 and $a < ($lower + $b)) or ($b < 0 and $a > ($upper + $b)) {
        return null
    }
    $a - $b
}

def currency-summary [currency: string, rows: list, limits: record, grouped: bool]: nothing -> record {
    let measured = ($rows | where {|row| comparable $row })
    let measured_count = ($measured | length)
    let unmeasured_count = (($rows | length) - $measured_count)
    let configured = ($currency in ($limits | columns))
    let summary = {
        currency: $currency
        comparable_groups: $measured_count
        unmeasured_groups: $unmeasured_count
        budget_minor: (if $configured { $limits | get $currency } else { null })
    }
    if not $configured {
        return ($summary | merge {absolute_difference_minor: null, within_budget: null, first_exceeding_id: null})
    }
    if $measured_count == 0 {
        return ($summary | merge {absolute_difference_minor: null, within_budget: null, first_exceeding_id: null})
    }
    let limit = ($limits | get $currency)
    mut remaining = $limit
    for row in $measured {
        let delta = if $grouped { $row.difference_minor } else { strict-delta $row }
        # Compare signed values against the remaining budget before taking
        # an absolute value. MIN cannot be negated; it always exceeds a
        # nonnegative signed-64 limit. No overflow or cross-currency netting.
        if $delta == null or $delta > $remaining or $delta < (0 - $remaining) {
            return ($summary | merge {absolute_difference_minor: null, within_budget: false, first_exceeding_id: $row.id})
        }
        let magnitude = if $delta < 0 { 0 - $delta } else { $delta }
        $remaining = $remaining - $magnitude
    }
    $summary | merge {absolute_difference_minor: ($limit - $remaining), within_budget: true, first_exceeding_id: null}
}

export def evaluate-policy [report: list, policy: record, grouped: bool]: nothing -> record {
    let counts = ($STATUSES | reduce -f {} {|status, acc|
        let n = ($report | where {|r| $r.status == $status } | length)
        $acc | insert $status $n
    })
    let status_violations = ($STATUSES | where {|s| ($counts | get $s) > ($policy.status_budgets | get $s)} | each {|s|
        {code: "status-budget", status: $s, actual: ($counts | get $s), budget: ($policy.status_budgets | get $s)}
    })
    let currencies = if ($report | is-empty) { [] } else {
        $report | group-by currency --to-table | sort-by currency | each {|group|
            currency-summary $group.currency $group.items $policy.currency_budgets_minor $grouped
        }
    }
    let currency_violations = ($currencies | where {|r| $r.budget_minor == null or $r.within_budget == false} | each {|r|
        if $r.budget_minor == null {
            {code: "unconfigured-currency", currency: $r.currency}
        } else {
            {code: "currency-budget", currency: $r.currency, budget_minor: $r.budget_minor, first_exceeding_id: $r.first_exceeding_id}
        }
    })
    let violations = ($status_violations | append $currency_violations)
    {
        version: 1
        passed: ($violations | is-empty)
        status_budgets: $policy.status_budgets
        status_counts: $counts
        currencies: $currencies
        violations: $violations
    }
}


# Assignment review is a separate retrospective diagnostic, not a
# transaction, settlement authorization, or evidence of individual matches.
const ASSIGNMENT_BUDGETS = [max_ambiguous_components max_optional_left max_optional_right max_total_gap_minor max_unmatched_left max_unmatched_right]

export def parse-assignment-policy [raw: string]: nothing -> record {
    let policy = ($raw | from json --strict)
    if not (record-value $policy) {
        error make {msg: "assignment policy must be a JSON object"}
    }
    if ($policy | columns | sort) != [assignment_budgets version] {
        error make {msg: "assignment policy has unexpected fields"}
    }
    if ($policy.version | describe) != "int" or $policy.version != 1 {
        error make {msg: "unsupported assignment policy version"}
    }
    let currencies = $policy.assignment_budgets
    if not (record-value $currencies) { error make {msg: "assignment budgets must be a record"} }
    for name in ($currencies | columns) {
        if not ($name =~ '^[A-Z]{3}$') {
            error make {msg: $"invalid assignment policy currency ($name)"}
        }
        let limits = ($currencies | get $name)
        if not (record-value $limits) { error make {msg: $"assignment budgets for ($name) must be a record"} }
        if ($limits | columns | sort) != $ASSIGNMENT_BUDGETS {
            error make {msg: $"assignment policy must declare every budget for ($name)"}
        }
        for key in $ASSIGNMENT_BUDGETS {
            budget ($limits | get $key) $"assignment budget ($name).($key)" | ignore
        }
    }
    # Root + each currency key + six scalar budget keys. Strict JSON parsing
    # plus structural colon counts disallow duplicated or nested budget keys.
    if (object-field-count $raw) != (2 + (($currencies | columns | length) * (1 + ($ASSIGNMENT_BUDGETS | length)))) {
        error make {msg: "duplicate or nested assignment policy field"}
    }
    $policy
}

# Coverage positions are generated by the exact native solver. Index the
# captured source by position; never infer guaranteed coverage from forced
# edge pairs or choose a witness to classify ambiguous vertices.
def coverage-tags [rows: list, coverage: record, side: string]: nothing -> list {
    [guaranteed possible_not_guaranteed never] | each {|kind|
        ($coverage | get $kind) | each {|position|
            let row = ($rows | get $position)
            if $row.position != $position { error make {msg: "coverage position differs from captured row"} }
            {currency: $row.currency, side: $side, kind: $kind, position: $position}
        }
    } | flatten
}

def component-currency [component: record, left: list, right: list]: nothing -> string {
    let first = ($component.left_positions | first)
    let currency = ($left | get $first).currency
    let left_ok = ($component.left_positions | all {|position|
        let row = ($left | get $position)
        $row.position == $position and $row.currency == $currency
    })
    let right_ok = ($component.right_positions | all {|position|
        let row = ($right | get $position)
        $row.position == $position and $row.currency == $currency
    })
    if not ($left_ok and $right_ok) { error make {msg: "component mixes currencies or positions"} }
    $currency
}

def currency-coverage [tags: list, side: string]: nothing -> record {
    let rows = ($tags | where side == $side)
    {
        count: ($rows | length)
        guaranteed: ($rows | where kind == "guaranteed" | length)
        optional: ($rows | where kind == "possible_not_guaranteed" | length)
        never: ($rows | where kind == "never" | length)
    }
}

def currency-assignment [currency: string, tags: list, components: list, limits: any]: nothing -> record {
    let left = (currency-coverage $tags "left")
    let right = (currency-coverage $tags "right")
    let n = if ($components | is-empty) { 0 } else { $components | each {|component| $component.objective.cardinality} | math sum }
    let hi = if ($components | is-empty) { 0 } else { $components | each {|component| $component.objective.total_gap_billions} | math sum }
    let lo = if ($components | is-empty) { 0 } else { $components | each {|component| $component.objective.total_gap_minor_remainder} | math sum }
    let exact_hi = ($hi + ($lo // 1000000000))
    let exact_lo = ($lo mod 1000000000)
    let counts = {
        max_ambiguous_components: ($components | where optimum_count > 1 | length)
        max_optional_left: $left.optional
        max_optional_right: $right.optional
        max_unmatched_left: ($left.count - $n)
        max_unmatched_right: ($right.count - $n)
    }
    if $n > $left.count or $n > $right.count or $left.guaranteed > $n or $right.guaranteed > $n {
        error make {msg: "assignment coverage disagrees with cardinality"}
    }
    let summary = {
        currency: $currency
        matched_cardinality: $n
        total_gap_billions: $exact_hi
        total_gap_minor_remainder: $exact_lo
        left: ($left | insert unmatched ($left.count - $n))
        right: ($right | insert unmatched ($right.count - $n))
        ambiguous_components: $counts.max_ambiguous_components
        budgets: $limits
    }
    if $limits == null {
        return ($summary | insert violations [{code: "unconfigured-currency" currency: $currency}])
    }
    let violations = ($counts | columns | sort | where {|key| ($counts | get $key) > ($limits | get $key)} | each {|key|
        {code: "count-budget" currency: $currency budget_name: $key actual: ($counts | get $key) budget: ($limits | get $key)}
    })
    # Compare the exact nonnegative two-limb gap against the split integer
    # limit; never reconstruct a sum that can exceed signed-64 or net money
    # across currencies.
    let limit = $limits.max_total_gap_minor
    let limit_hi = ($limit // 1000000000)
    let limit_lo = ($limit mod 1000000000)
    let excess = ($exact_hi > $limit_hi or ($exact_hi == $limit_hi and $exact_lo > $limit_lo))
    let all = if $excess {
        $violations | append {code: "gap-budget" currency: $currency budget_name: "max_total_gap_minor"
            actual_billions: $exact_hi actual_minor_remainder: $exact_lo budget: $limit}
    } else { $violations }
    $summary | insert violations $all
}

export def evaluate-assignment-policy [coverage: record, policy: record]: nothing -> record {
    let assignment = $coverage.assignment
    let graph = $assignment.graph
    let left = $graph.left
    let right = $graph.right
    let tags = ((coverage-tags $left $coverage.left "left") | append (coverage-tags $right $coverage.right "right"))
    if ($tags | length) != (($left | length) + ($right | length)) {
        error make {msg: "coverage does not partition captured rows"}
    }
    let rows = if ($tags | is-empty) { [] } else { $tags | group-by currency --to-table | sort-by currency }
    let components = ($assignment.components | each {|component|
        $component | insert currency (component-currency $component $left $right)
    })
    let grouped = if ($components | is-empty) { {} } else { $components | group-by currency }
    let limits = $policy.assignment_budgets
    let observed = ($rows | each {|row|
        let currency = $row.currency
        let matching = (try { $grouped | get $currency } catch { [] })
        let budget = (try { $limits | get $currency } catch { null })
        currency-assignment $currency $row.items $matching $budget
    })
    let violations = ($observed | each {|item| $item.violations} | flatten)
    {
        format: "siftmark-assignment-policy-v1"
        passed: ($violations | is-empty)
        currencies: $observed
        unused_configured_currencies: (($limits | columns | sort) | where {|name| not ($name in ($rows | each {|r| $r.currency})) })
        violations: $violations
    }
}
