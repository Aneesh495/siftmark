use core.nu typed-rows

# A signed difference may be unrepresentable even though each source is valid.
# In that case no nonnegative signed-64 tolerance could admit this pair.
def distance [x: int, y: int]: nothing -> any {
    let high = if $x >= $y { $x } else { $y }
    let low = if $x >= $y { $y } else { $x }
    if $low < 0 {
        if $high > (9223372036854775807 + $low) { return null }
    }
    $high - $low
}

# Binary bounds use only signed comparisons. Saturation at the input
# domain endpoints avoids forming an overflowing x +/- tolerance.
def integer-bound [rows: list, target: int, upper: bool, field: string]: nothing -> int {
    mut lo = 0
    mut hi = ($rows | length)
    while $lo < $hi {
        let mid = ($lo + (($hi - $lo) // 2))
        let value = ($rows | get $mid | get $field)
        if $value < $target or ($upper and $value == $target) {
            $lo = $mid + 1
        } else {
            $hi = $mid
        }
    }
    $lo
}

def integer-window-bounds [sorted: list, amount: int, gap: int, field: string]: nothing -> record {
    let lower = -9223372036854775808
    let upper = 9223372036854775807
    let first = if $amount < ($lower + $gap) { $lower } else { $amount - $gap }
    let last = if $amount > ($upper - $gap) { $upper } else { $amount + $gap }
    let lo = (integer-bound $sorted $first false $field)
    let hi = (integer-bound $sorted $last true $field)
    {lo: $lo hi: $hi}
}

def window-rows [sorted: list, bounds: record]: nothing -> list {
    if $bounds.hi <= $bounds.lo { [] } else { $sorted | skip $bounds.lo | first ($bounds.hi - $bounds.lo) }
}

# A complete cross product lies within the tolerance precisely when
# both opposite endpoint distances do. Indexing it would add work.
def needs-window [l: list, r: list, field: string, gap: int]: nothing -> bool {
    let l_min = ($l | get $field | math min)
    let l_max = ($l | get $field | math max)
    let r_min = ($r | get $field | math min)
    let r_max = ($r | get $field | math max)
    let gap_a = (distance $l_min $r_max)
    let gap_b = (distance $l_max $r_min)
    not ($gap_a != null and $gap_b != null and $gap_a <= $gap and $gap_b <= $gap)
}

# Time is an explicitly declared integer tick field. No locale, timestamp
# format or timezone is inferred. CSV-like canonical strings and JSON signed
# integers are accepted; missing, null, fractional or out-of-range ticks fail.
def time-tick [row: record, field: string, side: string]: nothing -> int {
    if not ($field in ($row.source | columns)) {
        error make {msg: $"($side) row ($row.position) missing declared time field"}
    }
    let raw = ($row.source | get $field)
    if ($raw | describe) == "int" { return $raw }
    if ($raw | describe) != "string" or not ($raw =~ '^-?(0|[1-9][0-9]*)$') {
        error make {msg: $"($side) row ($row.position) time tick must be a canonical integer"}
    }
    try { $raw | into int } catch {
        error make {msg: $"($side) row ($row.position) time tick exceeds signed 64-bit range"}
    }
}

# The graph is evidence only: it never creates financial adjustments or
# chooses a match. Both full ordered vertex lists survive isolation.
export def candidate-graph [left: any, right: any, mapped: bool, identifier: string, max_gap: int, pair_cap: int, time_rule: any = null, --cartesian-reference]: nothing -> record {
    if not ($identifier in [exact any]) {
        error make {msg: "identifier mode must be exact or any"}
    }
    if $max_gap < 0 or $pair_cap < 1 or $pair_cap > 500000 {
        error make {msg: "candidate tolerance must be nonnegative and pair cap must be 1..500000"}
    }
    if $time_rule != null {
        if not $mapped or $time_rule.max_gap_ticks < 0 {
            error make {msg: "time window requires mapped rows and a nonnegative gap"}
        }
    }
    let raw_a = (typed-rows $left "left" $mapped)
    let raw_b = (typed-rows $right "right" $mapped)
    let a = if $time_rule == null { $raw_a } else {
        $raw_a | each {|row| $row | insert time_tick (time-tick $row $time_rule.left_field "left")}
    }
    let b = if $time_rule == null { $raw_b } else {
        $raw_b | each {|row| $row | insert time_tick (time-tick $row $time_rule.right_field "right")}
    }
    # Retain exact grouping keys instead of encoding them into delimiters.
    let tagged_a = ($a | each {|row|
        $row | insert side "left" | insert match_key (if $identifier == "exact" { $row.id } else { "" })
    })
    let tagged_b = ($b | each {|row|
        $row | insert side "right" | insert match_key (if $identifier == "exact" { $row.id } else { "" })
    })
    let tagged = ($tagged_a | append $tagged_b)
    let groups = if ($tagged | is-empty) { [] } else { $tagged | group-by currency match_key --to-table }
    # Cap work before any edges are generated. Nonoverlapping buckets cost
    # zero pair examinations and cannot trigger the pair cap.
    mut examined = 0
    for group in $groups {
        let n = ($group.items | where side == "left" | length)
        let m = ($group.items | where side == "right" | length)
        if $n > 0 and $m > 0 {
            if $n > $pair_cap or $m > $pair_cap {
                error make {msg: "candidate pair cap exceeded before search"}
            }
            $examined += ($n * $m)
            if $examined > $pair_cap {
                error make {msg: "candidate pair cap exceeded before search"}
            }
        }
    }
    let edges = ($groups | each {|group|
        let l = ($group.items | where side == "left")
        let r = ($group.items | where side == "right")
        # Keep the old Cartesian path for small and provably dense buckets.
        # The public examined_pairs and cap deliberately describe the logical
        # identifier/currency search space, not the optimized scan count.
        let use_index = (not $cartesian_reference) and (($l | length) * ($r | length) >= 4096)
        let amount_window = if $use_index { needs-window $l $r amount_minor $max_gap } else { false }
        let time_window = if $use_index and $time_rule != null {
            needs-window $l $r time_tick $time_rule.max_gap_ticks
        } else { false }
        let sorted_amount = if $amount_window { $r | sort-by amount_minor position } else { [] }
        let sorted_time = if $time_window { $r | sort-by time_tick position } else { [] }
        $l | each {|x|
            # Each admitted edge must satisfy both bounds. When both indexes
            # are selective, estimate their exact candidate cardinalities
            # without materializing either slice and visit the smaller one.
            let amount_bounds = if $amount_window {
                integer-window-bounds $sorted_amount $x.amount_minor $max_gap amount_minor
            } else { null }
            let time_bounds = if $time_window {
                integer-window-bounds $sorted_time $x.time_tick $time_rule.max_gap_ticks time_tick
            } else { null }
            let window = if $amount_window and $time_window {
                if ($amount_bounds.hi - $amount_bounds.lo) <= ($time_bounds.hi - $time_bounds.lo) {
                    window-rows $sorted_amount $amount_bounds
                } else { window-rows $sorted_time $time_bounds }
            } else if $amount_window { window-rows $sorted_amount $amount_bounds
            } else if $time_window { window-rows $sorted_time $time_bounds
            } else { $r }
            $window | each {|y|
                let gap = (distance $x.amount_minor $y.amount_minor)
                if $gap != null and $gap <= $max_gap {
                    let edge = {left_position: $x.position, right_position: $y.position, currency: $x.currency,
                                amount_gap_minor: $gap, identical_id: ($x.id == $y.id)}
                    if $time_rule == null {
                        $edge
                    } else {
                        let tick_gap = (distance $x.time_tick $y.time_tick)
                        if $tick_gap != null and $tick_gap <= $time_rule.max_gap_ticks {
                            $edge | insert time_gap_ticks $tick_gap
                        } else { null }
                    }
                } else { null }
            } | compact
        } | flatten
    } | flatten | sort-by left_position right_position)
    let used_left = if ($edges | is-empty) { [] } else { $edges | get left_position | uniq }
    let used_right = if ($edges | is-empty) { [] } else { $edges | get right_position | uniq }
    let base_rule = {identifier: $identifier, max_gap_minor: $max_gap, pair_cap: $pair_cap}
    {
        format: "siftmark-candidate-graph-v1"
        rule: (if $time_rule == null { $base_rule } else { $base_rule | insert time_window $time_rule })
        examined_pairs: $examined
        left: $a
        right: $b
        edges: $edges
        isolated_left: ($a | where {|row| not ($row.position in $used_left)} | each {|row| $row.position})
        isolated_right: ($b | where {|row| not ($row.position in $used_right)} | each {|row| $row.position})
    }
}
