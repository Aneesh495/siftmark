# Stable identities are explicit mapped source keys, qualified by side and
# currency. Position is retained in original receipts, never used as identity.
def stable-rows [rows: list, side: string, field: string]: nothing -> list {
    let result = ($rows | each {|row|
        if not ($field in ($row.source | columns)) {
            error make {msg: $"($side) row missing declared identity field ($field)"}
        }
        let key = ($row.source | get $field)
        if ($key | describe) != "string" or ($key | str trim | is-empty) {
            error make {msg: $"($side) identity must be a nonblank string"}
        }
        let identity = {side: $side, currency: $row.currency, key: $key}
        {key: ([$side $row.currency $key] | to json --raw), identity: $identity, evidence: ($row | reject position)}
    })
    if not ($result | is-empty) {
        if ($result | get key | uniq | length) != ($result | length) {
            error make {msg: $"($side) duplicate stable identity within currency"}
        }
    }
    $result
}

def stable-edges [edges: list, left: list, right: list]: nothing -> list {
    $edges | each {|edge|
        let l = ($left | get $edge.left_position)
        let r = ($right | get $edge.right_position)
        {
            key: ([$l.key $r.key] | to json --raw)
            left: $l.key
            right: $r.key
            evidence: ($edge | reject left_position right_position)
        }
    }
}

def snapshot [result: record, left_field: string, right_field: string]: nothing -> record {
    let left = (stable-rows $result.graph.left "left" $left_field)
    let right = (stable-rows $result.graph.right "right" $right_field)
    let components = ($result.components | each {|part|
        let l = ($part.left_positions | each {|p| ($left | get $p).key})
        let r = ($part.right_positions | each {|p| ($right | get $p).key})
        {members: ($l | append $r | sort), objective: $part.objective, optimum_count: $part.optimum_count}
    })
    {
        rows: ($left | append $right)
        edges: (stable-edges $result.graph.edges $left $right)
        forced: (stable-edges $result.forced_pairs $left $right)
        possible: (stable-edges $result.possible_pairs $left $right)
        components: $components
    }
}

# Index by canonical escaped JSON identity (not a delimiter-concatenation).
def index [rows: list]: nothing -> record {
    if ($rows | is-empty) { return {} }
    $rows | group-by key
}

def changes [before: list, after: list]: nothing -> list {
    let old = (index $before)
    let new = (index $after)
    let keys = ($old | columns | append ($new | columns) | uniq | sort)
    $keys | each {|key|
        let a = (try { ($old | get $key).0 } catch { null })
        let b = (try { ($new | get $key).0 } catch { null })
        if $a == $b { null } else {
            {key: $key, status: (if $a == null { "added" } else if $b == null { "removed" } else { "modified" }), before: $a, after: $b}
        }
    } | compact
}

def endpoints [edge_changes: list]: nothing -> list {
    $edge_changes | each {|change|
        let edge = if $change.before == null { $change.after } else { $change.before }
        [$edge.left $edge.right]
    } | flatten
}

# Propagate through BOTH old and new component membership. New bridges can
# join previously disjoint components; old bridges can leave split components.
# The least fixed point contains every vertex reachable from a changed seed.
# Use a vertex-to-component membership index, not a materialized clique.
# Visiting a component once is enough to propagate all of its members.
export def affected-closure-report [seeds: list, components: list]: nothing -> record {
    let links = ($components | enumerate | each {|part|
        $part.item.members | each {|key| {key: $key, component: $part.index}}
    } | flatten)
    let by_key = (index $links)
    mut pending = ($seeds | uniq | sort)
    mut visited = ($pending | reduce -f {} {|key, acc| $acc | insert $key true})
    mut seen_components = {}
    mut component_expansions = 0
    mut member_visits = 0
    mut cursor = 0
    while $cursor < ($pending | length) {
        let key = ($pending | get $cursor)
        $cursor += 1
        let adjacent = (try { $by_key | get $key | get component } catch { [] })
        for component in $adjacent {
            let cid = ($component | into string)
            if not (try { $seen_components | get $cid } catch { false }) {
                $seen_components = ($seen_components | insert $cid true)
                $component_expansions += 1
                let members = ($components | get $component | get members)
                $member_visits += ($members | length)
                for neighbor in $members {
                    if not (try { $visited | get $neighbor } catch { false }) {
                        $visited = ($visited | insert $neighbor true)
                        $pending = ($pending | append $neighbor)
                    }
                }
            }
        }
    }
    {keys: ($pending | sort), component_expansions: $component_expansions, member_visits: $member_visits}
}

export def assignment-change [before: record, after: record, left_field: string, right_field: string]: nothing -> record {
    let old = (snapshot $before $left_field $right_field)
    let new = (snapshot $after $left_field $right_field)
    let row_changes = (changes $old.rows $new.rows)
    let edge_changes = (changes $old.edges $new.edges)
    let forced_changes = (changes $old.forced $new.forced)
    let possible_changes = (changes $old.possible $new.possible)
    let row_keys = ($row_changes | each {|change| $change.key})
    let seeds = ($row_keys | append (endpoints $edge_changes) | append (endpoints $forced_changes) | append (endpoints $possible_changes) | uniq | sort)
    let affected = ((affected-closure-report $seeds ($old.components | append $new.components)).keys)
    {
        row_changes: $row_changes
        edge_changes: $edge_changes
        forced_changes: $forced_changes
        possible_changes: $possible_changes
        affected_keys: $affected
        before_affected_components: ($old.components | where {|part| ($part.members | any {|key| $key in $affected})})
        after_affected_components: ($new.components | where {|part| ($part.members | any {|key| $key in $affected})})
        before_untouched_component_count: ($old.components | where {|part| not ($part.members | any {|key| $key in $affected})} | length)
        after_untouched_component_count: ($new.components | where {|part| not ($part.members | any {|key| $key in $affected})} | length)
    }
}
