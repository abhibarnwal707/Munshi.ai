.PHONY: db-up db-down test lint dev seed demo-reset smoke eval-quick eval-full deploy

db-up:        ; docker compose up -d db
db-down:      ; docker compose down
test:         ; cd backend && uv run pytest -q
lint:         ; cd backend && uv run ruff check . && uv run mypy --strict app/domain
dev:          ; cd backend && uv run uvicorn app.main:app --reload --port 8080
seed:         ; cd backend && uv run python -m app.db.seed
demo-reset:   ; cd backend && uv run python -m app.db.seed --reset
smoke:        ; cd backend && uv run python scripts/smoke_live.py
eval-quick:   ; uv run --project backend python eval/run_eval.py --subset quick --workers 5 && uv run --project backend python eval/report.py
eval-full:    ; uv run --project backend python eval/tts_gen.py && uv run --project backend python eval/run_eval.py --subset full --snr clean,10,5,0 --workers 6 --label full && uv run --project backend python eval/report.py --write $$(ls -d eval/results/run-*-full | tail -1)
deploy:       ; bash infra/deploy.sh
