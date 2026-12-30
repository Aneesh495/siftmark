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

    # Exercise the indexed path with a sparse bucket above the threshold,
    # including the full signed endpoints and duplicate equal amounts.
    let l = ((1..80 | each {|i| {id: x currency: USD amount_minor: ($i * 100)}})
        | append [{id: x currency: USD amount_minor: -9223372036854775808} {id: x currency: USD amount_minor: 9223372036854775807}])
    let r = ($l | reverse)
    let indexed = (candidate-graph $l $r false any 0 6724)
    let reference = (candidate-graph $l $r false any 0 6724 --cartesian-reference)
    assert equal ($indexed | to json --raw) ($reference | to json --raw)
    assert equal $indexed.examined_pairs 6724
    assert equal ($indexed.edges | length) 82
    assert (try { candidate-graph $l $r false any 0 6723 | ignore; false } catch { true })

    let dense_l = (1..65 | each {|i| {id: x currency: USD amount_minor: 5}})
    let dense_r = ($dense_l | reverse)
    let dense = (candidate-graph $dense_l $dense_r false any 0 4225)
    assert equal ($dense | to json --raw) (candidate-graph $dense_l $dense_r false any 0 4225 --cartesian-reference | to json --raw)
    assert equal ($dense.edges | length) 4225
    # A dense amount bucket can still have a sparse integer tick window.
    let tick_l = ((1..80 | each {|i| {id: x currency: USD amount_minor: 3 source: {clock: ($i * 100)}}})
        | append [{id: x currency: USD amount_minor: 3 source: {clock: -9223372036854775808}} {id: x currency: USD amount_minor: 3 source: {clock: 9223372036854775807}}])
    let tick_r = ($tick_l | reverse | each {|row| $row | update source {ts: $row.source.clock}})
    let tick_rule = {left_field: clock right_field: ts max_gap_ticks: 0}
    let tick_fast = (candidate-graph $tick_l $tick_r true any 0 6724 $tick_rule)
    let tick_ref = (candidate-graph $tick_l $tick_r true any 0 6724 $tick_rule --cartesian-reference)
    assert equal ($tick_fast | to json --raw) ($tick_ref | to json --raw)
    assert equal $tick_fast.examined_pairs 6724
    assert equal ($tick_fast.edges | length) 82

    # Both axes can prune, but the sparse tick axis avoids most amount
    # candidate checks; reverse the input order to exercise stable receipts.
    let mixed_l = (1..96 | each {|i| {id: x currency: USD amount_minor: ($i mod 3) source: {clock: ($i * 100)}}})
    let mixed_r = ($mixed_l | reverse | each {|row| $row | update source {ts: $row.source.clock}})
    let mixed = (candidate-graph $mixed_l $mixed_r true any 0 9216 $tick_rule)
    let mixed_ref = (candidate-graph $mixed_l $mixed_r true any 0 9216 $tick_rule --cartesian-reference)
    assert equal ($mixed | to json --raw) ($mixed_ref | to json --raw)
    assert equal ($mixed.edges | length) 96
    assert equal $mixed.examined_pairs 9216
}
