.PHONY: workflow xpi test clean

WORKFLOW_OUT := dist/Zen-Browser-Companion.alfredworkflow
XPI_OUT := dist/zen-companion-bridge.xpi

workflow:
	@mkdir -p dist
	@rm -f $(WORKFLOW_OUT)
	@cd workflow && zip -r ../$(WORKFLOW_OUT) . -x "*.DS_Store" "__pycache__/*" "*/__pycache__/*" "*.pyc"
	@echo "Built $(WORKFLOW_OUT)"

xpi:
	@mkdir -p dist
	@rm -f $(XPI_OUT)
	@cd companion-extension && zip -r ../$(XPI_OUT) manifest.json background.js
	@echo "Built $(XPI_OUT)"

test:
	python3 -m unittest discover -s tests -v

clean:
	rm -rf dist workflow/scripts/__pycache__ tests/__pycache__
