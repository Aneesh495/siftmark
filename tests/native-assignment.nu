use std/assert
use ../modules/candidates.nu candidate-graph
use ../modules/assignment.nu [solve-graph solve-general-graph solve-coverage]
use ../modules/change.nu assignment-change
use ../modules/policy.nu [parse-assignment-policy evaluate-assignment-policy]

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

    let x = {id: x currency: USD amount_minor: 0 source: {stable: "a" memo: ""}}
    let y = {id: x currency: USD amount_minor: 3 source: {stable: "b" memo: ""}}
    let r = {id: x currency: USD amount_minor: 0 source: {stable: "x" memo: ""}}
    let s = {id: x currency: USD amount_minor: 3 source: {stable: "y" memo: ""}}
    let bridge = {id: x currency: USD amount_minor: 1 source: {stable: "bridge" memo: ""}}
    let first = (solve-graph (candidate-graph [$x $y] [$r $s] true exact 2 20) 200)
    let second = (solve-graph (candidate-graph [$x $y $bridge] [$r $s] true exact 2 20) 200)
    let explained = (assignment-change $first $second stable stable)
    assert equal ($explained.affected_keys | length) 5
    assert equal ($explained.before_affected_components | length) 2
    assert equal ($explained.after_affected_components | length) 1
    let reordered = (solve-graph (candidate-graph [$y $x] [$s $r] true exact 2 20) 200)
    let unchanged = (assignment-change $first $reordered stable stable)
    assert equal $unchanged.affected_keys []
    assert equal $unchanged.before_untouched_component_count 2

    # Shuffled disjoint edges, isolated endpoints, mixed currencies and
    # near-limit penalties: exact entire wire result must match the
    # unchanged general solver, not merely its cardinality.
    let extreme_left = [{id: b currency: USD amount_minor: 0} {id: a currency: EUR amount_minor: 0} {id: unused currency: USD amount_minor: 7}]
    let extreme_right = [{id: a currency: EUR amount_minor: 9223372036854775807} {id: b currency: USD amount_minor: 9223372036854775807} {id: lonely currency: USD amount_minor: 1}]
    let disjoint = (candidate-graph $extreme_left $extreme_right false exact 9223372036854775807 10)
    let shuffled = ($disjoint | update edges ($disjoint.edges | reverse))
    let fast = (solve-graph $shuffled 4)
    let slow = (solve-general-graph $shuffled 4)
    assert equal ($fast | to json --raw) ($slow | to json --raw)
    assert equal $fast.objective.total_gap_billions 18446744073
    assert equal $fast.objective.total_gap_minor_remainder 709551614
    assert (try { solve-graph $shuffled 3 | ignore; false } catch { true })
    assert (try { solve-general-graph $shuffled 3 | ignore; false } catch { true })
    assert equal ((solve-graph $graph 100) | to json --raw) ((solve-general-graph $graph 100) | to json --raw)

    let one = [{id: tie currency: USD amount_minor: 0}]
    let two = [$one.0 $one.0]
    let tie_graph = (candidate-graph $one $two false exact 0 10)
    let cov = (solve-coverage $tie_graph 3)
    assert equal $cov.assignment.forced_pairs []
    assert equal $cov.left {guaranteed: [0] possible_not_guaranteed: [] never: []}
    assert equal $cov.right {guaranteed: [] possible_not_guaranteed: [0 1] never: []}
    assert equal ($cov.assignment | to json --raw) ((solve-graph $tie_graph 3) | to json --raw)
    assert equal ((solve-coverage $shuffled 4).left) {guaranteed: [0 1] possible_not_guaranteed: [] never: [2]}
    assert equal ((solve-coverage $shuffled 4).right) {guaranteed: [0 1] possible_not_guaranteed: [] never: [2]}
    assert (try { solve-coverage $shuffled 3 | ignore; false } catch { true })

    let review_limits = {max_ambiguous_components: 1 max_optional_left: 0 max_optional_right: 2
        max_total_gap_minor: 0 max_unmatched_left: 0 max_unmatched_right: 1}
    let review_rule = (parse-assignment-policy ({version: 1 assignment_budgets: {USD: $review_limits}} | to json --raw))
    let review = (evaluate-assignment-policy $cov $review_rule)
    assert equal $review.passed true
    assert equal $review.currencies.0.left {count: 1 guaranteed: 1 optional: 0 never: 0 unmatched: 0}
    assert equal $review.currencies.0.right {count: 2 guaranteed: 0 optional: 2 never: 0 unmatched: 1}
    let stricter = ($review_rule | update assignment_budgets.USD.max_optional_right 1)
    let denied = (evaluate-assignment-policy $cov $stricter)
    assert equal $denied.passed false
    assert equal $denied.violations.0.budget_name "max_optional_right"
    let unconfigured = (evaluate-assignment-policy $cov {version: 1 assignment_budgets: {}})
    assert equal $unconfigured.violations.0.code "unconfigured-currency"
    let empty_review = (evaluate-assignment-policy (solve-coverage (candidate-graph [] [] false exact 0 1) 1) $review_rule)
    assert equal $empty_review.passed true
    assert equal $empty_review.unused_configured_currencies [USD]


    # Connected stars retain the full general-oracle wire output, including
    # right-center reverse tie witness order and identical logical budget.
    for n in [2 3 6 24] {
        let center = [{id: star currency: USD amount_minor: 0}]
        let leaves = (1..$n | each {|i| {id: star currency: USD amount_minor: ($i mod 3)}})
        for left_center in [true false] {
            let g = if $left_center {
                candidate-graph $center $leaves false exact 2 $n
            } else {
                candidate-graph $leaves $center false exact 2 $n
            }
            let cap = if $left_center { $n + 1 } else { $n * ($n + 1) }
            let actual = (solve-graph $g $cap)
            let oracle = (solve-general-graph $g $cap)
            assert equal ($actual | to json --raw) ($oracle | to json --raw)
            assert equal $actual.examined_attempts $cap
            let coverage = (solve-coverage $g $cap)
            let reference = (solve-general-graph $g $cap --coverage)
            assert equal ($coverage | to json --raw) ($reference | to json --raw)
            assert (try { solve-graph $g ($cap - 1) | ignore; false } catch { true })
        }
    }
}
