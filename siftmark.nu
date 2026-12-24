use modules/core.nu reconcile
use modules/ingest.nu [raw-text parse-schema parse-flat-json parse-mapped]

const ROOT = path self .
const IMPLEMENTATION = ["siftmark.nu" "modules/core.nu" "modules/ingest.nu"]

def fingerprints []: nothing -> record {
    $IMPLEMENTATION | reduce -f {} {|relative, acc|
        let source = ([$ROOT $relative] | path join)
        let sha = (raw-text $source "implementation" | hash sha256)
        $acc | insert $relative $sha
    }
}

def source-identity [raw: string]: nothing -> record {
    {sha256: ($raw | hash sha256), bytes: ($raw | into binary | bytes length)}
}

# Hash exactly the captured UTF-8 bytes that are parsed, not a second reopen
# of the ledger. The receipt never stores local paths and is reproducible from
# the same bytes and evaluator, independently of working directory.
def receipt-for [left_raw: string, right_raw: string, schema_raw: any, grouped: bool, report: list, implementation: record]: nothing -> record {
    let payload = {
        format: "siftmark-receipt-v1"
        runtime: (version | get version)
        mode: (if $grouped { "grouped" } else { "strict" })
        sources: {
            left: (source-identity $left_raw)
            right: (source-identity $right_raw)
            schema: (if $schema_raw == null { null } else { source-identity $schema_raw })
        }
        implementation: $implementation
        report: $report
    }
    let sha = ($payload | to json --raw | hash sha256)
    $payload | insert receipt_sha256 $sha
}

# Without a receipt flag the original typed JSON/report interface is unchanged.
# Verify requires the original sources, explicit mapped schema and group mode.
# Only an exact native serialization is accepted, avoiding duplicate-member or
# permissive-parser ambiguity. Receipt digest is not a signature.
def main [left: path, right: path, --schema: path, --grouped, --receipt, --verify-receipt: path, --expected-sha256: string] {
    if $receipt and $verify_receipt != null {
        error make {msg: "receipt and verify-receipt are mutually exclusive"}
    }
    if $expected_sha256 != null {
        if $verify_receipt == null or not ($expected_sha256 =~ '^[0-9a-f]{64}$') {
            error make {msg: "expected-sha256 requires verify-receipt and 64 lowercase hex digits"}
        }
    }
    let bind = ($receipt or $verify_receipt != null)
    let before = if $bind { fingerprints } else { {} }
    let left_raw = (raw-text $left "left")
    let right_raw = (raw-text $right "right")
    let schema_raw = if $schema == null { null } else { raw-text $schema "schema" }
    let report = if $schema_raw == null {
        let names = [id currency amount_minor]
        let a = (parse-flat-json $left_raw $names "left")
        let b = (parse-flat-json $right_raw $names "right")
        reconcile $a $b false $grouped
    } else {
        let mapping = (parse-schema $schema_raw)
        let a = (parse-mapped $left_raw $mapping.left "left")
        let b = (parse-mapped $right_raw $mapping.right "right")
        reconcile $a $b true $grouped
    }
    if not $bind {
        return ($report | to json --raw)
    }
    if (fingerprints) != $before {
        error make {msg: "implementation changed during reconciliation"}
    }
    let sealed = (receipt-for $left_raw $right_raw $schema_raw $grouped $report $before)
    let encoded = ($sealed | to json --raw)
    if $verify_receipt == null { return $encoded }
    let supplied = (raw-text $verify_receipt "receipt")
    if $expected_sha256 != null and $expected_sha256 != $sealed.receipt_sha256 {
        error make {msg: "receipt differs from independently supplied digest"}
    }
    if $supplied != $encoded and $supplied != ($encoded + "\n") {
        error make {msg: "receipt differs from exact native reconciliation replay"}
    }
    {verified: true, receipt_sha256: $sealed.receipt_sha256, group_count: ($report | length)} | to json --raw
}
