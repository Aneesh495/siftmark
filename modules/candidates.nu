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

# The graph is evidence only: it never creates financial adjustments or
# chooses a match. Both full ordered vertex lists survive isolation.
export def candidate-graph [left: any, right: any, mapped: bool, identifier: string, max_gap: int, pair_cap: int]: nothing -> record {
    if not ($identifier in [exact any]) {
        error make {msg: "identifier mode must be exact or any"}
    }
    if $max_gap < 0 or $pair_cap < 1 or $pair_cap > 500000 {
        error make {msg: "candidate tolerance must be nonnegative and pair cap must be 1..500000"}
    }
    let a = (typed-rows $left "left" $mapped)
    let b = (typed-rows $right "right" $mapped)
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
        $l | each {|x|
            $r | each {|y|
                let gap = (distance $x.amount_minor $y.amount_minor)
                if $gap != null and $gap <= $max_gap {
                    {left_position: $x.position, right_position: $y.position, currency: $x.currency,
                     amount_gap_minor: $gap, identical_id: ($x.id == $y.id)}
                } else { null }
            } | compact
        } | flatten
    } | flatten | sort-by left_position right_position)
    let used_left = if ($edges | is-empty) { [] } else { $edges | get left_position | uniq }
    let used_right = if ($edges | is-empty) { [] } else { $edges | get right_position | uniq }
    {
        format: "siftmark-candidate-graph-v1"
        rule: {identifier: $identifier, max_gap_minor: $max_gap, pair_cap: $pair_cap}
        examined_pairs: $examined
        left: $a
        right: $b
        edges: $edges
        isolated_left: ($a | where {|row| not ($row.position in $used_left)} | each {|row| $row.position})
        isolated_right: ($b | where {|row| not ($row.position in $used_right)} | each {|row| $row.position})
    }
}
