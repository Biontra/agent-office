.PHONY: up test once

up:
	uv run uvicorn ui.app:app --port 8765

test:
	uv run pytest -q

once:  # tek zamanlayıcı tiki (demo)
	uv run python -c "from datetime import datetime; from pathlib import Path; from office.scheduler import tick; from office.store import Store; from office.config import load_office; o=load_office(); print(tick(datetime.now(), office_dir=Path('.'), store=Store(Path(o.get('db_path','memory/office.db')))))"
