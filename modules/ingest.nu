# Explicit version-one schema. Inputs are local, read-only, bounded to a flat
# set of mapped fields and explicitly allowed extra columns.
export def raw-text [file: path, label: string]: nothing -> string {
    if ($file | path type) != "file" {
        error make {msg: $"($label) must be a regular file"}
    }
    let raw = (open --raw $file)
    if ($raw | describe) != "string" {
        error make {msg: $"($label) must be valid UTF-8 text"}
    }
    $raw
}

export def object-field-count [raw: string]: nothing -> int {
    # A structural colon cannot occur in a string token. The strict parser
    # rejects malformed JSON; this count detects collapsed duplicate keys once
    # every parsed object is required to have its exact declared field set.
    $raw | parse -r '(?<token>"(?:[^"\\]|\\.)*"|:)' | where token == ":" | length
}

def fields [shape: record]: nothing -> list {
    [$shape.id $shape.currency $shape.amount_minor] | append $shape.extra
}

def validate-side [shape: any, side: string]: nothing -> record {
    if not (($shape | describe) | str starts-with "record") {
        error make {msg: $"($side) schema mapping must be a record"}
    }
    if ($shape | columns | sort) != [amount_minor currency extra format id] {
        error make {msg: $"($side) schema mapping has unexpected fields"}
    }
    if not ($shape.format in [csv json]) {
        error make {msg: $"($side) schema has unsupported format"}
    }
    if not (($shape.extra | describe) | str starts-with "list") {
        error make {msg: $"($side) schema extra must be a list"}
    }
    let names = (fields $shape)
    for name in $names {
        if ($name | describe) != "string" {
            error make {msg: $"($side) schema field names must be strings"}
        }
        if ($name | str trim | is-empty) {
            error make {msg: $"($side) schema field names cannot be empty"}
        }
    }
    if ($names | uniq | length) != ($names | length) {
        error make {msg: $"($side) schema has duplicate field names"}
    }
    $shape
}

export def parse-schema [raw: string]: nothing -> record {
    let schema = ($raw | from json --strict)
    if not (($schema | describe) | str starts-with "record") {
        error make {msg: "Schema must be a JSON object"}
    }
    if ($schema | columns | sort) != [left right version] {
        error make {msg: "Schema has unexpected fields"}
    }
    if ($schema.version | describe) != "int" or $schema.version != 1 {
        error make {msg: "Unsupported schema version"}
    }
    let left = (validate-side $schema.left "left")
    let right = (validate-side $schema.right "right")
    # Root has three keys; both mapping records have five. Extras are strings.
    if (object-field-count $raw) != 13 {
        error make {msg: "Duplicate or nested schema field"}
    }
    {version: 1, left: $left, right: $right}
}

# Back-compatible unmapped JSON arrays.
export def parse-flat-json [raw: string, names: list, side: string]: nothing -> any {
    let rows = ($raw | from json --strict)
    let kind = ($rows | describe)
    if not (($kind | str starts-with "list") or ($kind | str starts-with "table")) {
        error make {msg: $"($side) must contain a JSON array of flat records"}
    }
    if (object-field-count $raw) != (($rows | length) * ($names | length)) {
        error make {msg: $"($side) has unexpected, duplicate or nested JSON fields"}
    }
    $rows
}

def parse-csv [raw: string, names: list, side: string]: nothing -> any {
    # The CSV reader's width check is strict, but its quote handling and blank
    # line skipping are permissive. Validate a complete comma-separated grammar
    # first, allowing escaped quotes, CRLF/LF and quoted embedded line breaks.
    let field = '(?:"(?:[^"]|"")*"|[^",\r\n]*)'
    let row = ($field + '(?:,' + $field + '){2,}')
    let grammar = ('\A' + $row + '(?:\r?\n' + $row + ')*(?:\r?\n)?\z')
    if not ($raw =~ $grammar) {
        error make {msg: $"($side) has malformed CSV syntax or blank rows"}
    }
    # Read header as the first ordinary row, preventing a CSV header parser
    # from collapsing/renaming duplicate business columns.
    let parsed = ($raw | from csv --noheaders)
    if ($parsed | is-empty) {
        error make {msg: $"($side) CSV requires a header"}
    }
    let header = ($parsed.0 | values)
    if ($header | sort) != ($names | sort) {
        error make {msg: $"($side) CSV header differs from declared fields"}
    }
    $parsed | skip 1 | rename ...$header
}

def exact-minor [value: any, format: string, label: string]: nothing -> int {
    if $format == "json" {
        if ($value | describe) != "int" {
            error make {msg: $"($label) has non-integer minor units"}
        }
        return $value
    }
    if ($value | describe) != "string" or not ($value =~ '^-?(0|[1-9][0-9]*)$') {
        error make {msg: $"($label) has noncanonical integer minor units"}
    }
    try { $value | into int } catch {
        error make {msg: $"($label) minor units exceed signed 64-bit range"}
    }
}

export def parse-mapped [raw: string, shape: record, side: string]: nothing -> list {
    let names = (fields $shape)
    let rows = if $shape.format == "json" {
        parse-flat-json $raw $names $side
    } else {
        parse-csv $raw $names $side
    }
    $rows | enumerate | each {|item|
        let row = $item.item
        let label = $"($side) row ($item.index)"
        if not (($row | describe) | str starts-with "record") {
            error make {msg: $"($label) must be a record"}
        }
        if ($row | columns | sort) != ($names | sort) {
            error make {msg: $"($label) differs from declared fields"}
        }
        # Extra JSON fields retain exact strings, signed integers, booleans
        # and null; reject nested records/lists or inexact floating values.
        for name in $shape.extra {
            let value = ($row | get $name)
            if not (($value | describe) in [string int bool nothing]) {
                error make {msg: $"($label) extra field ($name) must be a supported scalar"}
            }
        }
        let id = ($row | get $shape.id)
        let currency = ($row | get $shape.currency)
        let minor = (exact-minor ($row | get $shape.amount_minor) $shape.format $label)
        {id: $id, currency: $currency, amount_minor: $minor, source: $row}
    }
}


# Keep the file-facing adapters usable by callers; reconciliation uses explicit
# captured byte snapshots to bind what was hashed to what was evaluated.
export def read-schema [file: path]: nothing -> record {
    parse-schema (raw-text $file "schema")
}
export def read-flat-json [file: path, names: list, side: string]: nothing -> any {
    parse-flat-json (raw-text $file $side) $names $side
}
export def read-mapped [file: path, shape: record, side: string]: nothing -> list {
    parse-mapped (raw-text $file $side) $shape $side
}
