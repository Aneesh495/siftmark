# Siftmark

A Nushell-native typed reconciliation workbench for comparing operational
exports. It works locally with explicit rules, preserves every input row, and
will produce replayable audit receipts without treating a mismatch as a
financial instruction.

[Architecture](docs/architecture.md) · [Acceptance plan](docs/acceptance.md)

Development begins with a small two-source fixture and an independently tested
native CLI. The initial implementation is not a published release.
