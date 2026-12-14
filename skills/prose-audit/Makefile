# Test harness for the prose-audit skill.
#
#   make test   — run the unit tests
#
# prose_audit.py is a stdlib-only `uv run --script` file. Run from this directory.

UV ?= uv

.PHONY: test
test:
	$(UV) run --quiet python -m unittest discover --start-directory tests --verbose
