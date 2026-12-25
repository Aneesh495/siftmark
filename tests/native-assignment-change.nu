use ../modules/candidates.nu candidate-graph
use ../modules/assignment.nu solve-graph
use ../modules/change.nu assignment-change

# Independent expected closure is computed by the Python test from raw
# rows and union edges, without reusing the native component algorithm.
def mapped [rows: list]: nothing -> list {
    $rows | each {|row|
        {id: $row.id, currency: $row.currency, amount_minor: $row.amount_minor, source: $row}
    }
}

def capture [rows: list, gap: int]: nothing -> record {
    let left = (mapped ($rows | get 0))
    let right = (mapped ($rows | get 1))
    solve-graph (candidate-graph $left $right true exact $gap 10000) 100000
}

def main [corpus: path] {
    open --raw $corpus | from json | each {|case|
        let old = (capture $case.before $case.gap)
        let new = (capture $case.after $case.gap)
        (assignment-change $old $new stable stable).affected_keys
    } | to json --raw
}
