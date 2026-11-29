.PHONY: db-up db-down test lint dev seed demo-reset smoke eval-quick eval-full deploy

db-up:        ; docker compose up -d db
db-down:      ; docker compose down
test:         ; cd backend && uv run pytest -q
lint:         ; cd backend && uv run ruff check . && uv run mypy --strict app/domain
dev:          ; cd backend && uv run uvicorn app.main:app --reload --port 8080
seed:         ; cd backend && uv run python -m app.db.seed
demo-reset:   ; cd backend && uv run python -m app.db.seed --reset
smoke:        ; cd backend && uv run python scripts/smoke_live.py
eval-quick:   ; uv run --project backend python eval/run_eval.py --subset quick
eval-full:    ; uv run --project backend python eval/run_eval.py --subset full && uv run --project backend python eval/report.py
deploy:       ; bash infra/deploy.sh
