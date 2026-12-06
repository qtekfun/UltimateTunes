# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Every gate of the iPod package. `uv sync --locked` first. The whole package must be covered
# 100 % (lines and branches): what it writes decides whether a device accepts a library.

.PHONY: check lint types test security

check: lint types test security

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy

test:
	mkdir -p reports
	uv run pytest
	uv run coverage report --include='*/ultimatetunes_ipod/*' --fail-under=100

security:
	uv run bandit -c pyproject.toml -r src tools
	uv run pip-audit --skip-editable
