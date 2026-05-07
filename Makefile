.PHONY: localstack-up localstack-down deploy-local upload-sample test lint format clean

localstack-up:
	docker compose -f infra/docker-compose.yml up -d

localstack-down:
	docker compose -f infra/docker-compose.yml down

deploy-local:
	python infra/scripts/deploy_local.py

upload-sample:
	python infra/scripts/upload_sample.py

test:
	pytest -q

lint:
	ruff check src tests
	mypy src

format:
	ruff format src tests
	ruff check --fix src tests

clean:
	rm -rf .localstack build dist .pytest_cache .mypy_cache .ruff_cache
