# Direct Nushell coverage of the same pure reporting functions used by the CLI.
use std/assert
use ../modules/core.nu reconcile
use ../modules/summary.nu [summary-for batch-summary-for]

def main [] {
    let empty = (summary-for [] false)
    assert equal $empty.group_count 0
    assert equal $empty.source_rows {left: 0, right: 0}
    assert equal $empty.currencies []
    assert equal ($empty.status_counts | values | math sum) 0

    let left = [{id: "same", currency: "USD", amount_minor: 2}
                {id: "same", currency: "USD", amount_minor: 3}
                {id: "same", currency: "EUR", amount_minor: 7}]
    let right = [{id: "same", currency: "USD", amount_minor: 5}
                 {id: "same", currency: "EUR", amount_minor: 8}
                 {id: "extra", currency: "JPY", amount_minor: 0}]
    let strict = (summary-for (reconcile $left $right) false)
    assert equal $strict.group_count 3
    assert equal $strict.source_rows {left: 3, right: 3}
    assert equal $strict.status_counts.ambiguous 1
    assert equal $strict.status_counts.changed 1
    assert equal $strict.status_counts.right-only 1
    assert equal ($strict.currencies | get currency) [EUR JPY USD]
    assert equal ($strict.currencies | get left_rows | math sum) 3
    assert equal ($strict.currencies | get right_rows | math sum) 3
    assert equal ($strict.currencies | where currency == USD | get 0.status_counts.ambiguous) 1

    let grouped = (summary-for (reconcile $left $right false true) true)
    assert equal $grouped.mode grouped
    assert equal $grouped.status_counts.group-balanced 1
    assert equal $grouped.status_counts.ambiguous 0
    assert equal ($grouped.status_counts | values | math sum) 3
    # Cancellation is representable, despite intermediate magnitudes.
    let huge = [{id: "x", currency: "USD", amount_minor: 9223372036854775807}
                {id: "x", currency: "USD", amount_minor: 1}
                {id: "x", currency: "USD", amount_minor: -1}]
    let one = [{id: "x", currency: "USD", amount_minor: 9223372036854775807}]
    let balanced = (summary-for (reconcile $huge $one false true) true)
    assert equal $balanced.status_counts.group-balanced 1
    assert equal $balanced.source_rows {left: 3, right: 1}

    let blank = (batch-summary-for {batch_sha256: "empty", passed: true, denied_ids: [], jobs: []})
    assert equal $blank.job_count 0
    assert equal $blank.currencies []
    assert equal $blank.source_rows {left: 0, right: 0}

    let first = (reconcile $left $right)
    let second = (reconcile $left $right false true)
    let batch = (batch-summary-for {
        batch_sha256: "fixture", passed: false, denied_ids: ["two"],
        jobs: [
            {id: "one", receipt: {receipt_sha256: "a", report: $first}}
            {id: "two", receipt: {receipt_sha256: "b", report: $second, policy: {passed: false}}}
        ]
    })
    assert equal $batch.job_count 2
    assert equal $batch.group_count 6
    assert equal $batch.source_rows {left: 6, right: 6}
    assert equal $batch.denied_ids ["two"]
    assert equal $batch.passed false
    assert equal ($batch.jobs | get policy_passed) [null false]
    assert equal ($batch.jobs | get id) [one two]
    assert equal ($batch.status_counts | values | math sum) 6
    assert equal ($batch.currencies | get groups | math sum) 6
    assert equal ($batch.currencies | where currency == USD | get 0.groups) 2
    assert (not ("report" in ($batch.jobs | columns)))
    print "6 native summary controls passed"
}
