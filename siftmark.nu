use modules/core.nu reconcile
use modules/ingest.nu [read-schema read-flat-json read-mapped]

# Without a schema the original typed JSON interface is unchanged. A schema
# explicitly declares each source's format and column mapping.
def main [left: path, right: path, --schema: path, --grouped] {
    if $schema == null {
        let names = [id currency amount_minor]
        let a = (read-flat-json $left $names "left")
        let b = (read-flat-json $right $names "right")
        reconcile $a $b false $grouped | to json --raw
    } else {
        let mapping = (read-schema $schema)
        let a = (read-mapped $left $mapping.left "left")
        let b = (read-mapped $right $mapping.right "right")
        reconcile $a $b true $grouped | to json --raw
    }
}
