use modules/core.nu reconcile

# Nushell's strict JSON parser rejects comments and trailing commas, but may
# collapse repeated object keys. For the first flat three-field schema, count
# structural colons outside JSON strings before accepting the parsed values.
# Typed validation in the core also rejects unknown, missing or nested fields.
def read-flat-json [file: path]: nothing -> any {
    let raw = (open --raw $file)
    let rows = ($raw | from json --strict)
    let kind = ($rows | describe)
    if not (($kind | str starts-with "list") or ($kind | str starts-with "table")) {
        error make {msg: "Expected a JSON array of flat records"}
    }
    let pairs = ($raw | parse -r '(?<token>"(?:[^"\\]|\\.)*"|:)' | where token == ":" | length)
    if $pairs != (($rows | length) * 3) {
        error make {msg: "Unexpected, duplicate or nested JSON fields"}
    }
    $rows
}

# Compare two strict JSON row arrays. The command only reads inputs.
def main [left: path, right: path] {
    let a = (read-flat-json $left)
    let b = (read-flat-json $right)
    reconcile $a $b | to json --raw
}
