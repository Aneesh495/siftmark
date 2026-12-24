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
