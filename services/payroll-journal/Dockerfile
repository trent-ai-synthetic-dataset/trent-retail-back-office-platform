FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system app && useradd --system --gid app --home-dir /app app \
    && mkdir -p /app /var/lib/payroll-journal \
    && chown app:app /app /var/lib/payroll-journal

WORKDIR /app

COPY pyproject.toml ./
COPY payroll_journal ./payroll_journal
COPY cost_centres.json ./cost_centres.json
RUN pip install .

USER app
VOLUME ["/var/lib/payroll-journal"]
EXPOSE 8080

ENTRYPOINT ["payroll-journal"]
CMD ["loop"]
