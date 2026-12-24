MAKEFLAGS += --no-print-directory
PYTHON ?= python3
NU ?= $(CURDIR)/.build/nu

.PHONY: bootstrap test demo bench
bootstrap:
	./scripts/bootstrap-nu.sh

test:
	@test "$$($(NU) --version)" = "0.118.0"
	NU="$(NU)" $(PYTHON) -m unittest discover -s tests -v

demo:
	@$(NU) --no-config-file siftmark.nu fixtures/invoices.json fixtures/settlements.json

bench:
	@NU="$(NU)" $(PYTHON) scripts/benchmark_reconcile.py
