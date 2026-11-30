# Shortcuts for Mac and Linux. Each one just calls start.py, which does the real work.

.PHONY: run demo test

run:    ## set up if needed, load your export, open http://127.0.0.1:8765
	python3 start.py

demo:   ## same, with the made-up example export
	python3 start.py --demo

test:   ## run the tests (they use examples/fake_export only)
	python3 start.py --test
