compiler:
	python3 setup.py build_ext --inplace

uninstall:
	pip3 uninstall -y stylecord.py

install:
	pip3 install .

gen_exports:
	python tools/gen_exports.py

check_exports:
	python tools/gen_exports.py --check
    
git-%:
	git add .
	git commit -m "$*"
	git push origin main

reinstall: uninstall install
all: compiler uninstall install