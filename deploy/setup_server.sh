#!/usr/bin/env bash
# Oracle Cloud (Ubuntu) serverida botni o'rnatish/yangilash. Bir necha marta ishga tushirsa ham bo'ladi.
# Maxfiy qiymatlar /etc/mtrade.env faylida turadi (bu skript ularni yaratmaydi va ko'rsatmaydi).
set -euo pipefail
REPO=https://github.com/muhaddith11/Trading.git
APP=/home/ubuntu/Trading
DATA=/home/ubuntu/mtrade-data

sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git python3-venv python3-pip >/dev/null

if [ -d "$APP/.git" ]; then
  git -C "$APP" fetch -q origin && git -C "$APP" reset -q --hard origin/main
else
  git clone -q "$REPO" "$APP"
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
mkdir -p "$DATA"

if [ ! -f /etc/mtrade.env ]; then
  echo "DIQQAT: /etc/mtrade.env yo'q — avval uni yarating (TELEGRAM_TOKEN, CHAT_ID, GEMINI_API_KEYS, JOURNAL_PATH)" >&2
  exit 1
fi
sudo chmod 600 /etc/mtrade.env
sudo cp "$APP/deploy/mtrade.service" /etc/systemd/system/mtrade.service
sudo systemctl daemon-reload
sudo systemctl enable -q mtrade
sudo systemctl restart mtrade
sleep 5
systemctl --no-pager --lines=15 status mtrade || true
