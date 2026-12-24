# Pure module contracts, tested without filesystem snapshots or CLI decoding.
use std/assert
use ../modules/ingest.nu [parse-schema parse-mapped]
use ../modules/core.nu reconcile
use ../modules/policy.nu [parse-policy evaluate-policy]

def main [] {
    let schema = (parse-schema '{"version":1,"left":{"format":"csv","id":"invoice.no","currency":"ccy","amount_minor":"minor","extra":["memo"]},"right":{"format":"json","id":"external","currency":"iso","amount_minor":"paid_minor","extra":["description"]}}')
    let left = (parse-mapped (['memo,minor,ccy,invoice.no' '"a,b",9223372036854775807,USD,007' 'raw,-9223372036854775808,EUR,007'] | str join (char newline)) $schema.left 'left')
    let right = (parse-mapped '[{"external":"007","iso":"USD","paid_minor":9223372036854775807,"description":true},{"external":"007","iso":"EUR","paid_minor":-9223372036854775808,"description":null}]' $schema.right 'right')
    assert equal ($left | get id) ['007' '007']
    assert equal ($left | get amount_minor) [9223372036854775807 -9223372036854775808]
    assert equal $left.0.source.memo 'a,b'
    assert equal $left.0.source.minor '9223372036854775807'
    assert equal $right.0.source.description true
    assert equal $right.1.source.description null
    let report = (reconcile $left $right true)
    assert equal ($report | get currency) [EUR USD]
    assert equal ($report | get status) [matched matched]
    assert equal ($report | where currency == EUR | get 0.left.0.position) 1

    for raw in ['memo,minor,ccy,invoice.no\nraw,00,USD,007' 'memo,minor,ccy,invoice.no\nraw,9223372036854775808,USD,007'] {
        let payload = ($raw | str replace --all '\n' (char newline))
        assert (try { parse-mapped $payload $schema.left 'left' | ignore; false } catch { true })
    }
    assert (try { parse-mapped '[{"external":"007","iso":"USD","paid_minor":1.0,"description":null}]' $schema.right 'right' | ignore; false } catch { true })
    assert (try { parse-mapped '[{"external":"007","external":"008","iso":"USD","paid_minor":1,"description":null}]' $schema.right 'right' | ignore; false } catch { true })

    let policy = (parse-policy '{"version":1,"status_budgets":{"ambiguous":0,"changed":2,"group-mismatch":0,"left-only":0,"right-only":0},"currency_budgets_minor":{"USD":9223372036854775807,"EUR":0}}')
    assert equal (evaluate-policy $report $policy false).passed true
    let a = [{id: 'a', currency: USD, amount_minor: 9223372036854775807} {id: 'b', currency: USD, amount_minor: -1}]
    let b = [{id: 'a', currency: USD, amount_minor: 0} {id: 'b', currency: USD, amount_minor: 0}]
    let over = (evaluate-policy (reconcile $a $b) $policy false)
    assert equal $over.passed false
    assert equal $over.currencies.0.first_exceeding_id b
    assert equal $over.currencies.0.absolute_difference_minor null
    let limit = (evaluate-policy (reconcile [$a.0] [$b.0]) $policy false)
    assert equal $limit.passed true
    assert equal $limit.currencies.0.absolute_difference_minor 9223372036854775807
    let min_row = [{id: a, currency: USD, amount_minor: -9223372036854775808}]
    let minimum = (evaluate-policy (reconcile $min_row [$b.0]) $policy false)
    assert equal $minimum.passed false
    assert equal $minimum.currencies.0.first_exceeding_id a
    let huge = (evaluate-policy (reconcile $min_row [$a.0]) $policy false)
    assert equal $huge.passed false
    assert equal $huge.currencies.0.first_exceeding_id a

    # Distinguish unmeasured ambiguity from zero measured difference.
    let ambiguous = (evaluate-policy (reconcile [$a.0 $a.0] [$b.0]) $policy false)
    assert equal $ambiguous.passed false
    assert equal $ambiguous.status_counts.ambiguous 1
    assert equal $ambiguous.currencies.0.comparable_groups 0
    assert equal $ambiguous.currencies.0.unmeasured_groups 1
    assert equal $ambiguous.currencies.0.within_budget null
    let grouped = (evaluate-policy (reconcile [{id: a, currency: USD, amount_minor: 2} {id: a, currency: USD, amount_minor: -1}] [{id: a, currency: USD, amount_minor: 1}] false true) $policy true)
    assert equal $grouped.passed true
    assert equal $grouped.currencies.0.absolute_difference_minor 0
    print '8 native ingest and policy contract groups passed'
}
