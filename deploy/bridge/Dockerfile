FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Yekaterinburg

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .

RUN mkdir -p /var/lib/asterisk-bridge /var/spool/asterisk/monitor

ENTRYPOINT ["asterisk-bridge"]
CMD ["version"]
