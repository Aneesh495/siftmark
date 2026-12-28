use ../modules/candidates.nu candidate-graph
use ../modules/assignment.nu [solve-graph solve-general-graph]
use ../modules/ingest.nu raw-text

const HERE = path self .

# Time the actual evaluated output of each stage, then retain it for the
# next stage and independent verification. This is not end-to-end CLI time.
def sample [left: list, right: list, edge_cap: int, attempt_cap: int, compare: bool]: nothing -> record {
    let graph = (timeit --output { candidate-graph $left $right false exact 1 $edge_cap })
    let solved = (timeit --output { solve-graph $graph.output $attempt_cap })
    let reference = if $compare {
        let measured = (timeit --output { solve-general-graph $graph.output $attempt_cap })
        if ($measured.output | to json --raw) != ($solved.output | to json --raw) {
            error make {msg: "specialized and general solver output differ"}
        }
        {reference_solve_ns: ($measured.time | into int), reference_result_sha256: ($measured.output | to json --raw | hash sha256)}
    } else { {} }
    let serialized = (timeit --output { $solved.output | to json --raw })
    {
        result: $solved.output
        measurement: ({
            graph_ns: ($graph.time | into int)
            solve_ns: ($solved.time | into int)
            serialization_ns: ($serialized.time | into int)
            graph_sha256: ($graph.output | to json --raw | hash sha256)
            result_sha256: ($serialized.output | hash sha256)
        } | merge $reference)
    }
}

# Controlled sparse disjoint graph, not a model of an arbitrary ledger.
# Exclude warm-up, fixture generation, hashes and final report from timings.
def main [size: int = 1000, --repetitions: int = 3, --compare-reference, --shape: string = "disjoint", --fanout: int = 6] {
    if $size < 1 or $size > 10000 or $repetitions < 1 or $repetitions > 5 {
        error make {msg: "size must be 1..10000 and repetitions 1..5"}
    }
    if not ($shape in ["disjoint" "left-star" "right-star"]) or $fanout < 2 or $fanout > 24 {
        error make {msg: "shape must be disjoint, left-star or right-star; fanout must be 2..24"}
    }
    let center = (1..$size | each {|i| {id: $"profile-($i)" currency: USD amount_minor: $i}})
    let leaves = if $shape == "disjoint" {
        $center | each {|row| $row | update amount_minor ($row.amount_minor + 1)}
    } else {
        $center | each {|row|
            1..$fanout | each {|j| $row | update amount_minor ($row.amount_minor + ($j mod 2))}
        } | flatten
    }
    let left = if $shape == "right-star" { $leaves } else { $center }
    let right = if $shape == "right-star" { $center } else { $leaves }
    let edge_cap = if $shape == "disjoint" { $size } else { $size * $fanout }
    let attempt_cap = if $shape == "disjoint" { 2 * $size } else if $shape == "left-star" {
        $size * ($fanout + 1)
    } else {
        $size * $fanout * ($fanout + 1)
    }
    if $attempt_cap > 250000 or $edge_cap > 500000 {
        error make {msg: "profile exceeds assignment or candidate work cap"}
    }
    let fixture = if $shape == "disjoint" { "sparse-disjoint-v1" } else { $"($shape)-v1" }
    let root = ($HERE | path dirname)
    let paths = ["scripts/profile_assignment.nu" "modules/candidates.nu" "modules/assignment.nu" "modules/core.nu"]
    let implementation = ($paths | reduce -f {} {|relative, acc|
        $acc | insert $relative (raw-text ([$root $relative] | path join) "implementation" | hash sha256)
    })
    let warm = (sample $left $right $edge_cap $attempt_cap $compare_reference)
    let measurements = (1..$repetitions | each {|i|
        let measured = (sample $left $right $edge_cap $attempt_cap $compare_reference)
        if $measured.measurement.graph_sha256 != $warm.measurement.graph_sha256 or $measured.measurement.result_sha256 != $warm.measurement.result_sha256 {
            error make {msg: "profile output changed between repeated controlled samples"}
        }
        $measured.measurement
    })
    {
        format: "siftmark-assignment-profile-v1"
        runtime: (version | get version)
        fixture: $fixture
        size: $size
        repetitions: $repetitions
        warmup: 1
        input_sha256: ([$left $right] | to json --raw | hash sha256)
        implementation: $implementation
        measurements: $measurements
        result: $warm.result
    } | to json --raw
}
