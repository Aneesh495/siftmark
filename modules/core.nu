# Validate each record before grouping. Keep the source position, including
# duplicate keys, rather than silently deduplicating invoice records.
export def typed-rows [rows: any, side: string]: nothing -> list {
    let kind = ($rows | describe)
    if not (($kind | str starts-with "list") or ($kind | str starts-with "table")) {
        error make {msg: $"($side) must contain a list of records"}
    }
    $rows | enumerate | each {|entry|
        let row = $entry.item
        if not (($row | describe) | str starts-with "record") {
            error make {msg: $"($side) row ($entry.index) is not a record"}
        }
        if ($row | columns | sort) != [amount_minor currency id] {
            error make {msg: $"($side) row ($entry.index) has unexpected fields"}
        }
        if ($row.id | describe) != "string" {
            error make {msg: $"($side) row ($entry.index) has non-string id"}
        }
        if ($row.id | str trim | is-empty) {
            error make {msg: $"($side) row ($entry.index) has empty id"}
        }
        if ($row.currency | describe) != "string" {
            error make {msg: $"($side) row ($entry.index) has non-string currency"}
        }
        if not ($row.currency =~ '^[A-Z]{3}$') {
            error make {msg: $"($side) row ($entry.index) has invalid currency token"}
        }
        if ($row.amount_minor | describe) != "int" {
            error make {msg: $"($side) row ($entry.index) has non-integer minor units"}
        }
        {
            id: $row.id
            currency: $row.currency
            position: $entry.index
            amount_minor: $row.amount_minor
        }
    }
}

def lineage [rows: list, key: record]: nothing -> list {
    $rows | where {|row|
        ($row.id == $key.id) and ($row.currency == $key.currency)
    } | each {|row| {position: $row.position, amount_minor: $row.amount_minor}}
}

# Compare exact currency-qualified identifiers, rejecting ambiguity rather
# than manufacturing a match. Input order determines lineage positions.
export def reconcile [left: any, right: any]: nothing -> list {
    let a = (typed-rows $left "left")
    let b = (typed-rows $right "right")
    let all = ($a | append $b)
    if ($all | is-empty) { return [] }
    let keys = ($all | select id currency | uniq | sort-by id currency)
    $keys | each {|key|
        let l = (lineage $a $key)
        let r = (lineage $b $key)
        let status = if (($l | length) > 1) or (($r | length) > 1) {
            "ambiguous"
        } else if ($l | is-empty) {
            "right-only"
        } else if ($r | is-empty) {
            "left-only"
        } else if ($l.0.amount_minor == $r.0.amount_minor) {
            "matched"
        } else {
            "changed"
        }
        {id: $key.id, currency: $key.currency, status: $status, left: $l, right: $r}
    }
}
