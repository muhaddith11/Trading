# 🚀 RAILWAY'DA O'RNATISH QOLLANMASI

Asosiy bot: `smart_money_futures_ai.py` (Procfile: `worker: python smart_money_futures_ai.py`).

> ⚠️ **Hech qachon** API kalit, token yoki secret qiymatlarini bu faylga yoki repoga yozmang.
> Ular faqat Railway → Variables'da (yoki mahalliy `.env` faylida, u `.gitignore`da) turadi.

## 1️⃣ RAILWAY VARIABLES

Railway Dashboard → Variables:

| Nomi | Majburiy | Izoh |
|---|---|---|
| `BINANCE_API_KEY` | ✅ | Binance API key (faqat **Read** ruxsati yetadi — bot order yubormaydi; IP cheklovi qo'ying, Withdraw hech qachon yoqilmasin) |
| `BINANCE_API_SECRET` | ✅ | Nomi aynan shunday, `BINANCE_SECRET_KEY` emas |
| `TELEGRAM_TOKEN` | ✅ | @BotFather bergan token |
| `CHAT_ID` | ✅ | Sizning Telegram chat ID'ingiz (raqam). Bot buyruqlarni **faqat shu chatdan** qabul qiladi |
| `CLAUDE_API_KEY` | ✅ | console.anthropic.com dan |
| `ANALYSIS_INTERVAL_MIN` | — | Tahlillar orasidagi daqiqa (standart: `120`) |
| `MAX_CLAUDE_CALLS_PER_DAY` | — | Kunlik Claude chaqiruvlari chegarasi (standart: `300`) |
| `JOURNAL_PATH` | — | Jurnal fayli yo'li. Odatda kerak emas: Volume ulansa, bot o'zi `<volume>/signals.csv` ga yozadi |

## 2️⃣ DEPLOY

GitHub'ga push qilingach Railway o'zi deploy qiladi, yoki Railway → Deployments → "Redeploy".

## 3️⃣ LOGS

Railway → Logs:

```
✅ "Smart Money AI Futures Agent ishga tushdi!"  - BOT ISHLAYAPTI
❌ "Environment variables to'liq emas"           - VARIABLES XATOSI
❌ "Service unavailable from a restricted location" - BINANCE GEOGRAPHY XATOSI
```

### Binance "restricted location"
Binance AQSh va ba'zi davlatlardan ulanishni bloklaydi. Railway → Settings → Region'ni
**EU** yoki **Asia (Singapore)** qiling.

## 📝 QANDAY ISHLAYDI?

1. Bo'sh slot bo'lsa (max 2 pozitsiya), har `ANALYSIS_INTERVAL_MIN` daqiqada (pozitsiya yopilganda — darhol)
   Binance Futures'dagi eng volatil 20 ta USDT juftligini oladi.
2. Har biri uchun 15m / 1h / 4h RSI, hajm va narx o'zgarishini Claude'ga yuboradi.
3. Claude LONG/SHORT bersa va ishonch ≥ 75% bo'lsa — Telegram'ga signal yuboradi.
   Entry hozirgi narx, SL −3% / TP +10% kodda hisoblanadi.
4. Pozitsiyani har daqiqada 1 daqiqalik shamlar bo'yicha kuzatadi (qisqa sakrashlar ham o'tkazib yuborilmaydi)
   va SL yoki TP'ga yetganda yopilganini xabar qiladi. Natija komissiya (0.05% + 0.05%) bilan hisoblanadi.
5. Har bir signal va uning natijasi jurnalga (`signals.csv`) yoziladi — pastdagi "Claude sinovi"ga qarang.

⚠️ Bot **Binance'ga order yubormaydi** — bu signal/qog'ozda savdo boti. PnL hisob-kitob, haqiqiy pul emas.

Telegram buyruqlari: `/hisobot`, `/jurnal`, `/status`, `/stats`, `/top`, `/stop`, `/help`.

## 📒 CLAUDE SINOVI (JURNAL)

Maqsad: Claude haqiqatan yaxshi signal beradimi — pulsiz tekshirish.

Backtest (2026-yil may–oktabr, Binance futures) ko'rsatdiki, shu qoidalar bilan (SL 3% / TP 10%, eng volatil
20 coin) **tasodifiy** tanlovda maqsad stopdan oldin **22.8%** hollarda uriladi, zarar qilmaslik uchun esa
**23.8%** kerak. Ya'ni foyda faqat Claude tasodifiydan sezilarli yaxshi tanlasa chiqadi.

- `/hisobot` — nechta savdo yopilgan, nechtasi yutgan, ulush va xulosa (kamida 100 ta yopilgan savdodan keyin).
- `/jurnal` — barcha signallar faylini (`signals.csv`) yuboradi, Excel'da ochsa bo'ladi.
- Har kuni 19:00 UTC (Toshkent 00:00) da kunlik hisobot bilan birga sinov holati va jurnal nusxasi keladi.

### Jurnal yo'qolmasligi uchun: Railway Volume

Railway'da oddiy fayllar har qayta ishga tushishda o'chadi. Jurnal saqlanib qolishi uchun:

1. Railway → loyiha → servis ustida o'ng tugma (yoki `Ctrl/Cmd + K`) → **Add Volume** (yoki **+ New → Volume**).
2. Mount path: `/data`.
3. Redeploy. Bot ishga tushganda xabarida "Volume ulanmagan" ogohlantirishi **chiqmasa** — hammasi joyida.

Volume ulanganda Railway `RAILWAY_VOLUME_MOUNT_PATH` ni o'zi qo'yadi va bot jurnalni `/data/signals.csv` ga
yozadi. Bot qayta ishga tushsa, savdolar va ochiq pozitsiyalar shu fayldan tiklanadi, to'xtab turgan vaqtda
SL/TP urilgan bo'lsa ham daqiqalik shamlardan topiladi.

## 🛠️ LOCALHOST'DA TEST QILISH

```bash
# .env fayli (git'ga tushmaydi) yoki shell'da export qiling
export BINANCE_API_KEY=...
export BINANCE_API_SECRET=...
export TELEGRAM_TOKEN=...
export CHAT_ID=...
export CLAUDE_API_KEY=...

pip install -r requirements.txt
python smart_money_futures_ai.py
```
