use std/assert
use ../modules/candidates.nu candidate-graph

def main [] {
    let left = [{id: x currency: USD amount_minor: 15} {id: y currency: USD amount_minor: 18} {id: z currency: EUR amount_minor: 15}]
    let right = [{id: y currency: USD amount_minor: 16} {id: x currency: EUR amount_minor: 15}]
    let exact = (candidate-graph $left $right false exact 3 10)
    assert equal $exact.examined_pairs 1
    assert equal ($exact.edges | get left_position) [1]
    assert equal $exact.isolated_left [0 2]
    assert equal $exact.isolated_right [1]
    let broad = (candidate-graph $left $right false any 3 10)
    assert equal $broad.examined_pairs 3
    assert equal ($broad.edges | get amount_gap_minor) [1 2 0]
    assert equal ($broad.edges | get identical_id) [false true false]
    assert equal $broad.isolated_left []
    assert equal $broad.isolated_right []
    assert (try { candidate-graph $left $right false any 3 2 | ignore; false } catch { true })
    let extreme = (candidate-graph [{id: x currency: USD amount_minor: -9223372036854775808}] [{id: x currency: USD amount_minor: 0}] false exact 9223372036854775807 1)
    assert equal $extreme.edges []
    assert equal $extreme.isolated_left [0]
    assert equal (candidate-graph [] [] false exact 0 1).edges []
    let timed_left = [{id: x currency: USD amount_minor: 0 source: {clock: "5"}}]
    let timed_right = [{id: x currency: USD amount_minor: 0 source: {ts: 7}} {id: x currency: USD amount_minor: 0 source: {ts: 8}}]
    let timed = (candidate-graph $timed_left $timed_right true exact 0 2 {left_field: clock right_field: ts max_gap_ticks: 2})
    assert equal ($timed.edges | get time_gap_ticks) [2]
    assert equal $timed.isolated_right [1]
    assert equal $timed.left.0.source.clock "5"

}
