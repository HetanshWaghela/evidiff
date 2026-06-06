FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml .
COPY src/ src/
COPY tests/ tests/
COPY evals/ evals/
RUN pip install --no-cache-dir ".[dev]"

CMD ["python", "-m", "pytest"]
