MAKEFLAGS += --no-print-directory
PYTHON ?= python3
NU ?= $(CURDIR)/.build/nu

.PHONY: bootstrap test native-test demo mapped-demo batch-demo bench
bootstrap:
	./scripts/bootstrap-nu.sh

native-test:
	@test "$$($(NU) --version)" = "0.118.0"
	@$(NU) --no-config-file tests/native-summary.nu
	@$(NU) --no-config-file tests/native-ingest-policy.nu
	@$(NU) --no-config-file tests/native-candidates.nu
	@$(NU) --no-config-file tests/native-assignment.nu

test: native-test
	NU="$(NU)" $(PYTHON) -m unittest discover -s tests -v

demo:
	@$(NU) --no-config-file siftmark.nu fixtures/invoices.json fixtures/settlements.json

mapped-demo:
	@$(NU) --no-config-file siftmark.nu fixtures/mapped-invoices.csv fixtures/mapped-settlements.json --schema fixtures/mapped-schema.json

batch-demo:
	@$(NU) --no-config-file siftmark.nu batch fixtures/batch.json

bench:
	@NU="$(NU)" $(PYTHON) scripts/benchmark_reconcile.py

.PHONY: package
package:
	$(PYTHON) scripts/package_source.py dist/siftmark-source.tar.gz
	cd dist && sha256sum siftmark-source.tar.gz > SHA256SUMS
