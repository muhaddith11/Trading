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
  echo "DIQQAT: /etc/mtrade.env yo'q — avval uni yarating (TELEGRAM_TOKEN, CHAT_ID, AI_PROVIDER, JOURNAL_PATH; deploy/mtrade.env.example ga qarang)" >&2
  exit 1
fi
sudo chmod 600 /etc/mtrade.env
sudo cp "$APP/deploy/mtrade.service" /etc/systemd/system/mtrade.service
sudo systemctl daemon-reload
sudo systemctl enable -q mtrade
sudo systemctl restart mtrade

# Claude bilan yonma-yon sinov: /etc/mtrade-claude.env bo'lsa ikkinchi bot ham ishga tushadi
if [ -f /etc/mtrade-claude.env ]; then
  sudo chmod 600 /etc/mtrade-claude.env
  sudo cp "$APP/deploy/mtrade-claude.service" /etc/systemd/system/mtrade-claude.service
  sudo systemctl daemon-reload
  sudo systemctl enable -q mtrade-claude
  sudo systemctl restart mtrade-claude
fi
# Gemini (faqat SHORT) bilan yonma-yon sinov: /etc/mtrade-gemini.env bo'lsa uchinchi bot ham ishga tushadi
if [ -f /etc/mtrade-gemini.env ]; then
  sudo chmod 600 /etc/mtrade-gemini.env
  sudo cp "$APP/deploy/mtrade-gemini.service" /etc/systemd/system/mtrade-gemini.service
  sudo systemctl daemon-reload
  sudo systemctl enable -q mtrade-gemini
  sudo systemctl restart mtrade-gemini
fi
# AI model boti (gradient boosting, faqat SHORT): /etc/mtrade-model.env va model fayli bo'lsa to'rtinchi bot
if [ -f /etc/mtrade-model.env ]; then
  sudo chmod 600 /etc/mtrade-model.env
  if [ ! -f "$DATA/short_model.pkl" ] && [ -f "$DATA/train_data.npz" ]; then
    "$APP/.venv/bin/python" "$APP/train_short_model.py" "$DATA/train_data.npz" "$DATA/short_model.pkl"
  fi
  sudo cp "$APP/deploy/mtrade-model.service" /etc/systemd/system/mtrade-model.service
  sudo systemctl daemon-reload
  sudo systemctl enable -q mtrade-model
  sudo systemctl restart mtrade-model
fi
sleep 5
systemctl --no-pager --lines=15 status mtrade || true
if [ -f /etc/mtrade-claude.env ]; then systemctl --no-pager --lines=15 status mtrade-claude || true; fi
if [ -f /etc/mtrade-gemini.env ]; then systemctl --no-pager --lines=15 status mtrade-gemini || true; fi
if [ -f /etc/mtrade-model.env ]; then systemctl --no-pager --lines=15 status mtrade-model || true; fi
