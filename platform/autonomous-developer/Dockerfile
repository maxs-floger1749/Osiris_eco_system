FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OSIRIS_AD_HOME=/var/lib/osiris-autonomous-developer

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY tests ./tests

RUN python -m pip install --no-cache-dir . \
    && python -m unittest discover -s tests -v \
    && mkdir -p /var/lib/osiris-autonomous-developer \
    && chown -R 10001:10001 /var/lib/osiris-autonomous-developer /app

USER 10001:10001
VOLUME ["/var/lib/osiris-autonomous-developer"]
ENTRYPOINT ["python", "-m", "osiris_autonomous_developer"]
CMD ["status"]
