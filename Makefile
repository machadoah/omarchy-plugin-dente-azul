PLUGIN_DIR ?= $(HOME)/.config/omarchy/plugins/dente-azul

.PHONY: install test

install:
	mkdir -p $(PLUGIN_DIR)
	cp -R manifest.json Panel.qml Model.js i18n README.md LICENSE $(PLUGIN_DIR)/
	omarchy plugin validate $(PLUGIN_DIR)

test:
	node tests/model.test.cjs
