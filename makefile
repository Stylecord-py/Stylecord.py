compiler:
	python3 ./src/setup.py build_ext --inplace

uninstall:
	pip3 uninstall -y stylecord.py

install:
	pip3 install ./src

gen_exports:
	python3 tools/gen_exports.py

check_exports:
	python3 tools/gen_exports.py --check

ruff_tests:
	mkdir -p logs/ruff-logs
	ruff check --output-format concise > logs/ruff-logs/ruff.log 2>&1
	ruff check --output-format json > logs/ruff-logs/ruff-report.json

run_tests:
	python -m tools.run_tests

git-%:
	git add .
	git commit -m "$*"
	git push origin main

reinstall: uninstall install
all: compiler uninstall install