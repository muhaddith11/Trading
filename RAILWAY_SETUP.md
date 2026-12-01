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
4. Pozitsiyani har daqiqada kuzatib, SL yoki TP'ga yetganda yopilganini xabar qiladi.

⚠️ Bot **Binance'ga order yubormaydi** — bu signal/qog'ozda savdo boti. PnL hisob-kitob, haqiqiy pul emas.
Holat xotirada saqlanadi: qayta ishga tushsa ochiq pozitsiyalar va statistika yo'qoladi.

Telegram buyruqlari: `/status`, `/stats`, `/top`, `/stop`, `/help`.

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
