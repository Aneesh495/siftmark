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
def solve-component [edges: list, state_cap: int, coverage: bool]: nothing -> record {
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
    let result = {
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
    }
    if not $coverage { return $result }
    # Intersection of covered vertices is not the projection of forced edges.
    let left_possible = if ($possible | is-empty) { [] } else { $possible | get left_position | uniq | sort }
    let right_possible = if ($possible | is-empty) { [] } else { $possible | get right_position | uniq | sort }
    $result | insert coverage {
        left_guaranteed: ($left_possible | where {|v| ($optima | where {|state| $v in ($state.pairs | get left_position)} | length) == $count})
        right_guaranteed: ($right_possible | where {|v| ($optima | where {|state| $v in $state.used_right} | length) == $count})
        left_possible: $left_possible
        right_possible: $right_possible
    }
}

# Index each endpoint once; traverse only incident edges. Each component
# is independently bounded, and every left vertex is discovered once.
def components [edges: list]: nothing -> list {
    if ($edges | is-empty) { return [] }
    let left_index = ($edges | group-by {|edge| $"l($edge.left_position)"})
    let right_index = ($edges | group-by {|edge| $"r($edge.right_position)"})
    let left_keys = ($edges | get left_position | uniq | sort)
    mut seen_left = {}
    mut seen_right = {}
    mut result = []
    for seed in $left_keys {
        let sk = $"l($seed)"
        let visited = (try { $seen_left | get $sk } catch { false })
        if not $visited {
            $seen_left = ($seen_left | insert $sk true)
            mut pending = [$seed]
            mut cursor = 0
            mut rights = []
            mut present = []
            while $cursor < ($pending | length) {
                let left = ($pending | get $cursor)
                $cursor += 1
                let incident = ($left_index | get $"l($left)")
                $present = ($present | append $incident)
                for edge in $incident {
                    let rk = $"r($edge.right_position)"
                    let right_seen = (try { $seen_right | get $rk } catch { false })
                    if not $right_seen {
                        $seen_right = ($seen_right | insert $rk true)
                        $rights = ($rights | append $edge.right_position)
                        if ($rights | length) > 24 {
                            error make {msg: "assignment bound is 24 active vertices per side in each connected component"}
                        }
                        for neighbor in ($right_index | get $rk) {
                            let lk = $"l($neighbor.left_position)"
                            let left_seen = (try { $seen_left | get $lk } catch { false })
                            if not $left_seen {
                                $seen_left = ($seen_left | insert $lk true)
                                $pending = ($pending | append $neighbor.left_position)
                                if ($pending | length) > 24 {
                                    error make {msg: "assignment bound is 24 active vertices per side in each connected component"}
                                }
                            }
                        }
                    }
                }
            }
            $result = ($result | append {
                left_positions: ($pending | sort)
                right_positions: ($rights | sort)
                edges: ($present | sort-by left_position right_position)
            })
        }
    }
    $result
}

def sorted-pairs [pairs: list]: nothing -> list {
    if ($pairs | is-empty) { [] } else { $pairs | sort-by left_position right_position }
}

# Connected star ambiguity has a closed form. Preserve the original
# enumerator's logical attempt charge and deterministic witness order.
# When the left side is the center, the enumerator visits right endpoints
# in increasing order. When the right side is the center, later left
# endpoints occur first because each skip precedes the taken branch.
def solve-star-component [component: record, state_cap: int, coverage: bool]: nothing -> record {
    let edges = $component.edges
    let count = ($edges | length)
    let left_center = (($component.left_positions | length) == 1)
    let attempted = if $left_center { $count + 1 } else { $count * ($count + 1) }
    if $attempted > $state_cap {
        error make {msg: "assignment state cap exceeded before search completed"}
    }
    let gap = ($edges | get amount_gap_minor | math min)
    let possible = ($edges | where amount_gap_minor == $gap)
    let optima = if $left_center { $possible } else { $possible | reverse }
    let n = ($optima | length)
    let witness = [$optima.0]
    let result = {
        format: "siftmark-assignment-v1"
        state_cap: $state_cap
        examined_attempts: $attempted
        objective: {cardinality: 1 total_gap_billions: ($gap // 1000000000) total_gap_minor_remainder: ($gap mod 1000000000)}
        optimum_count: $n
        unique: ($n == 1)
        witness: $witness
        alternative_witness: (if $n > 1 { [$optima.1] } else { null })
        forced_pairs: (if $n == 1 { $witness } else { [] })
        possible_pairs: $possible
    }
    if not $coverage { return $result }
    let lp = ($possible | get left_position | uniq | sort)
    let rp = ($possible | get right_position | uniq | sort)
    $result | insert coverage {
        left_guaranteed: (if ($lp | length) == 1 { $lp } else { [] })
        right_guaranteed: (if ($rp | length) == 1 { $rp } else { [] })
        left_possible: $lp
        right_possible: $rp
    }
}

# Independent components have additive cardinality and penalty objectives
# and a Cartesian product of their optimum sets. One global work cap still
# covers all candidate attempts. The count factors are exact even when their
# product cannot be encoded as a machine integer.
export def solve-general-graph [graph: record, state_cap: int, --coverage, --star-fast]: nothing -> record {
    if $state_cap < 1 or $state_cap > 250000 {
        error make {msg: "assignment state cap must be 1..250000"}
    }
    let partition = (components $graph.edges)
    let base = 1000000000
    mut examined = 0
    mut cardinality = 0
    mut hi = 0
    mut lo = 0
    mut factors = []
    mut product = 1
    mut fits = true
    mut witness = []
    mut alternative = []
    mut changed = false
    mut forced = []
    mut possible = []
    mut evidence = []
    mut lg = []
    mut rg = []
    mut lp = []
    mut rp = []
    for component in $partition {
        let remaining = ($state_cap - $examined)
        let edge_count = ($component.edges | length)
        let lc = ($component.left_positions | length)
        let rc = ($component.right_positions | length)
        let simple_star = (($lc == 1 and $rc == $edge_count) or ($rc == 1 and $lc == $edge_count))
        let solved = if $star_fast and $simple_star {
            solve-star-component $component $remaining $coverage
        } else {
            solve-component $component.edges $remaining $coverage
        }
        if $coverage {
            $lg = ($lg | append $solved.coverage.left_guaranteed)
            $rg = ($rg | append $solved.coverage.right_guaranteed)
            $lp = ($lp | append $solved.coverage.left_possible)
            $rp = ($rp | append $solved.coverage.right_possible)
        }
        $examined += $solved.examined_attempts
        $cardinality += $solved.objective.cardinality
        let carry = ($lo + $solved.objective.total_gap_minor_remainder)
        $hi += ($solved.objective.total_gap_billions + ($carry // $base))
        $lo = ($carry mod $base)
        let factor = $solved.optimum_count
        if $factor > 1 {
            $factors = ($factors | append $factor)
            if $fits {
                if $product > (9223372036854775807 // $factor) {
                    $fits = false
                } else {
                    $product *= $factor
                }
            }
        }
        $witness = ($witness | append $solved.witness)
        if not $changed and $factor > 1 {
            $alternative = ($alternative | append $solved.alternative_witness)
            $changed = true
        } else {
            $alternative = ($alternative | append $solved.witness)
        }
        $forced = ($forced | append $solved.forced_pairs)
        $possible = ($possible | append $solved.possible_pairs)
        $evidence = ($evidence | append {
            component_id: ($evidence | length)
            left_positions: $component.left_positions
            right_positions: $component.right_positions
            examined_attempts: $solved.examined_attempts
            objective: $solved.objective
            optimum_count: $factor
        })
    }
    let result = {
        format: "siftmark-assignment-v1"
        state_cap: $state_cap
        examined_attempts: $examined
        objective: {cardinality: $cardinality, total_gap_billions: $hi, total_gap_minor_remainder: $lo}
        optimum_count: (if $fits { $product } else { null })
        optimum_count_factors: $factors
        unique: (not $changed)
        component_count: ($partition | length)
        components: $evidence
        witness: (sorted-pairs $witness)
        alternative_witness: (if $changed { sorted-pairs $alternative } else { null })
        forced_pairs: (sorted-pairs $forced)
        possible_pairs: (sorted-pairs $possible)
        graph: $graph
    }
    if not $coverage { return $result }
    coverage-envelope $result $lg $rg $lp $rp
}

# A disjoint graph has exactly one candidate at each active endpoint. The
# cardinality-first optimum takes them all; no search or tie exists. Charge
# the same two logical attempts per edge as the general enumerator, preserve
# every evidence field, and retain the original graph (including isolates).
# This specialization is intentionally restricted to globally disjoint edges.
export def solve-graph [graph: record, state_cap: int]: nothing -> record {
    if $state_cap < 1 or $state_cap > 250000 {
        error make {msg: "assignment state cap must be 1..250000"}
    }
    let edges = $graph.edges
    let count = ($edges | length)
    if $count == 0 {
        return (solve-general-graph $graph $state_cap)
    }
    let left_count = ($edges | get left_position | uniq | length)
    let right_count = ($edges | get right_position | uniq | length)
    if $left_count != $count or $right_count != $count {
        return (solve-general-graph $graph $state_cap --star-fast)
    }
    let attempts = (2 * $count)
    if $attempts > $state_cap {
        error make {msg: "assignment state cap exceeded before search completed"}
    }
    let pairs = (sorted-pairs $edges)
    let base = 1000000000
    let evidence = ($pairs | enumerate | each {|entry|
        let edge = $entry.item
        {
            component_id: $entry.index
            left_positions: [$edge.left_position]
            right_positions: [$edge.right_position]
            examined_attempts: 2
            objective: {
                cardinality: 1
                total_gap_billions: ($edge.amount_gap_minor // $base)
                total_gap_minor_remainder: ($edge.amount_gap_minor mod $base)
            }
            optimum_count: 1
        }
    })
    # At most 125,000 successful one-edge components under the global cap;
    # both limb sums are bounded below the signed-64 range.
    let hi = ($evidence | each {|component| $component.objective.total_gap_billions} | math sum)
    let lo = ($evidence | each {|component| $component.objective.total_gap_minor_remainder} | math sum)
    {
        format: "siftmark-assignment-v1"
        state_cap: $state_cap
        examined_attempts: $attempts
        objective: {cardinality: $count, total_gap_billions: ($hi + ($lo // $base)), total_gap_minor_remainder: ($lo mod $base)}
        optimum_count: 1
        optimum_count_factors: []
        unique: true
        component_count: $count
        components: $evidence
        witness: $pairs
        alternative_witness: null
        forced_pairs: $pairs
        possible_pairs: $pairs
        graph: $graph
    }
}

# Position-keyed membership avoids a quadratic scan of isolated vertices.
def classify-coverage [rows: list, guaranteed: list, possible: list]: nothing -> record {
    let g = if ($guaranteed | is-empty) { {} } else { $guaranteed | group-by {|v| $"p($v)"} }
    let p = if ($possible | is-empty) { {} } else { $possible | group-by {|v| $"p($v)"} }
    let positions = ($rows | each {|row| $row.position} | sort)
    {
        guaranteed: ($guaranteed | sort)
        possible_not_guaranteed: ($positions | where {|v| (try { $p | get $"p($v)" | is-not-empty } catch { false }) and (not (try { $g | get $"p($v)" | is-not-empty } catch { false }))})
        never: ($positions | where {|v| not (try { $p | get $"p($v)" | is-not-empty } catch { false })})
    }
}

def coverage-envelope [assignment: record, lg: list, rg: list, lp: list, rp: list]: nothing -> record {
    {
        format: "siftmark-assignment-coverage-v1"
        assignment: $assignment
        assignment_sha256: ($assignment | to json --raw | hash sha256)
        left: (classify-coverage $assignment.graph.left $lg $lp)
        right: (classify-coverage $assignment.graph.right $rg $rp)
    }
}

export def solve-coverage [graph: record, state_cap: int]: nothing -> record {
    let edges = $graph.edges
    let count = ($edges | length)
    if $count == 0 { return (solve-general-graph $graph $state_cap --coverage) }
    let l = ($edges | get left_position | uniq)
    let r = ($edges | get right_position | uniq)
    if ($l | length) != $count or ($r | length) != $count {
        return (solve-general-graph $graph $state_cap --coverage --star-fast)
    }
    coverage-envelope (solve-graph $graph $state_cap) $l $r $l $r
}
