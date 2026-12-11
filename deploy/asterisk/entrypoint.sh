#!/bin/sh
set -e

# Конфиги монтируются read-only в /etc/asterisk; asterisk пишет только в /var.
chown -R asterisk:asterisk /var/spool/asterisk /var/log/asterisk /var/run/asterisk 2>/dev/null || true

exec asterisk -f -U asterisk -G asterisk -vvv
