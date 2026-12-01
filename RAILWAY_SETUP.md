# 🚀 BOTNI O'RNATISH QO'LLANMASI

Asosiy bot: `smart_money_futures_ai.py`. Hozirgi asosiy joy — **Oracle Cloud bepul serveri** (pastda
"Oracle Cloud" bo'limi). Railway ham ishlaydi (Procfile: `worker: python smart_money_futures_ai.py`), lekin pullik.

> ⚠️ **Hech qachon** API kalit, token yoki secret qiymatlarini bu faylga yoki repoga yozmang.
> Ular faqat serverdagi `/etc/mtrade.env` da (yoki Railway → Variables'da) turadi.

## 1️⃣ SOZLAMALAR (muhit o'zgaruvchilari)

| Nomi | Majburiy | Izoh |
|---|---|---|
| `TELEGRAM_TOKEN` | ✅ | @BotFather bergan token |
| `CHAT_ID` | ✅ | Sizning Telegram chat ID'ingiz (raqam). Bot buyruqlarni **faqat shu chatdan** qabul qiladi |
| `GEMINI_API_KEYS` | ✅* | Bepul Gemini kalit(lar)i, vergul bilan (aistudio.google.com/apikey). Har biri alohida loyihadan bo'lsa, limit ko'payadi |
| `GEMINI_MODEL` | — | Standart: `gemini-3.1-flash-lite` |
| `CLAUDE_API_KEY` | — | *Gemini kaliti bo'lmasa ishlatiladi (pullik, oyiga ~35–45$) |
| `BINANCE_API_KEY` / `BINANCE_API_SECRET` | — | Kerak emas: narxlar ochiq. Berilsa, haqiqiy balansdan 25% hisoblanadi (faqat **Read** ruxsati!) |
| `PAPER_BALANCE` | — | Binance kaliti bo'lmasa virtual balans (standart `100`, har savdoga 25% = $25) |
| `JOURNAL_PATH` | — | Jurnal fayli (doimiy diskda bo'lsin), masalan `/home/ubuntu/mtrade-data/signals.csv` |
| `ANALYSIS_INTERVAL_MIN` | — | Tahlillar orasidagi daqiqa (standart: `120`) |
| `MAX_AI_CALLS_PER_DAY` | — | Kunlik AI chaqiruvlari chegarasi (standart: `300`) |
| `AI_MIN_INTERVAL_SEC` | — | AI chaqiruvlari orasidagi pauza (Gemini uchun standart `7` — bepul limit daqiqasiga ~10 ta) |

## ☁️ ORACLE CLOUD (BEPUL SERVER)

1. Oracle Cloud'da ro'yxatdan o'ting, Home Region: **Germany Central (Frankfurt)** (Binance AQShni bloklaydi).
2. Compute → Instances → Create: **Ubuntu**, shakl **VM.Standard.E2.1.Micro** yoki **VM.Standard.A1.Flex**
   ("Always Free-eligible" belgisi bor bo'lsin), SSH ochiq kalitni qo'ying.
3. Serverda `/etc/mtrade.env` ni yarating (`deploy/mtrade.env.example` ga qarang), keyin:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/muhaddith11/Trading/main/deploy/setup_server.sh | bash
   ```
   Skript repo'ni oladi, kutubxonalarni o'rnatadi va `mtrade` xizmatini ishga tushiradi (server qayta
   yonganda ham o'zi ishlaydi). Yangilash uchun shu buyruqni qayta ishga tushiring.
4. Holat: `systemctl status mtrade`, loglar: `journalctl -u mtrade -f`.

## 2️⃣ RAILWAY'DA DEPLOY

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
2. Har biri uchun 15m / 1h / 4h RSI, hajm va narx o'zgarishini AI'ga (standart: bepul Gemini) yuboradi.
3. AI LONG/SHORT bersa va ishonch ≥ 75% bo'lsa — Telegram'ga signal yuboradi.
   Entry hozirgi narx, SL −3% / TP +10% kodda hisoblanadi.
4. Pozitsiyani har daqiqada 1 daqiqalik shamlar bo'yicha kuzatadi (qisqa sakrashlar ham o'tkazib yuborilmaydi)
   va SL yoki TP'ga yetganda yopilganini xabar qiladi. Natija komissiya (0.05% + 0.05%) bilan hisoblanadi.
5. Har bir signal va uning natijasi jurnalga (`signals.csv`) yoziladi — pastdagi "AI sinovi"ga qarang.

⚠️ Bot **Binance'ga order yubormaydi** — bu signal/qog'ozda savdo boti. PnL hisob-kitob, haqiqiy pul emas.

Telegram buyruqlari: `/hisobot`, `/jurnal`, `/status`, `/stats`, `/top`, `/stop`, `/help`.

## 📒 AI SINOVI (JURNAL)

Maqsad: AI (Gemini yoki Claude) haqiqatan yaxshi signal beradimi — pulsiz tekshirish.

Backtest (2026-yil may–oktabr, Binance futures) ko'rsatdiki, shu qoidalar bilan (SL 3% / TP 10%, eng volatil
20 coin) **tasodifiy** tanlovda maqsad stopdan oldin **22.8%** hollarda uriladi, zarar qilmaslik uchun esa
**23.8%** kerak. Ya'ni foyda faqat AI tasodifiydan sezilarli yaxshi tanlasa chiqadi.

- `/hisobot` — nechta savdo yopilgan, nechtasi yutgan, ulush va xulosa (kamida 100 ta yopilgan savdodan keyin).
- `/jurnal` — barcha signallar faylini (`signals.csv`) yuboradi, Excel'da ochsa bo'ladi.
- Har kuni 19:00 UTC (Toshkent 00:00) da kunlik hisobot bilan birga sinov holati va jurnal nusxasi keladi.

### Railway'da jurnal yo'qolmasligi uchun: Volume

Railway'da oddiy fayllar har qayta ishga tushishda o'chadi. Jurnal saqlanib qolishi uchun:

1. Railway → loyiha → servis ustida o'ng tugma (yoki `Ctrl/Cmd + K`) → **Add Volume** (yoki **+ New → Volume**).
2. Mount path: `/data`.
3. Redeploy. Bot ishga tushganda xabarida "Jurnal doimiy diskda emas" ogohlantirishi **chiqmasa** — hammasi joyida.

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
