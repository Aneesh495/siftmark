use ../modules/candidates.nu candidate-graph

# Both paths execute the same typed grouping, logical cap, final sort and receipt
# construction; only amount enumeration changes. Hashes are outside timings.
def sample [left: list, right: list, cap: int, gap: int, flip: bool, timed: bool]: nothing -> record {
    let rule = if $timed { {left_field: clock right_field: clock max_gap_ticks: 1} } else { null }
    let order = if $flip { [indexed cartesian] } else { [cartesian indexed] }
    let measured = ($order | each {|mode|
        let timing = if $mode == "cartesian" {
            timeit --output { candidate-graph $left $right $timed any $gap $cap $rule --cartesian-reference }
        } else {
            timeit --output { candidate-graph $left $right $timed any $gap $cap $rule }
        }
        {mode: $mode, ns: ($timing.time | into int), graph: $timing.output}
    })
    let a = ($measured | where mode == "cartesian" | first)
    let b = ($measured | where mode == "indexed" | first)
    let exact_a = ($a.graph | to json --raw)
    let exact_b = ($b.graph | to json --raw)
    if $exact_a != $exact_b { error make {msg: "indexed and Cartesian graphs differ"} }
    {cartesian_ns: $a.ns, indexed_ns: $b.ns, logical_pairs: $a.graph.examined_pairs,
     edges: ($a.graph.edges | length), graph_sha256: ($exact_a | hash sha256)}
}

def main [] {
    let cases = [{size: 150 kind: sparse} {size: 350 kind: sparse} {size: 600 kind: sparse} {size: 160 kind: dense} {size: 600 kind: time-sparse}]
    let results = ($cases | each {|case|
        let timed = ($case.kind == "time-sparse")
        let l = (1..$case.size | each {|i|
            let row = {id: x currency: USD amount_minor: (if $case.kind == "sparse" { $i * 1000 } else { 1 })}
            if $timed { $row | insert source {clock: ($i * 1000)} } else { $row }
        })
        let r = ($l | reverse | each {|row|
            if $timed { $row | update source {clock: ($row.source.clock + 1)} }
            else { $row | update amount_minor ($row.amount_minor + 1) }
        })
        let cap = ($case.size * $case.size)
        let warm = (sample $l $r $cap 1 false $timed)
        let samples = (1..3 | each {|i| sample $l $r $cap 1 (($i mod 2) == 1) $timed})
        if ($samples | any {|row| $row.graph_sha256 != $warm.graph_sha256}) {
            error make {msg: "repeated native graph output changed"}
        }
        $case | insert measurements $samples
    })
    {format: "siftmark-candidate-range-profile-v1", runtime: (version | get version), cases: $results} | to json --raw
}
