# A penalty may exceed the signed-64 input range when multiple gaps are
# added. Store the exact sum as two base-1e9 limbs. The active-vertex bound
# ensures the high limb stays far below the signed-64 limit.
def add-gap [state: record, gap: int]: nothing -> record {
    let base = 1000000000
    let lo = ($state.penalty_minor + ($gap mod $base))
    {
        penalty_billions: ($state.penalty_billions + ($gap // $base) + ($lo // $base))
        penalty_minor: ($lo mod $base)
    }
}

# Enumerate only injective partial matchings, with an explicit work budget.
# All optimal ties are retained within that budget; guessing a winner or
# truncating the frontier would misrepresent the ambiguity.
export def solve-graph [graph: record, state_cap: int]: nothing -> record {
    if $state_cap < 1 or $state_cap > 250000 {
        error make {msg: "assignment state cap must be 1..250000"}
    }
    let edges = $graph.edges
    let left_keys = if ($edges | is-empty) { [] } else { $edges | get left_position | uniq | sort }
    let right_keys = if ($edges | is-empty) { [] } else { $edges | get right_position | uniq | sort }
    if ($left_keys | length) > 24 or ($right_keys | length) > 24 {
        error make {msg: "assignment bound is 24 active vertices per side"}
    }
    mut examined = 0
    mut frontier = [{pairs: [] used_right: [] matched: 0 penalty_billions: 0 penalty_minor: 0}]
    for left in $left_keys {
        let incident = ($edges | where left_position == $left)
        # Charge every skip and candidate attempt (including collisions)
        # before allocating the next frontier. No partial answer on failure.
        $examined += (($frontier | length) * (1 + ($incident | length)))
        if $examined > $state_cap {
            error make {msg: "assignment state cap exceeded before search completed"}
        }
        $frontier = ($frontier | each {|state|
            let available = ($incident | where {|edge| not ($edge.right_position in $state.used_right)})
            let taken = ($available | each {|edge|
                let penalty = (add-gap $state $edge.amount_gap_minor)
                {
                    pairs: ($state.pairs | append $edge)
                    used_right: ($state.used_right | append $edge.right_position)
                    matched: ($state.matched + 1)
                    penalty_billions: $penalty.penalty_billions
                    penalty_minor: $penalty.penalty_minor
                }
            })
            [$state] | append $taken
        } | flatten)
    }
    let cardinality = ($frontier | get matched | math max)
    let maxed = ($frontier | where matched == $cardinality)
    let hi = ($maxed | get penalty_billions | math min)
    let small = ($maxed | where penalty_billions == $hi)
    let lo = ($small | get penalty_minor | math min)
    let optima = ($small | where penalty_minor == $lo)
    let count = ($optima | length)
    let witness = $optima.0.pairs
    let alternative = if $count > 1 { $optima.1.pairs } else { null }
    let forced = ($witness | where {|edge|
        ($optima | where {|state| $edge in $state.pairs} | length) == $count
    })
    let possible = ($optima | each {|state| $state.pairs} | flatten | uniq)
    {
        format: "siftmark-assignment-v1"
        state_cap: $state_cap
        examined_attempts: $examined
        objective: {cardinality: $cardinality, total_gap_billions: $hi, total_gap_minor_remainder: $lo}
        optimum_count: $count
        unique: ($count == 1)
        witness: $witness
        alternative_witness: $alternative
        forced_pairs: $forced
        possible_pairs: (if ($possible | is-empty) { [] } else { $possible | sort-by left_position right_position })
        graph: $graph
    }
}
