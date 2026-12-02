.PHONY: install test up down seed eval eval-smoke mcp

install:
	pip install -e ".[dev]"

test:
	pytest -q

up:
	docker compose up -d --build

down:
	docker compose down -v

seed:
	python -m app.seed

eval:
	python -m evals.run_eval

eval-smoke:
	python -m evals.run_eval --limit 5

mcp:
	python -m mcp_server.server
