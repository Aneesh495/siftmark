use ../modules/change.nu affected-closure-report

def main [corpus: path] {
    open --raw $corpus | from json | each {|case|
        affected-closure-report $case.seeds $case.components
    } | to json --raw
}
