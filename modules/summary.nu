# Pure, row-free report projections over the already reconciled native data.
# These functions do not reopen inputs or establish receipt validity.
const STATUSES = [ambiguous changed group-balanced group-mismatch left-only matched right-only]

def status-counts [rows: list]: nothing -> record {
    $STATUSES | reduce -f {} {|status, acc|
        $acc | insert $status ($rows | where {|r| $r.status == $status} | length)
    }
}

def add-status-counts [items: list]: nothing -> record {
    $STATUSES | reduce -f {} {|kind, acc|
        $acc | insert $kind ($items | reduce -f 0 {|j, n| $n + ($j.status_counts | get $kind)})
    }
}

def row-count [rows: list, side: string]: nothing -> int {
    $rows | reduce -f 0 {|row, total| $total + ($row | get $side | length)}
}

def currency-counts [rows: list]: nothing -> list {
    if ($rows | is-empty) { return [] }
    $rows | group-by currency --to-table | sort-by currency | each {|g|
        {currency: $g.currency, groups: ($g.items | length),
         left_rows: (row-count $g.items "left"), right_rows: (row-count $g.items "right"),
         status_counts: (status-counts $g.items)}
    }
}

export def summary-for [rows: list, grouped: bool]: nothing -> record {
    {format: "siftmark-summary-v1", mode: (if $grouped { "grouped" } else { "strict" }),
     source_rows: {left: (row-count $rows "left"), right: (row-count $rows "right")},
     group_count: ($rows | length), status_counts: (status-counts $rows),
     currencies: (currency-counts $rows)}
}

# Sum only integer observation counts across jobs; monetary amounts and row
# lineage remain outside the compact batch report. Job order is unchanged.
export def batch-summary-for [sealed: record]: nothing -> record {
    mut jobs = []
    mut job_currencies = []
    for job in $sealed.jobs {
        let rows = $job.receipt.report
        let per_job = (currency-counts $rows)
        $job_currencies = ($job_currencies | append $per_job)
        let policy_passed = if ("policy" in ($job.receipt | columns)) { $job.receipt.policy.passed } else { null }
        $jobs = ($jobs | append {
            id: $job.id, receipt_sha256: $job.receipt.receipt_sha256,
            policy_passed: $policy_passed, group_count: ($rows | length),
            source_rows: {left: (row-count $rows "left"), right: (row-count $rows "right")},
            status_counts: (status-counts $rows)
        })
    }
    let summaries = $jobs
    let currencies = if ($job_currencies | is-empty) { [] } else {
        $job_currencies | group-by currency --to-table | sort-by currency | each {|g|
            let entries = $g.items
            {currency: $g.currency, groups: ($entries | reduce -f 0 {|j,n| $n + $j.groups}),
             left_rows: ($entries | reduce -f 0 {|j,n| $n + $j.left_rows}),
             right_rows: ($entries | reduce -f 0 {|j,n| $n + $j.right_rows}),
             status_counts: (add-status-counts $entries)}
        }
    }
    {format: "siftmark-batch-summary-v1", batch_sha256: $sealed.batch_sha256,
     passed: $sealed.passed, denied_ids: $sealed.denied_ids,
     job_count: ($summaries | length), group_count: ($summaries | reduce -f 0 {|j, n| $n + $j.group_count}),
     source_rows: {left: ($summaries | reduce -f 0 {|j, n| $n + $j.source_rows.left}),
                   right: ($summaries | reduce -f 0 {|j, n| $n + $j.source_rows.right})},
     status_counts: (add-status-counts $summaries), currencies: $currencies, jobs: $summaries}
}
