#!/usr/bin/env bash
# Запускать ОДИН раз под root:  bash setup-webapp.sh app.example.com
# Создаёт отдельный сайт nginx для Domkapital и получает HTTPS-сертификат.
# Существующие сайты (Dato и др.) не изменяются: добавляется только новый файл.
set -euo pipefail
DOMAIN="${1:?Укажите домен: bash setup-webapp.sh app.example.com}"
PORT="${2:-18431}"
SITE="/etc/nginx/sites-available/domkapital.conf"

[ "$(id -u)" = 0 ] || { echo "Нужен root"; exit 1; }
command -v nginx >/dev/null || { echo "nginx не установлен"; exit 1; }
if ! getent hosts "$DOMAIN" | grep -q "$(curl -s -4 ifconfig.me)"; then
  echo "ВНИМАНИЕ: $DOMAIN пока не указывает на этот сервер. Сначала создайте A-запись в DNS."; exit 1
fi
[ -e "$SITE" ] && { echo "$SITE уже существует, ничего не трогаю"; exit 1; }
if ss -tlnH | awk '{print $4}' | grep -q ":$PORT$"; then
  echo "Порт $PORT уже занят другой программой. Укажите другой: bash setup-webapp.sh $DOMAIN 18432"; exit 1
fi

sed -e "s/__DOMAIN__/$DOMAIN/g" -e "s/__PORT__/$PORT/g" \
  "$(dirname "$0")/nginx-domkapital.conf.template" > "$SITE"
ln -s "$SITE" /etc/nginx/sites-enabled/domkapital.conf
if ! nginx -t; then rm -f /etc/nginx/sites-enabled/domkapital.conf "$SITE"; echo "Конфиг nginx не прошёл проверку, откатил"; exit 1; fi
systemctl reload nginx

command -v certbot >/dev/null || apt-get install -y certbot python3-certbot-nginx
certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
nginx -t && systemctl reload nginx
echo "Готово: https://$DOMAIN"
