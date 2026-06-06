.PHONY: install test lint fmt clean

install:
	pip install -e ".[dev]"

test:
	python -m pytest

test-unit:
	python -m pytest tests/unit

test-integration:
	python -m pytest tests/integration

lint:
	ruff check src/ tests/

fmt:
	ruff format src/ tests/

clean:
	rm -rf build/ dist/ *.egg-info .pytest_cache .ruff_cache
	find . -type d -name __pycache__ -exec rm -rf {} +

demo:
	python scripts/demo_paymentsdk_migration.py
