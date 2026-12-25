use ../modules/candidates.nu candidate-graph
use ../modules/assignment.nu [solve-graph solve-general-graph]
use ../modules/ingest.nu raw-text

const HERE = path self .

# Time the actual evaluated output of each stage, then retain it for the
# next stage and independent verification. This is not end-to-end CLI time.
def sample [left: list, right: list, size: int, compare: bool]: nothing -> record {
    let graph = (timeit --output { candidate-graph $left $right false exact 1 $size })
    let solved = (timeit --output { solve-graph $graph.output (2 * $size) })
    let reference = if $compare {
        let measured = (timeit --output { solve-general-graph $graph.output (2 * $size) })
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
def main [size: int = 1000, --repetitions: int = 3, --compare-reference] {
    if $size < 1 or $size > 10000 or $repetitions < 1 or $repetitions > 5 {
        error make {msg: "size must be 1..10000 and repetitions 1..5"}
    }
    let left = (1..$size | each {|i| {id: $"profile-($i)" currency: USD amount_minor: $i}})
    let right = ($left | each {|row| $row | update amount_minor ($row.amount_minor + 1)})
    let root = ($HERE | path dirname)
    let paths = ["scripts/profile_assignment.nu" "modules/candidates.nu" "modules/assignment.nu" "modules/core.nu"]
    let implementation = ($paths | reduce -f {} {|relative, acc|
        $acc | insert $relative (raw-text ([$root $relative] | path join) "implementation" | hash sha256)
    })
    let warm = (sample $left $right $size $compare_reference)
    let measurements = (1..$repetitions | each {|i|
        let measured = (sample $left $right $size $compare_reference)
        if $measured.measurement.graph_sha256 != $warm.measurement.graph_sha256 or $measured.measurement.result_sha256 != $warm.measurement.result_sha256 {
            error make {msg: "profile output changed between repeated controlled samples"}
        }
        $measured.measurement
    })
    {
        format: "siftmark-assignment-profile-v1"
        runtime: (version | get version)
        fixture: "sparse-disjoint-v1"
        size: $size
        repetitions: $repetitions
        warmup: 1
        input_sha256: ([$left $right] | to json --raw | hash sha256)
        implementation: $implementation
        measurements: $measurements
        result: $warm.result
    } | to json --raw
}
