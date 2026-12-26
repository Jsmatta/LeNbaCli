PYTHON ?= python3.13
BUILD_PYTHON := build/venv/bin/python

.PHONY: build
build: build/venv/.dependencies
	# build in a staging folder so a failed build leaves the last executable usable
	PYINSTALLER_CONFIG_DIR="$(CURDIR)/build/pyinstaller-cache" $(BUILD_PYTHON) -m PyInstaller --distpath build/dist LeNbaCli.spec
	build/dist/LeNbaCli --help > /dev/null
	mkdir -p dist
	mv -f build/dist/LeNbaCli dist/LeNbaCli

# reuse the build environment until the dependency list changes
build/venv/.dependencies: requirements.txt Makefile
	$(PYTHON) -m venv build/venv
	$(BUILD_PYTHON) -m pip install -r requirements.txt 'pyinstaller>=6,<7'
	touch $@
