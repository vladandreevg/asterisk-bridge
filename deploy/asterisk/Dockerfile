# Asterisk 24 LTS из пакетов Debian sid.
# В bookworm/trixie пакет asterisk отсутствует, в sid — 1:24.0.0 (см. packages.debian.org).
# Для продакшена версия фиксируется digest'ом базового образа или сборкой из tarball.
FROM debian:sid-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=Asia/Yekaterinburg

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      asterisk \
      tzdata \
 && rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5060/udp 5060/tcp 5038 8088
ENTRYPOINT ["/entrypoint.sh"]
