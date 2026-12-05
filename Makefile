.PHONY: up test

up:
	uv run uvicorn ui.app:app --port 8765

test:
	uv run pytest -q
