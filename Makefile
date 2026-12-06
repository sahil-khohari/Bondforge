.PHONY: run smoke local-run test bench api ui build-ui docker-build docker-smoke

IMAGE_NAME ?= bondforge:latest

run: docker-build
	docker run --rm -p 8000:8000 $(IMAGE_NAME)

docker-build:
	docker build -t $(IMAGE_NAME) .

docker-smoke: docker-build
	docker run --rm --entrypoint python $(IMAGE_NAME) -m bondforge.cli

smoke:
	uv run python -m bondforge.cli

local-run: build-ui smoke
	uv run uvicorn bondforge.api:app --host 127.0.0.1 --port 8000

test:
	uv run pytest -v

bench:
	PYTHONPATH=. uv run python -m benchmarks.run_all

api:
	uv run uvicorn bondforge.api:app --host 127.0.0.1 --port 8000

ui:
	cd frontend && npm run dev

build-ui:
	cd frontend && npm run build
