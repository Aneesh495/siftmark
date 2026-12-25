use std/assert
use ../modules/candidates.nu candidate-graph
use ../modules/assignment.nu solve-graph

def main [] {
    let left = [{id: x currency: USD amount_minor: 0} {id: x currency: USD amount_minor: 0}]
    let right = [{id: x currency: USD amount_minor: 9223372036854775807} {id: x currency: USD amount_minor: 9223372036854775807}]
    let graph = (candidate-graph $left $right false exact 9223372036854775807 10)
    let solved = (solve-graph $graph 100)
    assert equal $solved.objective.cardinality 2
    assert equal $solved.objective.total_gap_billions 18446744073
    assert equal $solved.objective.total_gap_minor_remainder 709551614
    assert equal $solved.optimum_count 2
    assert equal $solved.unique false
    assert equal ($solved.possible_pairs | length) 4
    assert equal $solved.forced_pairs []
    assert (try { solve-graph $graph 1 | ignore; false } catch { true })
    let empty = (solve-graph (candidate-graph [] [] false exact 0 1) 1)
    assert equal $empty.optimum_count 1
    assert equal $empty.objective.cardinality 0
    assert equal $empty.witness []
    assert equal $empty.optimum_count_factors []
    assert equal $empty.component_count 0
    let separate = (1..40 | each {|i| {id: $"wide-($i)" currency: USD amount_minor: 0}})
    let wide = (solve-graph (candidate-graph $separate $separate false exact 0 40) 80)
    assert equal $wide.component_count 40
    assert equal $wide.examined_attempts 80
    assert equal $wide.objective.cardinality 40
    assert equal $wide.optimum_count 1
    assert equal ($wide.forced_pairs | length) 40
    assert (try { solve-graph (candidate-graph $separate $separate false exact 0 40) 79 | ignore; false } catch { true })
}
