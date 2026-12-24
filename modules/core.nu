# Validate each record before grouping. Keep the source position, including
# duplicate keys, rather than silently deduplicating invoice records.
export def typed-rows [rows: any, side: string, mapped: bool = false]: nothing -> list {
    let kind = ($rows | describe)
    if not (($kind | str starts-with "list") or ($kind | str starts-with "table")) {
        error make {msg: $"($side) must contain a list of records"}
    }
    let wanted = if $mapped { [amount_minor currency id source] } else { [amount_minor currency id] }
    $rows | enumerate | each {|entry|
        let row = $entry.item
        if not (($row | describe) | str starts-with "record") {
            error make {msg: $"($side) row ($entry.index) is not a record"}
        }
        if ($row | columns | sort) != $wanted {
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
        let typed = {
            id: $row.id
            currency: $row.currency
            position: $entry.index
            amount_minor: $row.amount_minor
        }
        if $mapped { $typed | insert source $row.source } else { $typed }
    }
}

def lineage [members: list, side: string, mapped: bool]: nothing -> list {
    let selected = ($members | where {|row| $row.side == $side})
    if ($selected | is-empty) { return [] }
    $selected | sort-by position | each {|row|
        let item = {position: $row.position, amount_minor: $row.amount_minor}
        if $mapped { $item | insert source $row.source } else { $item }
    }
}

# Add only representable signed integers. The guard expressions themselves
# are in range because each is evaluated only for the corresponding sign.
def checked-add [a: int, b: int, context: string]: nothing -> int {
    let lower = -9223372036854775808
    let upper = 9223372036854775807
    if ($b > 0 and $a > ($upper - $b)) or ($b < 0 and $a < ($lower - $b)) {
        error make {msg: $"($context): total exceeds signed 64-bit minor units"}
    }
    $a + $b
}

def checked-difference [a: int, b: int, context: string]: nothing -> int {
    let lower = -9223372036854775808
    let upper = 9223372036854775807
    # Subtraction must not negate MIN, whose absolute value is unrepresentable.
    if ($b > 0 and $a < ($lower + $b)) or ($b < 0 and $a > ($upper + $b)) {
        error make {msg: $"($context): difference exceeds signed 64-bit minor units"}
    }
    $a - $b
}

# Cancel opposite signs while both are available. No intermediate sum can
# overflow in this phase, and the remaining tail is monotone. This permits
# every representable *final* total irrespective of source row ordering.
# The source lineage itself is never rearranged.
def group-total [members: list, context: string]: nothing -> any {
    if ($members | is-empty) { return null }
    let nonnegative = ($members | get amount_minor | where {|n| $n >= 0})
    let negative = ($members | get amount_minor | where {|n| $n < 0})
    let pcount = ($nonnegative | length)
    let ncount = ($negative | length)
    mut pos = 0
    mut neg = 0
    mut total = 0
    while ($pos < $pcount) or ($neg < $ncount) {
        if ($neg < $ncount) and (($total > 0) or ($pos >= $pcount)) {
            $total = (checked-add $total ($negative | get $neg) $context)
            $neg += 1
        } else {
            $total = (checked-add $total ($nonnegative | get $pos) $context)
            $pos += 1
        }
    }
    $total
}

def group-evidence [l: list, r: list, context: string]: nothing -> record {
    let a = (group-total $l $"($context) left")
    let b = (group-total $r $"($context) right")
    let delta = if $a == null or $b == null { null } else { checked-difference $a $b $context }
    let status = if $a == null {
        "right-only"
    } else if $b == null {
        "left-only"
    } else if ($l | length) > 1 or ($r | length) > 1 {
        if $delta == 0 { "group-balanced" } else { "group-mismatch" }
    } else if $delta == 0 {
        "matched"
    } else {
        "changed"
    }
    {status: $status, left_total_minor: $a, right_total_minor: $b, difference_minor: $delta}
}

# Compare exact currency-qualified identifiers, rejecting ambiguity rather
# than manufacturing a match. Input order determines lineage positions.
export def reconcile [left: any, right: any, mapped: bool = false, grouped: bool = false]: nothing -> list {
    let a = (typed-rows $left "left" $mapped)
    let b = (typed-rows $right "right" $mapped)
    let left_tagged = ($a | each {|row| $row | insert side "left"})
    let right_tagged = ($b | each {|row| $row | insert side "right"})
    let all = ($left_tagged | append $right_tagged)
    if ($all | is-empty) { return [] }
    # One index over all source rows, rather than rescanning both ledgers for
    # every distinct key. Sort only the returned groups and their own lineage.
    let groups = ($all | group-by id currency --to-table)
    $groups | each {|group|
        let members = $group.items
        let l = (lineage $members "left" $mapped)
        let r = (lineage $members "right" $mapped)
        if $grouped {
            let evidence = (group-evidence $l $r $"group ($group.id) / ($group.currency)")
            return ({id: $group.id, currency: $group.currency, left: $l, right: $r} | merge $evidence)
        }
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
        {id: $group.id, currency: $group.currency, status: $status, left: $l, right: $r}
    } | sort-by id currency
}
