FROM python:3.13.13-slim AS builder

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
     build-essential default-libmysqlclient-dev gcc \
 && pip install --no-cache-dir pip==24.0 poetry==2.1.1

WORKDIR /app

COPY pyproject.toml poetry.lock README.md LICENSE /app/

ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"
ENV POETRY_VIRTUALENVS_CREATE=false

RUN python -m venv "$VIRTUAL_ENV" \
 && poetry install --no-interaction --no-ansi --no-root --only main


FROM builder AS dev-builder

RUN poetry install --no-interaction --no-ansi --no-root --with dev


FROM python:3.13.13-slim AS runtime-base

RUN apt-get update \
 && apt-get install -y --no-install-recommends default-libmysqlclient-dev \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 appuser

WORKDIR /app

COPY --chown=appuser:appuser . /app/

RUN mkdir -p /app/media /app/static \
 && chown appuser:appuser /app/media /app/static

USER appuser

ENV PYTHONUNBUFFERED=1
ENV DJANGO_ENV=production
ENV PYTHONPATH=/app
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"

EXPOSE 8000

CMD ["gunicorn", "fund_raising.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]


FROM runtime-base AS runtime

COPY --from=builder --chown=appuser:appuser /opt/venv /opt/venv


FROM runtime-base AS development

ENV DJANGO_ENV=development

COPY --from=dev-builder --chown=appuser:appuser /opt/venv /opt/venv
