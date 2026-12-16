PLUGIN_DIR ?= $(HOME)/.config/omarchy/plugins/io.github.machadoah.omarchy-plugin-dente-azul

.PHONY: install test

install:
	mkdir -p $(PLUGIN_DIR)
	cp -R manifest.json Panel.qml Model.js recover.py i18n README.md LICENSE $(PLUGIN_DIR)/
	omarchy plugin validate $(PLUGIN_DIR)

test:
	node tests/model.test.cjs
	python3 -m unittest discover -s tests -p 'test_*.py'
