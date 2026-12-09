import os
import csv
import math
import time
import json
import html
import logging
import requests
import threading
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import anthropic
from binance.client import Client
from binance.exceptions import BinanceAPIException

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

API_KEY = os.environ.get('BINANCE_API_KEY')
API_SECRET = os.environ.get('BINANCE_API_SECRET')
TELEGRAM_TOKEN = os.environ.get('TELEGRAM_TOKEN')
CHAT_ID = os.environ.get('CHAT_ID')
CLAUDE_API_KEY = os.environ.get('CLAUDE_API_KEY')

# Bepul AI: Google Gemini. Bir nechta kalitni vergul bilan berish mumkin — birining limiti tugasa keyingisiga o'tadi.
GEMINI_API_KEYS = [k.strip() for k in (os.environ.get('GEMINI_API_KEYS') or os.environ.get('GEMINI_API_KEY') or '').split(',') if k.strip()]
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-3.1-flash-lite')
# Pullik AI: Claude. Model va fikrlash darajasi (low | medium | high) muhit o'zgaruvchisi bilan o'zgaradi.
CLAUDE_MODEL = os.environ.get('CLAUDE_MODEL', 'claude-haiku-5-5')
CLAUDE_EFFORT = os.environ.get('CLAUDE_EFFORT', 'medium')
# AI_PROVIDER (gemini | claude | rule) berilmasa: Gemini kaliti bo'lsa Gemini, aks holda Claude
AI_PROVIDER = (os.environ.get('AI_PROVIDER') or ('gemini' if GEMINI_API_KEYS else 'claude')).strip().lower()
if AI_PROVIDER == 'qoida':
    AI_PROVIDER = 'rule'
# Qoida rejimi (AI_PROVIDER=rule): AI ishlatilmaydi, faqat SHORT: sakrayotgan coinda soat boshigacha oxirgi
# 5 daqiqada bozor narxidagi xarid/sotuv hajmi nisbati ≤ 0.743 bo'lsa (sotuvchilar ustun), SHORT 3% stop /
# 10% maqsad. Dastlabki tadqiqotda 27–30% yutgan, lekin u xato edi: arxivdagi nisbat (metrics, create_time = t)
# kirishdan KEYINGI 5 daqiqani ko'rgan. Jonli bot ko'radigan nisbat bilan (2026-12-07 qayta tekshiruv,
# trading-backtest/NATIJALAR_7.md, ~94 ming holat, 2025-11..2026-11) qoida 23–24% yutadi, har savdo
# −0.8…−1.6% marjaga — tasodifiy SHORT bilan bir xil, ustunlik yo'q. LONG esa hech bir davrda ishlamagan.
# AI model rejimi (AI_PROVIDER=model): qoida botidek har 2 soatda TOP 20, faqat SHORT, lekin qarorni tarixdan
# o'zi o'rgangan model (gradient boosting, train_short_model.py) qiladi: TP stopdan oldin urilish ehtimoli
# o'qitish ma'lumotidagi eng yaxshi 5% chegarasidan yuqori bo'lsa SHORT. Jonli nisbat bilan qayta o'qitilgan;
# ko'rilmagan davrlarda 30–32% yutish, har savdo −0.8% va +1.1% — foyda isbotlanmagan (NATIJALAR_7.md).
MODEL_MODE = AI_PROVIDER == 'model'
RULE_MODE = AI_PROVIDER in ('rule', 'model')     # 2 soatlik nuqtalar, faqat SHORT, AI chaqirilmaydi
TAKER_EDGE = float(os.environ.get('TAKER_EDGE', '0.743'))
RULE_EVERY_HOURS = 2       # tekshiruv nuqtalari: 00, 02, 04 … UTC (tadqiqotdagidek)
RULE_WAIT_MIN = 10         # 5 daqiqalik sham kechiksa, nuqtadan keyin shuncha daqiqagacha qayta so'raladi
RULE_SLOT_DELAY_SEC = 4    # bot nuqtadan shuncha soniya keyin uyg'onadi: sham hajmi to'liq bo'lishiga vaqt
# (o'lchov, 3×20 coin: +2 s da 6 tasida nisbat 1% dan ko'p farq qilgan (6.5% gacha), +3 s da 2 tasida, +4 s da 0)
# Kirish tezligi muhim: 1 daqiqalik shamlar bilan sinovda soat boshidan +1 daqiqa kechikib kirish bir
# savdoning o'rtacha natijasini ~0.7% (marjaga) kamaytirdi, +2 daqiqa — foydani yo'q qildi.
# (Bu ham yuqoridagi xatoning izi: signal kirishdan keyingi sotuvlarni ko'rgani uchun tez kirish muhim tuyulgan.)
# Soniyalik savdolarda (oxirgi 2 kun, 122 signal) birinchi daqiqadagi tushishning ~25–40% i 5–10 s da bo'lgan.
RULE_HISTORY_WIN = "23–24%"
RULE_HISTORY_PCT = 23      # Gemini'ga beriladigan tarixiy asos (shu qoida bilan SHORT yutish ulushi, %, jonli nisbat)
# Qoida botiga Gemini ikkinchi fikr beradi (GEMINI_API_KEYS bo'lsa; RULE_GEMINI=0 — o'chiq).
# GEMINI_FILTER=0 (standart): fikr faqat yoziladi, savdo baribir ochiladi — 2–3 haftada Gemini foyda
# beradimi, solishtirib ko'rish uchun. GEMINI_FILTER=1: Gemini «KIRMA» desa savdo ochilmaydi.
RULE_GEMINI = (AI_PROVIDER == 'rule' and bool(GEMINI_API_KEYS)
               and os.environ.get('RULE_GEMINI', '1').strip() != '0')
GEMINI_FILTER = RULE_GEMINI and os.environ.get('GEMINI_FILTER', '0').strip() == '1'
GEMINI_DIGEST_HOURS = float(os.environ.get('GEMINI_DIGEST_HOURS', '5'))   # Gemini fikrlari xabari shuncha soatda bir
# Bozor filtri (2026-12-07, trading-backtest/market_state.py; qayta tekshiruv btc_filter_honest.py — jonli nisbat).
# BTC oxirgi 24 soatda tushgan bo'lsa, sakrayotgan coinlarga SHORT biroz yomonroq ishlagan: hamma SHORT
# 21.6–23.4% / −1.6…−2.3% savdoga, BTC ko'tarilganda 23.4–24.2% / −1.0…−1.4% (uchala davrda). Filtr zararni
# kamaytiradi, lekin foydaga chiqarmaydi. (Dastlabki +1.94→+2.80% kabi raqamlar xatoli nisbat bilan edi.)
# MARKET_FILTER=0 — filtr o'chiq; MARKET_BTC24_MIN — chegara, % (standart 0: BTC ko'tarilgan bo'lsa).
MARKET_FILTER = AI_PROVIDER == 'rule' and os.environ.get('MARKET_FILTER', '1').strip() != '0'
MARKET_BTC24_MIN = float(os.environ.get('MARKET_BTC24_MIN', '0'))
MODEL_PATH = os.environ.get('MODEL_PATH', 'short_model.pkl')
MODEL_HISTORY_WIN = "30–32%"   # ko'rilmagan davrlarda (2025-11..2026-04, 2026-09..11), jonli nisbat bilan; har savdo −0.8% va +1.1% — foyda isbotlanmagan (trading-backtest/NATIJALAR_7.md)
AI_MODEL = {'gemini': GEMINI_MODEL, 'claude': CLAUDE_MODEL, 'model': "gradient boosting"}.get(
    AI_PROVIDER, f"xarid/sotuv ≤ {TAKER_EDGE}")


def _claude_name(model):
    for family in ('haiku', 'sonnet', 'opus', 'fable'):
        if family in model:
            return f"Claude {family.capitalize()}"
    return "Claude"


AI_NAME = {'gemini': 'Gemini', 'rule': 'SHORT qoidasi', 'model': 'AI model'}.get(AI_PROVIDER) or _claude_name(CLAUDE_MODEL)
# ONLY_SHORT=1 (AI botlarida): AI faqat SHORT yoki HOLD bera oladi, LONG ochilmaydi
# (tadqiqotda LONG hech bir davrda ishlamagan). Qoida boti baribir faqat SHORT ochadi.
ONLY_SHORT = not RULE_MODE and os.environ.get('ONLY_SHORT', '0').strip() == '1'
if ONLY_SHORT:
    AI_NAME += ' SHORT'
OPEN_ACTIONS = ('SHORT',) if ONLY_SHORT else ('LONG', 'SHORT')
AI_CALLER = 'Gemini' if RULE_MODE else AI_NAME   # chaqiriladigan AI nomi (qoida botida — ikkinchi fikr beruvchi)

# Bir chatga ikki bot (masalan Gemini va Claude) yozganda xabar boshida qaysi AI ekani ko'rinadi
BOT_TAG = os.environ.get('BOT_TAG', AI_NAME).strip()
# Bitta Telegram token bilan buyruqlarni faqat bitta jarayon o'qiy oladi (aks holda Telegram 409 xato beradi).
# Yonma-yon ishlaydigan ikkinchi bot uchun TELEGRAM_COMMANDS=0 — u faqat xabar yuboradi.
TELEGRAM_COMMANDS = os.environ.get('TELEGRAM_COMMANDS', '1').strip() != '0'
# /hisobot, /status va /jurnal boshqa AI jurnallarini ham ko'rsatadi: "Nomi=/yo'l/fayl.csv;Nomi2=/yo'l2.csv"
COMPARE_JOURNALS = [(name.strip(), path.strip()) for name, _, path in
                    (item.partition('=') for item in (os.environ.get('COMPARE_JOURNALS') or '').split(';'))
                    if name.strip() and path.strip()]

# Binance kalitlari ixtiyoriy: bot order yubormaydi, narxlar esa ochiq. Kalit bo'lmasa — qog'oz rejimi:
# har savdo PAPER_BALANCE ning 25% i bilan hisoblanadi (haqiqiy balans o'qilmaydi).
PAPER_MODE = not (API_KEY and API_SECRET)
PAPER_BALANCE = float(os.environ.get('PAPER_BALANCE', '100'))

TOP_N = 20
LEVERAGE = 4
STOP_LOSS_PERCENT = 3
TAKE_PROFIT_PERCENT = 10
CONFIDENCE_THRESHOLD = 75
BALANCE_PERCENT = 0.25  # Har savdoga balansning 25%
# Bir vaqtda ochiq pozitsiyalar chegarasi: AI botda 2 ta; qoida botida har bir mos holat sinaladi
# (tadqiqotdagidek), faqat bitta coinga ikkinchi marta kirilmaydi
MAX_POSITIONS = int(os.environ.get('MAX_POSITIONS') or ('100' if RULE_MODE else '2'))

# Stopga urilgan coinga shuncha soat qayta kirilmaydi (0 — o'chiq). AI oldingi savdoni eslamaydi: stopdan keyin
# darhol qayta so'ralsa, raqamlar deyarli o'zgarmagani uchun yana SHORT deydi (2026-12-09: EDEN'ga 7 daqiqada 4 marta)
SL_COOLDOWN_HOURS = float(os.environ.get('SL_COOLDOWN_HOURS') or '0')

# AI chaqiruvlarini cheklash (muhit o'zgaruvchilari orqali o'zgartirsa bo'ladi)
ANALYSIS_INTERVAL_MIN = int(os.environ.get('ANALYSIS_INTERVAL_MIN', '120'))       # bo'sh slot bo'lsa ham, tahlillar orasida kamida shuncha daqiqa
MAX_AI_CALLS_PER_DAY = int(os.environ.get('MAX_AI_CALLS_PER_DAY') or os.environ.get('MAX_CLAUDE_CALLS_PER_DAY') or '300')  # kunlik chegara (UTC kun)
CREDIT_PAUSE_MIN = 60   # kredit/bepul limit tugasa, shuncha daqiqa AI'ga murojaat qilinmaydi
# Bepul Gemini daqiqasiga ~10 so'rov qabul qiladi: chaqiruvlar orasida kamida shuncha soniya
AI_MIN_INTERVAL_SEC = float(os.environ.get('AI_MIN_INTERVAL_SEC', '7' if AI_PROVIDER == 'gemini' or RULE_GEMINI else '0'))

# AI sinovi: har bir signal va natijasi jurnalga (CSV) yoziladi.
# Fayl doimiy diskda tursa (JOURNAL_PATH yoki Railway Volume), bot qayta ishga tushganda yo'qolmaydi.
FEE_RATE = 0.0005          # Binance taker komissiyasi: kirishda va chiqishda
BASELINE_WIN_PCT = 22.8    # backtest (2026-05..10): tasodifiy tanlovda maqsad stopdan oldin urilish ulushi, %
BREAKEVEN_WIN_PCT = (STOP_LOSS_PERCENT + 200 * FEE_RATE) / (TAKE_PROFIT_PERCENT + STOP_LOSS_PERCENT) * 100  # ≈23.8
MIN_SAMPLE = 100           # xulosa qilish uchun kamida shuncha yopilgan savdo
_VOLUME_DIR = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')   # Railway Volume ulansa o'zi qo'yadi
JOURNAL_PATH = os.environ.get('JOURNAL_PATH') or (os.path.join(_VOLUME_DIR, 'signals.csv') if _VOLUME_DIR else 'signals.csv')
JOURNAL_PERSISTENT = bool(os.environ.get('JOURNAL_PATH') or _VOLUME_DIR)
# xarid_sotuv — qoida boti kirgan paytdagi nisbat; stop_ijro_taxminiy — stop haqiqiy birjada qaysi narxda
# bajarilishi mumkinligi (stop urilgan soniyadagi savdolardan taxmin). Eski jurnallarda bu ustunlar yo'q.
# gemini_qaror/ehtimol/sabab — qoida botida Gemini'ning ikkinchi fikri (SHORT yoki KIRMA, TP ehtimoli %).
JOURNAL_FIELDS = ["id", "ochilgan_utc", "coin", "yonalish", "ishonch", "kirish", "stop", "maqsad", "marja_usdt",
                  "holat", "yopilgan_utc", "chiqish", "natija_marjaga_foiz", "sabab", "xarid_sotuv",
                  "stop_ijro_taxminiy", "gemini_qaror", "gemini_ehtimol", "gemini_sabab", "btc_24soat_foiz"]
JOURNAL_LOCK = threading.Lock()

if AI_PROVIDER not in ('gemini', 'claude', 'rule', 'model'):
    logger.error(f"❌ AI_PROVIDER noto'g'ri: {AI_PROVIDER!r} (gemini, claude, rule yoki model bo'lishi kerak)")
    exit(1)
# AI model: {'model', 'features', 'threshold', 'trained_utc', 'period', 'n', 'sklearn'} (train_short_model.py)
SHORT_MODEL = None
if MODEL_MODE:
    try:
        import pickle
        import numpy as np
        with open(MODEL_PATH, 'rb') as _f:
            SHORT_MODEL = pickle.load(_f)
    except Exception as e:
        logger.error(f"❌ Model fayli o'qilmadi ({MODEL_PATH}): {e}")
        exit(1)
_AI_KEY_VAR = {'gemini': 'GEMINI_API_KEYS', 'claude': 'CLAUDE_API_KEY'}.get(AI_PROVIDER)
_AI_KEY = {'gemini': GEMINI_API_KEYS, 'claude': CLAUDE_API_KEY}.get(AI_PROVIDER, True)   # qoida rejimiga kalit kerak emas
if not all([TELEGRAM_TOKEN, CHAT_ID]) or not _AI_KEY:
    need = "TELEGRAM_TOKEN, CHAT_ID" + (f" va {_AI_KEY_VAR}" if _AI_KEY_VAR else "")
    logger.error(f"❌ Environment variables to'liq emas! Kerak: {need}")
    exit(1)

# SDK o'zi 429/5xx/uzilishda 2 marta qayta urinadi
CLAUDE_CLIENT = (anthropic.Anthropic(api_key=CLAUDE_API_KEY, timeout=90.0, max_retries=2)
                 if AI_PROVIDER == 'claude' else None)

try:
    client = Client(API_KEY, API_SECRET)   # kalitsiz ham ishlaydi: narx va shamlar ochiq ma'lumot
    mode = "qog'oz rejimi, kalitsiz" if PAPER_MODE else "balans o'qiladi"
    logger.info(f"✅ Binance Futures ulanish muvaffaqiyatli ({mode})")
except Exception as e:
    logger.error(f"❌ Binance xatosi: {e}")
    exit(1)

TRADES = []
ACTIVE_POSITIONS = {}
BOT_RUNNING = True
LAST_REPORT_DATE = None
TELEGRAM_OFFSET = 0
LAST_ANALYSIS_TIME = None
AI_CALLS_DATE = None
AI_CALLS_TODAY = 0
AI_LIMIT_NOTIFIED = False
AI_PAUSED_UNTIL = None
AI_LAST_CALL = 0.0
AI_QUOTA_NOTIFIED_DATE = None
GEMINI_KEY_INDEX = 0
RULE_SLOT = None        # qoida boti oxirgi marta ko'rgan 2 soatlik nuqta (ms)
RULE_PENDING = []       # shu nuqtada 5 daqiqalik ma'lumoti hali chiqmagan coinlar
RULE_MARKET = {}        # bozor holati: {'slot': nuqta ms, 'btc24': BTC ning oxirgi 24 soatdagi o'zgarishi, %}
GEMINI_DIGEST = []      # hali yuborilmagan Gemini fikrlari: (nuqta ms, coin, fikr)
GEMINI_DIGEST_AT = None # oxirgi Gemini xabari vaqti (UTC)


# ─── TELEGRAM ────────────────────────────────────────────────────────────────

def send_telegram(msg, chat_id=None):
    if BOT_TAG:
        msg = f"<b>[{html.escape(BOT_TAG)}]</b>\n{msg.strip()}"
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={
            "chat_id": chat_id or CHAT_ID,
            "text": msg,
            "parse_mode": "HTML"
        }, timeout=10)
    except Exception as e:
        logger.error(f"❌ Telegram xatosi: {e}")


def send_telegram_file(path, caption, chat_id=None, tag=True):
    if tag and BOT_TAG:
        caption = f"[{BOT_TAG}] {caption}"
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendDocument"
        with open(path, 'rb') as f:
            requests.post(url, data={"chat_id": chat_id or CHAT_ID, "caption": caption},
                          files={"document": (os.path.basename(path), f)}, timeout=30)
    except Exception as e:
        logger.error(f"❌ Telegram fayl yuborish xatosi: {e}")


def get_telegram_updates():
    global TELEGRAM_OFFSET
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates"
        resp = requests.get(url, params={"offset": TELEGRAM_OFFSET, "timeout": 5}, timeout=10)
        if resp.status_code == 200:
            return resp.json().get("result", [])
    except Exception:
        pass
    return []


def handle_command(text, chat_id):
    text = text.strip().lower()

    if text == "/status":
        parts = [positions_text(AI_NAME, list(ACTIVE_POSITIONS.values()))]
        for name, trades in compare_trades():
            parts.append(positions_text(name, [t for t in trades or [] if t['status'] == 'OPEN']))
        send_telegram("\n\n".join(parts), chat_id)

    elif text == "/stats":
        closed = [t for t in TRADES if t.get('status') == 'CLOSED']
        if not closed:
            send_telegram("📭 Hali yopilgan savdo yo'q", chat_id)
        else:
            wins = [t for t in closed if t['pnl'] > 0]
            losses = [t for t in closed if t['pnl'] <= 0]
            total_pnl = sum(t['pnl'] for t in closed)
            win_rate = len(wins) / len(closed) * 100
            msg = f"""📈 <b>{AI_NAME} — statistika</b>
{'━' * 30}
📊 Jami savdolar: {len(closed)}
✅ Wins: {len(wins)} | ❌ Losses: {len(losses)}
🎯 Win Rate: {win_rate:.1f}%
💰 Jami PnL: ${total_pnl:+,.2f}
📌 Ochiq: {len(ACTIVE_POSITIONS)} position"""
            send_telegram(msg, chat_id)

    elif text == "/stop":
        global BOT_RUNNING
        BOT_RUNNING = False
        send_telegram("🛑 Bot to'xtatilmoqda...", chat_id)

    elif text == "/top":
        symbols = get_volatile_symbols(TOP_N)
        msg = f"🔥 <b>Hozirgi TOP {TOP_N} volatile coinlar:</b>\n\n"
        msg += "\n".join([f"• {s}" for s in symbols])
        send_telegram(msg, chat_id)

    elif text == "/hisobot":
        send_telegram(journal_report(), chat_id)

    elif text == "/jurnal":
        if os.path.exists(JOURNAL_PATH):
            send_telegram_file(JOURNAL_PATH, "📒 Signallar jurnali (Excel'da ochsa bo'ladi)", chat_id)
        else:
            send_telegram("📭 Jurnal hali bo'sh: birorta signal bo'lmagan", chat_id)
        for name, path in COMPARE_JOURNALS:
            if os.path.exists(path):
                send_telegram_file(path, f"[{name}] 📒 Signallar jurnali", chat_id, tag=False)
            else:
                send_telegram(f"📭 {html.escape(name, quote=False)} jurnali hali bo'sh: birorta signal bo'lmagan", chat_id)

    elif text == "/help":
        everyone = " (barcha AI'lar)" if COMPARE_JOURNALS else ""
        msg = f"""🤖 <b>Bot buyruqlari:</b>
━━━━━━━━━━━━━━━━━━━━━
/hisobot — AI sinovi{everyone}: necha marta yutdi, xulosa
/jurnal  — signallar fayli{everyone}
/status  — ochiq pozitsiyalar{everyone}
/stats   — {AI_NAME} umumiy statistikasi
/top     — hozirgi top coinlar
/stop    — {AI_NAME} botini to'xtatish
/help    — yordam"""
        send_telegram(msg, chat_id)


def positions_text(name, positions):
    """Ochiq pozitsiyalar va hozirgi foyda/zarari"""
    if not positions:
        return f"📭 <b>{html.escape(name, quote=False)}</b>: ochiq pozitsiya yo'q"
    msg = f"📊 <b>{html.escape(name, quote=False)} — ochiq pozitsiyalar:</b>\n" + "━" * 30 + "\n"
    for pos in positions:
        sym = pos['symbol']
        try:
            ticker = client.futures_symbol_ticker(symbol=sym)
            cur = float(ticker['price'])
            entry = pos['entry_price']
            pnl_pct = price_change_pct(pos, cur)
            pnl_amt = position_pnl_usd(pos, pnl_pct)
            emoji = "🟢" if pnl_amt > 0 else "🔴"
            msg += f"{emoji} <b>{sym}</b> ({pos['type']})\n"
            msg += f"   Entry: ${entry:,.4f} → Hozir: ${cur:,.4f}\n"
            msg += f"   PnL: {pnl_pct:+.2f}% (${pnl_amt:+,.2f})\n\n"
        except Exception:
            msg += f"📌 {sym} ({pos['type']}) - ma'lumot olib bo'lmadi\n\n"
    return msg.rstrip()


def telegram_listener():
    global TELEGRAM_OFFSET
    logger.info("📱 Telegram listener ishga tushdi")
    while BOT_RUNNING:
        try:
            updates = get_telegram_updates()
            for update in updates:
                TELEGRAM_OFFSET = update['update_id'] + 1
                msg = update.get('message', {})
                text = msg.get('text', '')
                chat_id = str(msg.get('chat', {}).get('id', ''))
                if chat_id != str(CHAT_ID):
                    continue  # buyruqlar faqat egasining chatidan qabul qilinadi
                if text.startswith('/'):
                    handle_command(text, chat_id)
            time.sleep(2)
        except Exception as e:
            logger.error(f"❌ Telegram listener xatosi: {e}")
            time.sleep(5)


# ─── MARKET ──────────────────────────────────────────────────────────────────

def get_free_balance():
    """Binance Futures'dagi bo'sh USDT balansini olish (qog'oz rejimida — o'zgarmas virtual balans)"""
    if PAPER_MODE:
        return PAPER_BALANCE
    try:
        account = client.futures_account_balance()
        for asset in account:
            if asset['asset'] == 'USDT':
                balance = float(asset['availableBalance'])
                logger.info(f"💰 Bo'sh balans: ${balance:.2f} USDT")
                return balance
        return 0
    except Exception as e:
        logger.error(f"❌ Balans olish xatosi: {e}")
        return 0


_CRYPTO_PERPS = {'symbols': set(), 'at': 0.0}


def crypto_perpetuals():
    """Faqat oddiy kripto doimiy futures (.P): USDT-M, PERPETUAL, asosi COIN, savdo ochiq.
    Aksiya/oltin/forex (TRADIFI_PERPETUAL), indekslar, premarket va
    o'chirilayotgan coinlar kirmaydi. Ro'yxat 6 soatda bir yangilanadi."""
    if not _CRYPTO_PERPS['symbols'] or time.monotonic() - _CRYPTO_PERPS['at'] > 6 * 3600:
        try:
            info = client.futures_exchange_info()
            symbols = {
                s['symbol'] for s in info.get('symbols', [])
                if s.get('contractType') == 'PERPETUAL'
                and s.get('underlyingType') == 'COIN'
                and s.get('status') == 'TRADING'
                and s.get('quoteAsset') == 'USDT'
            }
            if not symbols:
                raise ValueError("bo'sh ro'yxat")
            _CRYPTO_PERPS['symbols'] = symbols
            _CRYPTO_PERPS['at'] = time.monotonic()
        except Exception as e:
            if not _CRYPTO_PERPS['symbols']:
                raise
            logger.warning(f"⚠️ Kripto ro'yxatini yangilab bo'lmadi, eskisi ishlatiladi: {e}")
    return _CRYPTO_PERPS['symbols']


def get_volatile_symbols(n=TOP_N, fallback=True):
    """24 soatlik o'zgarishi (±) eng katta, hajmi $5M dan ortiq kripto futures.
    Xato bo'lsa: fallback=True — yirik 5 coin, False — bo'sh ro'yxat (qoida boti tasodifiy coinga kirmasin)."""
    try:
        allowed = crypto_perpetuals()
        tickers = client.futures_ticker()
        usdt_pairs = [
            t for t in tickers
            if t['symbol'] in allowed
            and float(t['quoteVolume']) > 5_000_000
        ]
        usdt_pairs.sort(key=lambda x: abs(float(x['priceChangePercent'])), reverse=True)
        symbols = [t['symbol'] for t in usdt_pairs[:n]]
        logger.info(f"🔥 Top {n} volatile: {', '.join(symbols)}")
        return symbols
    except Exception as e:
        logger.error(f"❌ Volatile symbols xatosi: {e}")
        return ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"] if fallback else []


def calculate_rsi(prices, period=14):
    if len(prices) < period:
        return 50
    deltas = [prices[i] - prices[i-1] for i in range(1, len(prices))]
    seed = deltas[:period]
    up = sum(x for x in seed if x > 0) / period
    down = -sum(x for x in seed if x < 0) / period
    if down == 0:
        return 100
    rs = up / down
    rsi = 100 - (100 / (1 + rs))
    for i in range(period, len(deltas)):
        delta = deltas[i]
        up = (up * 13 + (delta if delta > 0 else 0)) / 14
        down = (down * 13 + (-delta if delta < 0 else 0)) / 14
        rs = up / down if down != 0 else 0
        rsi = 100 - (100 / (1 + rs))
    return rsi


def get_market_data(symbol):
    try:
        ticker = client.futures_symbol_ticker(symbol=symbol)
        current_price = float(ticker['price'])

        # RSI(14) to'g'ri chiqishi uchun har timeframe'dan 50 ta sham olinadi
        # (oldin 4h uchun 12 ta olinardi va RSI doim 50 qaytardi)
        # 1h ma'lumot
        klines_1h = client.futures_klines(symbol=symbol, interval='1h', limit=50)
        closes_1h = [float(k[4]) for k in klines_1h]
        highs_1h = [float(k[2]) for k in klines_1h]
        lows_1h = [float(k[3]) for k in klines_1h]
        volumes_1h = [float(k[7]) for k in klines_1h]

        # 15m ma'lumot
        klines_15m = client.futures_klines(symbol=symbol, interval='15m', limit=50)
        closes_15m = [float(k[4]) for k in klines_15m]
        volumes_15m = [float(k[7]) for k in klines_15m]

        # 4h ma'lumot
        klines_4h = client.futures_klines(symbol=symbol, interval='4h', limit=50)
        closes_4h = [float(k[4]) for k in klines_4h]
        highs_4h = [float(k[2]) for k in klines_4h]
        lows_4h = [float(k[3]) for k in klines_4h]
        volumes_4h = [float(k[7]) for k in klines_4h]

        avg_vol_1h = sum(volumes_1h[-4:]) / 4
        avg_vol_15m = sum(volumes_15m[-4:]) / 4
        avg_vol_4h = sum(volumes_4h[-3:]) / 3
        vol_spike_1h = volumes_1h[-1] / avg_vol_1h if avg_vol_1h > 0 else 1
        vol_spike_15m = volumes_15m[-1] / avg_vol_15m if avg_vol_15m > 0 else 1
        vol_spike_4h = volumes_4h[-1] / avg_vol_4h if avg_vol_4h > 0 else 1

        return {
            "symbol": symbol,
            "current_price": current_price,
            "highest_high_4h": max(highs_4h[-3:]),
            "lowest_low_4h": min(lows_4h[-3:]),
            "price_change_15m": ((closes_15m[-1] - closes_15m[-2]) / closes_15m[-2]) * 100 if closes_15m[-2] != 0 else 0,
            "price_change_1h": ((closes_1h[-1] - closes_1h[-2]) / closes_1h[-2]) * 100 if closes_1h[-2] != 0 else 0,
            "price_change_4h": ((closes_4h[-1] - closes_4h[-2]) / closes_4h[-2]) * 100 if closes_4h[-2] != 0 else 0,
            "rsi_15m": calculate_rsi(closes_15m),
            "rsi_1h": calculate_rsi(closes_1h),
            "rsi_4h": calculate_rsi(closes_4h),
            "vol_spike_15m": vol_spike_15m,
            "vol_spike_1h": vol_spike_1h,
            "vol_spike_4h": vol_spike_4h,
        }
    except Exception as e:
        logger.error(f"❌ {symbol} market data xatosi: {e}")
        return None


# ─── AI (GEMINI / CLAUDE) ─────────────────────────────────────────────────────

def ai_budget_ok():
    """Kunlik chegara va kredit/limit pauzasi: AI'ga yana murojaat qilsa bo'ladimi"""
    global AI_CALLS_DATE, AI_CALLS_TODAY, AI_LIMIT_NOTIFIED
    now = datetime.utcnow()
    if AI_PAUSED_UNTIL and now < AI_PAUSED_UNTIL:
        return False
    if AI_CALLS_DATE != now.date():
        AI_CALLS_DATE = now.date()
        AI_CALLS_TODAY = 0
        AI_LIMIT_NOTIFIED = False
    if AI_CALLS_TODAY >= MAX_AI_CALLS_PER_DAY:
        if not AI_LIMIT_NOTIFIED:
            AI_LIMIT_NOTIFIED = True
            logger.warning(f"⏸ Kunlik {AI_CALLER} chegarasi ({MAX_AI_CALLS_PER_DAY}) tugadi")
            send_telegram(
                f"⏸ Bugungi {AI_CALLER} chegarasi ({MAX_AI_CALLS_PER_DAY} ta chaqiruv) tugadi.\n"
                "Yangi tahlil 00:00 UTC dan keyin. Ochiq pozitsiyalar kuzatilishda davom etadi."
            )
        return False
    return True


def analyze_with_ai(market_data, position_size):
    global AI_CALLS_TODAY, AI_PAUSED_UNTIL, AI_LAST_CALL, AI_QUOTA_NOTIFIED_DATE
    try:
        symbol = market_data['symbol']
        if ONLY_SHORT:
            direction_rules = (f"- Sen FAQAT SHORT ochasan, LONG berish mumkin emas\n"
                               f"- Faqat narx {TAKE_PROFIT_PERCENT}% PASTGA tushishi ANIQ bo'lganda SHORT ber\n"
                               f"- Agar {TAKE_PROFIT_PERCENT}% tushish ko'rinmasa (yoki narx ko'tarilayotgan bo'lsa) — HOLD ber")
            action_choices = '"SHORT" yoki "HOLD"'
        else:
            direction_rules = (f"- Faqat narx {TAKE_PROFIT_PERCENT}% yurishi ANIQ bo'lganda LONG yoki SHORT ber\n"
                               f"- Agar {TAKE_PROFIT_PERCENT}% yurish ko'rinmasa — HOLD ber")
            action_choices = '"LONG" yoki "SHORT" yoki "HOLD"'
        prompt = f"""Sen professional Smart Money Futures trader. {symbol} uchun signal ber.

MULTI-TIMEFRAME MA'LUMOT:
Symbol: {symbol}
Narx: ${market_data['current_price']:,.6f}

📊 4H Timeframe (asosiy trend):
- RSI (4h): {market_data['rsi_4h']:.2f}
- Volume Spike (4h): {market_data['vol_spike_4h']:.2f}x
- Narx o'zgarish (4h): {market_data['price_change_4h']:.2f}%
- Highest High (4h): ${market_data['highest_high_4h']:,.6f}
- Lowest Low (4h): ${market_data['lowest_low_4h']:,.6f}

📊 1H Timeframe (kirish zona):
- RSI (1h): {market_data['rsi_1h']:.2f}
- Volume Spike (1h): {market_data['vol_spike_1h']:.2f}x
- Narx o'zgarish (1h): {market_data['price_change_1h']:.2f}%

📊 15M Timeframe (aniq kirish):
- RSI (15m): {market_data['rsi_15m']:.2f}
- Volume Spike (15m): {market_data['vol_spike_15m']:.2f}x
- Narx o'zgarish (15m): {market_data['price_change_15m']:.2f}%

Smart Money tahlil: Liquidity, Supply/Demand, Order Flow, Market Structure.
Size: {position_size} USDT | Leverage: {LEVERAGE}x | SL: {STOP_LOSS_PERCENT}% | TP: {TAKE_PROFIT_PERCENT}%

MUHIM QOIDA:
{direction_rules}
- Take profit = entry narxdan aynan {TAKE_PROFIT_PERCENT}% uzoqda bo'lsin
- Confidence = shu {TAKE_PROFIT_PERCENT}% yurish bo'lishiga ishonch darajasi

FAQAT JSON (O'zbek tilida), boshqa hech narsa yozmang:
{{
    "action": {action_choices},
    "confidence": 0-100,
    "reason": "sabab",
    "entry_price": {market_data['current_price']},
    "stop_loss": float,
    "take_profit": float,
    "risk_reward_ratio": float
}}"""

        # bepul limitga urilmaslik uchun chaqiruvlar orasida pauza
        wait = AI_MIN_INTERVAL_SEC - (time.monotonic() - AI_LAST_CALL)
        if wait > 0:
            time.sleep(wait)
        AI_LAST_CALL = time.monotonic()
        AI_CALLS_TODAY += 1

        text, error = ask_gemini(prompt) if AI_PROVIDER == 'gemini' else ask_claude(prompt)
        if text:
            json_start = text.find('{')
            json_end = text.rfind('}') + 1
            if json_start != -1 and json_end > json_start:
                return json.loads(text[json_start:json_end])
            logger.error(f"❌ {AI_NAME} javobida JSON yo'q ({symbol}): {text[:200]}")
            return None

        if error in ('quota', 'auth'):
            # kredit/bepul limit tugadi yoki kalit ishlamayapti: tahlilni pauza qilish, xabar kuniga bir marta
            AI_PAUSED_UNTIL = datetime.utcnow() + timedelta(minutes=CREDIT_PAUSE_MIN)
            problem = "limiti tugadi" if error == 'quota' else "kaliti ishlamayapti"
            logger.error(f"⚠️ {AI_NAME} {problem}! Tahlil {CREDIT_PAUSE_MIN} daqiqaga pauza qilindi.")
            if AI_QUOTA_NOTIFIED_DATE != datetime.utcnow().date():
                AI_QUOTA_NOTIFIED_DATE = datetime.utcnow().date()
                if error == 'auth':
                    hint = "Kalit noto'g'ri yoki o'chirilgan: serverdagi CLAUDE_API_KEY ni yangilang."
                elif AI_PROVIDER == 'gemini':
                    hint = ("Bepul Gemini kunlik limiti tugagan bo'lishi mumkin — ertaga o'zi tiklanadi "
                            "yoki GEMINI_API_KEYS ga boshqa loyihadagi kalit qo'shing.")
                else:
                    hint = "Anthropic hisobida (Billing) kredit tugagan yoki oylik chegaraga yetilgan — kredit soling."
                send_telegram(
                    f"⚠️ <b>DIQQAT: {AI_NAME} {problem}!</b>\n\n"
                    f"Yangi tahlil {CREDIT_PAUSE_MIN} daqiqaga to'xtatildi, keyin bot o'zi qayta urinadi.\n"
                    f"Ochiq pozitsiyalar kuzatilishda davom etadi.\n{hint}"
                )
        else:
            logger.error(f"❌ {AI_NAME} API xatosi ({symbol}): {error}")
        return None

    except Exception as e:
        logger.error(f"❌ {AI_NAME} analiz xatosi ({symbol}): {e}")
        return None


def ask_gemini(prompt):
    """Gemini'ga so'rov. Kalitlar navbat bilan: biri limitga urilsa (429), keyingisi.
    Qaytaradi (matn, None) yoki (None, 'quota' | xato matni)."""
    global GEMINI_KEY_INDEX
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
    }
    tried_keys, busy_retries = 0, 0
    while tried_keys < len(GEMINI_API_KEYS):
        key = GEMINI_API_KEYS[GEMINI_KEY_INDEX % len(GEMINI_API_KEYS)]
        r = requests.post(url, headers={"x-goog-api-key": key, "content-type": "application/json"},
                          json=body, timeout=60)
        if r.status_code == 200:
            try:
                parts = r.json()['candidates'][0]['content']['parts']
                return "".join(p.get('text', '') for p in parts if not p.get('thought')), None
            except (KeyError, IndexError, TypeError, ValueError):
                return None, f"kutilmagan javob: {r.text[:200]}"
        if r.status_code == 429:
            GEMINI_KEY_INDEX += 1   # bu kalitning limiti tugadi — keyingisi
            tried_keys += 1
            continue
        if r.status_code in (500, 503) and busy_retries < 2:
            busy_retries += 1       # Google serveri band — biroz kutib qayta urinish
            time.sleep(15 * busy_retries)
            continue
        return None, f"{r.status_code}: {r.text[:200]}"
    return None, 'quota'


# Claude javobi shu shaklda bo'lishi kafolatlanadi (structured outputs) — prompt Gemini bilan bir xil
SIGNAL_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": [*OPEN_ACTIONS, "HOLD"]},
        "confidence": {"type": "integer"},
        "reason": {"type": "string"},
        "entry_price": {"type": "number"},
        "stop_loss": {"type": "number"},
        "take_profit": {"type": "number"},
        "risk_reward_ratio": {"type": "number"},
    },
    "required": ["action", "confidence", "reason", "entry_price", "stop_loss", "take_profit", "risk_reward_ratio"],
    "additionalProperties": False,
}


def ask_claude(prompt):
    """Claude'ga so'rov (pullik). Qaytaradi (matn, None) yoki (None, 'quota' | 'auth' | xato matni)."""
    try:
        response = CLAUDE_CLIENT.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=8000,   # o'ylash ham shu chegaraga kiradi; to'lov faqat ishlatilgan token uchun
            output_config={"effort": CLAUDE_EFFORT,
                           "format": {"type": "json_schema", "schema": SIGNAL_SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        return None, 'auth'
    except anthropic.RateLimitError:
        return None, 'quota'   # SDK 2 marta qayta urindi; oylik xarajat chegarasi ham 429 qaytaradi
    except anthropic.APIStatusError as e:
        if e.status_code == 402 or 'credit balance' in str(e.message).lower():
            return None, 'quota'
        return None, f"{e.status_code}: {str(e.message)[:200]}"
    except anthropic.APIConnectionError as e:
        return None, f"ulanish xatosi: {e}"

    if response.stop_reason == 'refusal':
        return None, "Claude javob berishdan bosh tortdi (refusal)"
    if response.stop_reason == 'max_tokens':
        return None, "javob max_tokens da kesildi"
    text = "".join(block.text for block in response.content if block.type == "text")
    return (text, None) if text else (None, f"bo'sh javob (stop_reason={response.stop_reason})")


# ─── POSITION MANAGEMENT ─────────────────────────────────────────────────────

def position_pnl_usd(pos, pnl_pct):
    """Narx o'zgarishi foizidan USDT PnL: marja × leverage (komissiyasiz)"""
    return pnl_pct / 100 * pos['position_size'] * LEVERAGE


def price_change_pct(pos, price):
    """Pozitsiya foydasiga narx o'zgarishi, % (SHORT uchun narx tushsa musbat)"""
    entry = pos['entry_price']
    if pos['type'] == 'SHORT':
        return (entry - price) / entry * 100
    return (price - entry) / entry * 100


def first_minute_after(iso_utc):
    """Ochilish vaqtidan keyingi birinchi to'liq daqiqa boshi (ms) — 1m shamlarni shundan tekshiramiz"""
    ms = int(datetime.fromisoformat(iso_utc).replace(tzinfo=timezone.utc).timestamp() * 1000)
    return ms - ms % 60_000 + 60_000


def calc_levels(action, entry):
    """SL/TP har doim sozlamalardan va to'g'ri tomonda hisoblanadi"""
    if action == 'LONG':
        sl = entry * (1 - STOP_LOSS_PERCENT / 100)
        tp = entry * (1 + TAKE_PROFIT_PERCENT / 100)
    else:  # SHORT
        sl = entry * (1 + STOP_LOSS_PERCENT / 100)
        tp = entry * (1 - TAKE_PROFIT_PERCENT / 100)
    # float shovqinini olib tashlash (100 * 1.1 = 110.00000000000001 bo'lmasin)
    return round(sl, 10), round(tp, 10)


def open_position(symbol, analysis, position_size, fallback_price, price=None):
    """price — oldindan olingan bozor narxi (qoida boti hamma coin narxini bir so'rovda oladi)."""
    if symbol in ACTIVE_POSITIONS:
        return False

    action = analysis['action']
    # Kirish narxi AI javobidan emas, hozirgi bozor narxidan olinadi
    try:
        entry = float(price) if price else float(client.futures_symbol_ticker(symbol=symbol)['price'])
    except Exception as e:
        if fallback_price is None:
            logger.error(f"❌ {symbol} narxini olib bo'lmadi, pozitsiya ochilmadi: {e}")
            return False
        entry = float(fallback_price)
    # AI bergan entry/SL/TP ishlatilmaydi: model ularni noto'g'ri tomonga qo'yishi mumkin
    sl, tp = calc_levels(action, entry)
    exposure = position_size * LEVERAGE
    quantity = round(exposure / entry, 4)
    risk = exposure * (STOP_LOSS_PERCENT / 100)
    rr = TAKE_PROFIT_PERCENT / STOP_LOSS_PERCENT
    reason = str(analysis.get('reason', ''))
    opened_at = datetime.utcnow().isoformat(timespec='seconds')

    position = {
        "id": max((t.get('id', 0) for t in TRADES), default=0) + 1,
        "timestamp": opened_at,
        "opened_at": opened_at,
        "checked_until": first_minute_after(opened_at),
        "symbol": symbol,
        "type": action,
        "status": "OPEN",
        "entry_price": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "quantity": quantity,
        "confidence": analysis['confidence'],
        "reason": reason,
        "position_size": position_size,
        "risk_amount": risk,
        "risk_reward": rr,
        "pnl": 0
    }
    if analysis.get('taker_ratio') is not None:
        position['taker_ratio'] = analysis['taker_ratio']
    if analysis.get('btc24') is not None:
        position['btc24'] = analysis['btc24']
    if analysis.get('gemini'):
        set_gemini(position, analysis['gemini'])

    ACTIVE_POSITIONS[symbol] = position
    TRADES.append(position)
    save_journal()

    emoji = "🔴" if action == "SHORT" else "🟢"
    if MODEL_MODE:
        signal_line = (f"🧠 AI model: maqsadga yetish ehtimoli {position['confidence']:.0f}% "
                       f"(chegara {SHORT_MODEL['threshold'] * 100:.0f}%, odatda ~23%)")
        if position.get('taker_ratio') is not None:
            signal_line += f"\n📉 Xarid/sotuv (oxirgi 5 daq): {position['taker_ratio']:.3f}"
    elif position.get('taker_ratio') is not None:
        signal_line = f"📉 Xarid/sotuv (oxirgi 5 daq): {position['taker_ratio']:.3f} ≤ {TAKER_EDGE}"
        if position.get('btc24') is not None:
            signal_line += f"\n🌍 BTC oxirgi 24 soatda: {position['btc24']:+.2f}%"
        if position.get('gemini_verdict'):
            signal_line += f"\n🤖 Gemini: {position['gemini_verdict']}, ehtimol {position['gemini_prob']:.0f}%"
    else:
        signal_line = f"💪 Confidence: {analysis['confidence']:.0f}%"
    msg = f"""
{emoji} <b>{action} SIGNAL: {symbol}</b>
{'━' * 35}
📊 Entry:       ${entry:,.6f}
🎯 Take Profit: ${tp:,.6f}
🛑 Stop Loss:   ${sl:,.6f}
💰 Size: ${position_size} | Leverage: {LEVERAGE}x | Exposure: ${exposure:.2f}
💸 Risk: ${risk:.2f}
📈 R/R: {rr:.2f}
{signal_line}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💡 {html.escape(reason)}
🕐 {position['timestamp'][:19]}
"""
    send_telegram(msg)
    logger.info(f"{emoji} {action} ochildi: {symbol} @ ${entry:,.6f}")
    return True


def scan_minutes(pos):
    """Ochilgandan beri 1 daqiqalik shamlarning eng yuqori/eng past narxini ko'rib, SL yoki TP
    urilganini aniqlaydi. Shunda tekshiruvlar orasidagi qisqa sakrashlar ham o'tkazib yuborilmaydi,
    bot qayta ishga tushsa ham o'tgan vaqt qayta ko'riladi.
    Qaytaradi (sabab, chiqish narxi, oxirgi narx); urilmagan bo'lsa sabab None."""
    is_long = pos['type'] == 'LONG'
    sl, tp = pos['stop_loss'], pos['take_profit']
    last_close = None
    while True:
        klines = client.futures_klines(symbol=pos['symbol'], interval='1m',
                                       startTime=pos['checked_until'], limit=1000)
        if not klines:
            return None, None, last_close
        for k in klines:
            o, h, l = float(k[1]), float(k[2]), float(k[3])
            last_close = float(k[4])
            if is_long:
                gap_sl, gap_tp, sl_hit, tp_hit = o <= sl, o >= tp, l <= sl, h >= tp
            else:
                gap_sl, gap_tp, sl_hit, tp_hit = o >= sl, o <= tp, h >= sl, l <= tp
            if gap_sl:
                pos['stop_fill'] = o
                return "STOP_LOSS", o, last_close      # narx sakrab SL ortida ochildi
            if gap_tp:
                return "TAKE_PROFIT", o, last_close
            if sl_hit:
                pos['stop_fill'] = estimate_stop_fill(pos, int(k[0]))
                return "STOP_LOSS", sl, last_close     # bitta daqiqada ikkalasi bo'lsa ham SL (ehtiyotkor)
            if tp_hit:
                return "TAKE_PROFIT", tp, last_close
        if len(klines) < 1000:
            # oxirgi sham hali yopilmagan bo'lishi mumkin: keyingi safar shu shamdan qayta boshlanadi
            pos['checked_until'] = int(klines[-1][0])
            return None, None, last_close
        pos['checked_until'] = int(klines[-1][0]) + 60_000


def estimate_stop_fill(pos, minute_ms):
    """Stop haqiqiy birjada qaysi narxda bajarilardi — ehtiyotkor taxmin. Stop urilgan daqiqadagi savdolar
    ichidan stop narxiga birinchi yetgani topiladi va undan keyingi 1 soniyadagi eng yomon narx olinadi
    (stop bozor narxida bajariladi, tez harakatda narx stopdan o'tib ketadi). Xato bo'lsa None."""
    is_long = pos['type'] == 'LONG'
    sl = pos['stop_loss']
    try:
        cross_t, fill = None, None
        params = {"symbol": pos['symbol'], "startTime": minute_ms, "endTime": minute_ms + 59_999, "limit": 1000}
        for _ in range(30):
            trades = client.futures_aggregate_trades(**params)
            for tr in trades:
                p, t = float(tr['p']), int(tr['T'])
                if cross_t is None:
                    if t > minute_ms + 59_999:
                        return sl                      # shu daqiqada topilmadi — stop narxining o'zi
                    if (p <= sl) if is_long else (p >= sl):
                        cross_t, fill = t, p
                elif t <= cross_t + 1000:
                    fill = min(fill, p) if is_long else max(fill, p)
                else:
                    return fill
            if len(trades) < 1000:
                break
            params = {"symbol": pos['symbol'], "fromId": int(trades[-1]['a']) + 1, "limit": 1000}
        return fill if fill is not None else sl
    except Exception as e:
        logger.error(f"❌ {pos['symbol']} stop ijrosini taxmin qilib bo'lmadi: {e}")
        return None


def monitor_positions():
    to_close = []
    for symbol, pos in list(ACTIVE_POSITIONS.items()):
        try:
            reason, exit_price, last = scan_minutes(pos)
            if last is not None:
                pos['pnl'] = position_pnl_usd(pos, price_change_pct(pos, last))
            if reason:
                to_close.append((symbol, reason, exit_price))
        except Exception as e:
            logger.error(f"❌ Monitor xatosi ({symbol}): {e}")

    for symbol, reason, price in to_close:
        close_position(symbol, reason, price)


def close_position(symbol, reason, exit_price):
    pos = ACTIVE_POSITIONS.pop(symbol, None)
    if not pos:
        return

    entry = pos['entry_price']
    pnl_pct = price_change_pct(pos, exit_price)
    # komissiya: kirishda va chiqishda pozitsiya hajmining 0.05% i
    net_pct = pnl_pct - FEE_RATE * (1 + exit_price / entry) * 100
    pnl_amt = position_pnl_usd(pos, net_pct)
    won = reason == "TAKE_PROFIT"
    pos['status'] = 'CLOSED'
    pos['pnl'] = pnl_amt
    pos['closed_at'] = datetime.utcnow().isoformat(timespec='seconds')
    pos['exit_price'] = exit_price
    pos['outcome'] = 'TP' if won else 'SL'
    pos['result_margin_pct'] = net_pct * LEVERAGE
    save_journal()

    title = "✅ <b>MAQSADGA YETDI (TP)" if won else "❌ <b>STOP URILDI (SL)"
    slip = stop_slip_pct(pos)
    slip_line = ""
    if slip is not None and not won:
        slip_line = (f"\n🧾 Haqiqiy birjada taxminan ${pos['stop_fill']:,.6f} da yopilardi "
                     f"(qo'shimcha {slip:.2f}% narx, marjaga {slip * LEVERAGE:.2f}%)")
    msg = f"""
{title}: {symbol}</b>
{'━' * 35}
📊 {pos['type']}: ${entry:,.6f} → ${exit_price:,.6f}
{'🟢' if pnl_amt > 0 else '🔴'} Natija: {net_pct:+.2f}% (${pnl_amt:+,.2f}, komissiya bilan){slip_line}
🕐 {pos['closed_at'][:19]} UTC
📒 {AI_NAME} sinovi: /hisobot
"""
    send_telegram(msg)
    logger.info(f"{'✅' if won else '❌'} {symbol} yopildi: {reason} | {net_pct:+.2f}%")


# ─── JURNAL (AI SINOVI) ────────────────────────────────────────────────────────

def stop_slip_pct(t):
    """Stopdagi taxminiy sirpanish: jurnaldagi chiqish narxidan taxminiy ijro qanchalik yomon, kirish narxiga
    nisbatan %. Taxmin yo'q bo'lsa None."""
    fill = t.get('stop_fill')
    if fill in (None, '') or t.get('exit_price') in (None, ''):
        return None
    diff = (t['exit_price'] - fill) if t['type'] == 'LONG' else (fill - t['exit_price'])
    return max(0.0, diff / t['entry_price'] * 100)


def journal_row(t):
    outcome = t.get('outcome')
    return {
        "id": t['id'],
        "ochilgan_utc": t['opened_at'][:19].replace('T', ' '),
        "coin": t['symbol'],
        "yonalish": t['type'],
        "ishonch": f"{float(t['confidence']):.0f}",
        "kirish": t['entry_price'],
        "stop": t['stop_loss'],
        "maqsad": t['take_profit'],
        "marja_usdt": t['position_size'],
        "holat": {"TP": "YUTDI", "SL": "YUTQAZDI"}.get(outcome, "OCHIQ"),
        "yopilgan_utc": (t.get('closed_at') or '')[:19].replace('T', ' '),
        "chiqish": t.get('exit_price', ''),
        "natija_marjaga_foiz": f"{t['result_margin_pct']:.2f}" if outcome else '',
        "sabab": t.get('reason', ''),
        "xarid_sotuv": f"{t['taker_ratio']:.4f}" if t.get('taker_ratio') is not None else '',
        "stop_ijro_taxminiy": t['stop_fill'] if t.get('stop_fill') is not None else '',
        "gemini_qaror": t.get('gemini_verdict', ''),
        "gemini_ehtimol": f"{t['gemini_prob']:.0f}" if t.get('gemini_prob') is not None else '',
        "gemini_sabab": t.get('gemini_reason', ''),
        "btc_24soat_foiz": f"{t['btc24']:.3f}" if t.get('btc24') is not None else '',
    }


def save_journal():
    """Barcha signallar (ochiq va yopilgan) CSV faylga yoziladi; bot qayta ishga tushsa shundan tiklanadi"""
    try:
        with JOURNAL_LOCK:
            folder = os.path.dirname(JOURNAL_PATH)
            if folder:
                os.makedirs(folder, exist_ok=True)
            tmp = JOURNAL_PATH + '.tmp'
            with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:   # utf-8-sig: Excel to'g'ri ochadi
                writer = csv.DictWriter(f, fieldnames=JOURNAL_FIELDS)
                writer.writeheader()
                for t in list(TRADES):
                    writer.writerow(journal_row(t))
            os.replace(tmp, JOURNAL_PATH)
    except Exception as e:
        logger.error(f"❌ Jurnal yozish xatosi: {e}")


def parse_journal_rows(rows):
    """Jurnal (CSV) qatorlaridan savdolar ro'yxati"""
    trades = []
    for r in rows:
        opened = r['ochilgan_utc'].replace(' ', 'T')
        t = {"id": int(r['id']), "timestamp": opened, "opened_at": opened, "symbol": r['coin'],
             "type": r['yonalish'], "entry_price": float(r['kirish']), "stop_loss": float(r['stop']),
             "take_profit": float(r['maqsad']), "confidence": float(r['ishonch']), "reason": r['sabab'],
             "position_size": float(r['marja_usdt']), "pnl": 0.0}
        if r.get('xarid_sotuv'):          # eski jurnallarda bu ustunlar yo'q
            t['taker_ratio'] = float(r['xarid_sotuv'])
        if r.get('stop_ijro_taxminiy'):
            t['stop_fill'] = float(r['stop_ijro_taxminiy'])
        if r.get('btc_24soat_foiz'):
            t['btc24'] = float(r['btc_24soat_foiz'])
        if r.get('gemini_qaror'):
            t.update(gemini_verdict=r['gemini_qaror'], gemini_reason=r.get('gemini_sabab') or '',
                     gemini_prob=float(r['gemini_ehtimol']) if r.get('gemini_ehtimol') else None)
        if r['holat'] in ("YUTDI", "YUTQAZDI"):
            t.update(status='CLOSED', outcome='TP' if r['holat'] == 'YUTDI' else 'SL',
                     closed_at=r['yopilgan_utc'].replace(' ', 'T'), exit_price=float(r['chiqish']),
                     result_margin_pct=float(r['natija_marjaga_foiz']))
            t['pnl'] = t['result_margin_pct'] / 100 * t['position_size']
        else:
            t.update(status='OPEN', checked_until=first_minute_after(opened))
        trades.append(t)
    return trades


def compare_trades():
    """Yonma-yon ishlayotgan boshqa AI botlarining jurnallari (faqat o'qiladi).
    Qaytaradi [(nomi, savdolar)]; jurnal hali yo'q yoki o'qib bo'lmasa savdolar None."""
    result = []
    for name, path in COMPARE_JOURNALS:
        trades = None
        try:
            with open(path, newline='', encoding='utf-8-sig') as f:
                trades = parse_journal_rows(csv.DictReader(f))
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.error(f"❌ {name} jurnalini o'qib bo'lmadi ({path}): {e}")
        result.append((name, trades))
    return result


def load_journal():
    """Ishga tushganda jurnaldan savdolarni va ochiq pozitsiyalarni tiklash. Qaytaradi (jami, ochiq)."""
    if TRADES:   # allaqachon xotirada: ikkinchi marta yuklab, savdolarni ikkilantirmaslik uchun
        return len(TRADES), len(ACTIVE_POSITIONS)
    if not os.path.exists(JOURNAL_PATH):
        return 0, 0
    try:
        with open(JOURNAL_PATH, newline='', encoding='utf-8-sig') as f:
            restored = parse_journal_rows(csv.DictReader(f))
    except Exception as e:
        # buzilgan faylni ustidan yozib yubormaslik uchun chetga olib qo'yamiz
        backup = f"{JOURNAL_PATH}.buzilgan-{datetime.utcnow():%Y%m%d%H%M%S}"
        os.replace(JOURNAL_PATH, backup)
        logger.error(f"❌ Jurnalni o'qib bo'lmadi ({e}); fayl {backup} ga ko'chirildi")
        send_telegram("⚠️ Jurnal faylini o'qib bo'lmadi, u chetga olib qo'yildi. Yangi jurnal boshlanadi.")
        return 0, 0
    TRADES.extend(restored)
    for t in restored:
        if t['status'] == 'OPEN':
            ACTIVE_POSITIONS[t['symbol']] = t
    return len(restored), len(ACTIVE_POSITIONS)


def wilson(wins, n, z=1.96):
    """Yutish ulushi uchun taxminiy 95% oraliq (%)"""
    p = wins / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h) * 100, (c + h) * 100


def ai_report(name, trades):
    """Bitta AI sinovining natijasi va xulosasi"""
    closed = [t for t in trades if t.get('outcome') in ('TP', 'SL')]
    n = len(closed)
    open_n = sum(1 for t in trades if t.get('status') == 'OPEN')
    head = f"📒 <b>{html.escape(name, quote=False)} sinovi</b>"
    starts = [s for s in (t.get('opened_at') or t.get('timestamp') for t in trades) if s]
    if starts:
        head += f" ({min(starts)[:10]} dan)"
    head += "\n"
    if n == 0:
        return head + f"Hali yopilgan savdo yo'q (ochiq: {open_n})."
    wins = sum(1 for t in closed if t['outcome'] == 'TP')
    share = wins / n * 100
    lo, hi = wilson(wins, n)
    money10 = sum(t['result_margin_pct'] for t in closed) / 100 * 10   # har savdoga 10$ marja

    if n < MIN_SAMPLE:
        verdict = f"⏳ Hali erta: {n}/{MIN_SAMPLE} — xulosaga kamida {MIN_SAMPLE} ta savdo kerak."
    elif lo > BREAKEVEN_WIN_PCT:
        verdict = f"✅ {name} tasodifiy tanlovdan aniq yaxshi — davom ettirishga arziydi."
    elif hi < BREAKEVEN_WIN_PCT or (n >= 2 * MIN_SAMPLE and share < BREAKEVEN_WIN_PCT):
        verdict = f"❌ {name} foyda keltirmayapti — haqiqiy pul qo'yilmasin, botni to'xtatish ma'qul."
    elif share < BREAKEVEN_WIN_PCT:
        verdict = "⚠️ Hozircha zararda. Aniq bilish uchun yana kuting."
    else:
        verdict = "🟡 Zararsizlikdan biroz yuqori, lekin hali aniq emas — yana kuting."

    slip_text = ""
    slips = [s for s in (stop_slip_pct(t) for t in closed if t['outcome'] == 'SL') if s is not None]
    if slips:
        money_slip = money10 - sum(slips) * LEVERAGE / 100 * 10
        slip_text = (f"\n🧾 Stoplarda taxminiy sirpanish: o'rtacha {sum(slips) / len(slips):.2f}% ({len(slips)} ta stop)"
                     f"\n💵 Sirpanish hisobga olinsa: {money_slip:+.2f}$")
    gem = {v: [t for t in closed if t.get('gemini_verdict') == v] for v in ('SHORT', 'KIRMA')}
    if gem['SHORT'] or gem['KIRMA']:
        def part(ts):
            if not ts:
                return "0 ta"
            w = sum(1 for t in ts if t['outcome'] == 'TP')
            return f"{len(ts)} ta, yutdi {w / len(ts) * 100:.0f}%"
        slip_text += f"\n🤖 Gemini «SHORT» degan: {part(gem['SHORT'])} | «kirma» degan: {part(gem['KIRMA'])}"

    return head + f"""Yopilgan savdolar: {n} (ochiq: {open_n})
✅ Yutdi: {wins}   ❌ Yutqazdi: {n - wins}
🎯 Yutish ulushi: {share:.1f}% (taxminan {lo:.0f}–{hi:.0f}% oralig'ida)
💵 Har savdoga 10$ qo'yilganda jami: {money10:+.2f}$ (komissiya bilan){slip_text}
{html.escape(verdict)}"""


def journal_report():
    parts = [ai_report(AI_NAME, list(TRADES))]
    for name, trades in compare_trades():
        parts.append(ai_report(name, trades) if trades is not None
                     else f"📒 <b>{html.escape(name, quote=False)} sinovi</b>\nHali birorta signal yo'q.")
    history = ""
    if MODEL_MODE:
        history = f"\n• Tarixda AI model (ko'rilmagan davrlar): {MODEL_HISTORY_WIN}, foyda isbotlanmagan"
    elif RULE_MODE:
        history = f"\n• Tarixda SHORT qoidasi (2025-11..2026-11): {RULE_HISTORY_WIN} (tasodifiy bilan bir xil)"
    return "\n\n".join(parts) + f"""
{'━' * 30}
Taqqoslash uchun:
• Tasodifiy tanlovda: {BASELINE_WIN_PCT:.1f}%{history}
• Zarar qilmaslik uchun kerak: {BREAKEVEN_WIN_PCT:.1f}%"""


# ─── DAILY REPORT ─────────────────────────────────────────────────────────────

def send_daily_report():
    global LAST_REPORT_DATE
    now = datetime.utcnow()

    if LAST_REPORT_DATE == now.date():
        return
    if now.hour != 19:  # Har kuni soat 19:00 UTC (00:00 Toshkent)
        return

    LAST_REPORT_DATE = now.date()
    today = now.date()

    today_trades = [
        t for t in TRADES
        if t.get('status') == 'CLOSED'
        and t.get('closed_at', t['timestamp'])[:10] == str(today)
    ]

    if not today_trades:
        send_telegram(f"📊 <b>Kunlik hisobot ({today})</b>\n\nBugun savdo bo'lmadi.")
    else:
        wins = [t for t in today_trades if t['pnl'] > 0]
        losses = [t for t in today_trades if t['pnl'] <= 0]
        total_pnl = sum(t['pnl'] for t in today_trades)
        win_rate = len(wins) / len(today_trades) * 100

        msg = f"""📊 <b>Kunlik hisobot — {today}</b>
{'━' * 35}
📈 Jami savdolar: {len(today_trades)}
✅ Wins: {len(wins)} | ❌ Losses: {len(losses)}
🎯 Win Rate: {win_rate:.1f}%
💰 Kunlik PnL: ${total_pnl:+,.2f}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📌 Ochiq positionlar: {len(ACTIVE_POSITIONS)}"""
        send_telegram(msg)

    # AI sinovining umumiy holati va jurnal nusxasi (disk yo'qolsa ham nusxa chatda qoladi)
    if TRADES:
        send_telegram(journal_report())
        if os.path.exists(JOURNAL_PATH):
            send_telegram_file(JOURNAL_PATH, f"📒 Jurnal nusxasi — {today}")


# ─── MAIN LOOP ────────────────────────────────────────────────────────────────

def in_sl_cooldown(symbol, now=None):
    """Shu coin oxirgi SL_COOLDOWN_HOURS soat ichida stopga urilganmi (jurnaldan tiklangan savdolar ham hisob)"""
    if SL_COOLDOWN_HOURS <= 0:
        return False
    since = (now or datetime.utcnow()) - timedelta(hours=SL_COOLDOWN_HOURS)
    for t in TRADES:
        if t.get('symbol') == symbol and t.get('outcome') == 'SL' and t.get('closed_at'):
            try:
                if datetime.fromisoformat(t['closed_at'][:19]) >= since:
                    return True
            except ValueError:
                pass
    return False


def analyze_and_open():
    """Bo'sh slotlar uchun yangi pozitsiya izlash"""
    global LAST_ANALYSIS_TIME
    if len(ACTIVE_POSITIONS) >= MAX_POSITIONS:
        return
    LAST_ANALYSIS_TIME = datetime.utcnow()

    free_balance = get_free_balance()
    position_size = round(free_balance * BALANCE_PERCENT, 2)

    if position_size < 5:
        logger.warning(f"⚠️ Balans juda kam: ${free_balance:.2f}")
        send_telegram(f"⚠️ Balans juda kam: ${free_balance:.2f}\nMinimal $20 USDT kerak.")
        return

    logger.info(f"📐 Position size: ${position_size} (${free_balance:.2f} ning {BALANCE_PERCENT * 100:.0f}%) × {LEVERAGE}x = ${position_size * LEVERAGE:.2f}")

    symbols = get_volatile_symbols(TOP_N)
    opened = 0
    needed = MAX_POSITIONS - len(ACTIVE_POSITIONS)

    for symbol in symbols:
        if not BOT_RUNNING or opened >= needed:
            break
        if symbol in ACTIVE_POSITIONS:
            continue
        if in_sl_cooldown(symbol):   # AI so'rovi ham sarflanmaydi
            logger.info(f"⏸ {symbol}: oxirgi {SL_COOLDOWN_HOURS:g} soatda stop bo'lgan — o'tkazib yuborildi")
            continue
        if not ai_budget_ok():
            break  # kunlik chegara tugadi yoki kredit pauzasi

        market_data = get_market_data(symbol)
        if not market_data:
            continue

        analysis = analyze_with_ai(market_data, position_size)
        if not analysis:
            continue

        action = str(analysis.get('action', 'HOLD')).upper()
        try:
            confidence = float(analysis.get('confidence', 0))
        except (TypeError, ValueError):
            confidence = 0

        logger.info(f"📊 {symbol}: {action} | {confidence:.0f}% | RSI 4h:{market_data['rsi_4h']:.1f} 1h:{market_data['rsi_1h']:.1f} 15m:{market_data['rsi_15m']:.1f}")

        if action in OPEN_ACTIONS and confidence >= CONFIDENCE_THRESHOLD:
            analysis['action'] = action
            analysis['confidence'] = confidence
            if open_position(symbol, analysis, position_size, market_data['current_price']):
                opened += 1

        time.sleep(3)


# ─── QOIDA BOTI (AI_PROVIDER=rule) ─────────────────────────────────────────────

def rule_slot_ms(now):
    """Joriy 2 soatlik nuqta (00, 02, 04 … UTC) boshi, ms"""
    start = now.replace(hour=now.hour - now.hour % RULE_EVERY_HOURS, minute=0, second=0, microsecond=0)
    return int(start.timestamp() * 1000)


def next_rule_slot_text(now):
    nxt = datetime.fromtimestamp(rule_slot_ms(now) / 1000, timezone.utc) + timedelta(hours=RULE_EVERY_HOURS)
    return f"{nxt:%H:%M} UTC (Toshkent {(nxt + timedelta(hours=5)):%H:%M})"


# ulanishlar qayta ishlatiladi (har so'rovda yangi TLS ulanish ~0.3 s oladi)
_KLINES_HTTP = requests.Session()
_KLINES_HTTP.mount("https://", requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=20))   # AI model: 20 ta parallel


def taker_ratio(symbol, slot_ms):
    """Nuqtagacha bo'lgan oxirgi 5 daqiqada bozor narxida sotib olingan / sotilgan hajm nisbati.
    Nuqtada yopilgan 5 daqiqalik shamdan hisoblanadi: taker xarid hajmi / (umumiy hajm − taker xarid).
    Binance'ning tayyor nisbati (futures/data/takerlongshortRatio) xuddi shu hisob, lekin 1–2 daqiqa
    kechikib chiqadi; sham esa nuqtadan 1–5 soniyada tayyor. Tarixiy sinovda 1 daqiqa kechikish foydani
    yarmiga, 2 daqiqa — nolga tushirdi, shuning uchun shamdan olinadi (303 holatda qaror farqi 0 ta).
    Sham hali yopilmagan bo'lsa None."""
    if time.time() * 1000 < slot_ms + 1500:      # sham nuqtada yopiladi; oxirgi savdolar yetib kelsin
        return None
    r = _KLINES_HTTP.get("https://fapi.binance.com/fapi/v1/klines",
                     params={"symbol": symbol, "interval": "5m", "startTime": slot_ms - 300_000, "limit": 1},
                     timeout=10)
    r.raise_for_status()
    rows = r.json()
    if not rows or int(rows[0][0]) != slot_ms - 300_000:
        return None
    volume, buy = float(rows[0][5]), float(rows[0][9])
    sell = volume - buy
    return buy / sell if sell > 0 else 99.0     # sotuv yo'q — SHORT emas


def _ratio_or_none(symbol, slot_ms):
    try:
        return taker_ratio(symbol, slot_ms)
    except Exception as e:
        logger.error(f"❌ {symbol} xarid/sotuv nisbatini olib bo'lmadi: {e}")
        return None


def btc_change_24h(slot_ms):
    """BTC narxi oxirgi 24 soatda necha foiz o'zgardi — nuqtada yopilgan soatlik shamlardan, tadqiqotdagidek:
    nuqtadagi narx (oxirgi yopilgan soat yopilishi) / 24 soat oldingi narx − 1. To'liq bo'lmasa None."""
    r = _KLINES_HTTP.get("https://fapi.binance.com/fapi/v1/klines",
                         params={"symbol": "BTCUSDT", "interval": "1h", "endTime": slot_ms - 1, "limit": 25},
                         timeout=10)
    r.raise_for_status()
    rows = r.json()
    if len(rows) != 25 or int(rows[-1][0]) != slot_ms - 3_600_000:
        return None
    return (float(rows[-1][4]) / float(rows[0][4]) - 1) * 100


def _btc24_or_none(slot_ms):
    try:
        return btc_change_24h(slot_ms)
    except Exception as e:
        logger.error(f"❌ BTC 24 soatlik o'zgarishini olib bo'lmadi: {e}")
        return None


def market_allows_short(slot_ms):
    """Bozor filtri: shu nuqtada SHORT ochish mumkinmi. BTC ma'lumoti olinmagan bo'lsa — filtrsiz (avvalgidek)."""
    if not MARKET_FILTER or RULE_MARKET.get('slot') != slot_ms:
        return True
    return RULE_MARKET['btc24'] > MARKET_BTC24_MIN


def market_line():
    if not MARKET_FILTER:
        return "🌍 Bozor filtri o'chiq"
    rule = "ko'tarilgan" if MARKET_BTC24_MIN == 0 else f"{MARKET_BTC24_MIN:+g}% dan ko'p o'zgargan"
    return (f"🌍 Bozor filtri: BTC oxirgi 24 soatda {rule} bo'lsagina SHORT ochiladi "
            "(tarixda BTC tushgan paytda SHORT biroz yomonroq ishlagan)")


# ─── AI MODEL (AI_PROVIDER=model) ───────────────────────────────────────────────
MODEL_HOURS = 200   # soatlik shamlar: 168 soatlik o'rtacha hajm + 24 + zaxira


def model_history(symbol, slot_ms):
    """Nuqtagacha yopilgan soatlik shamlar (soatlik to'rda, yo'q soat — NaN) va oxirgi 3 ta funding stavkasi.
    Shamlar to'liq bo'lmasa (oxirgi yopilgan soat yo'q) None."""
    r = _KLINES_HTTP.get("https://fapi.binance.com/fapi/v1/klines",
                         params={"symbol": symbol, "interval": "1h", "endTime": slot_ms - 1, "limit": MODEL_HOURS},
                         timeout=10)
    r.raise_for_status()
    rows = r.json()
    if not rows or int(rows[-1][0]) != slot_ms - 3_600_000:
        return None
    base = slot_ms - MODEL_HOURS * 3_600_000
    k = np.full((MODEL_HOURS, 5), np.nan)       # high, low, close, quote hajm, taker xarid quote hajm
    for row in rows:
        i = (int(row[0]) - base) // 3_600_000
        if 0 <= i < MODEL_HOURS:
            k[i] = [float(row[2]), float(row[3]), float(row[4]), float(row[7]), float(row[10])]
    f = _KLINES_HTTP.get("https://fapi.binance.com/fapi/v1/fundingRate",
                         params={"symbol": symbol, "endTime": slot_ms, "limit": 3}, timeout=10)
    f.raise_for_status()
    rates = [float(x['fundingRate']) for x in sorted(f.json(), key=lambda x: int(x['fundingTime']))
             if int(x['fundingTime']) <= slot_ms]
    return {"k": k, "funding": rates}


def _model_history_or_none(symbol, slot_ms):
    try:
        return model_history(symbol, slot_ms)
    except Exception as e:
        logger.error(f"❌ {symbol} model ma'lumotini olib bo'lmadi: {e}")
        return None


def _nanmean(a):
    a = a[~np.isnan(a)]
    return float(a.mean()) if len(a) else np.nan


def model_features(hist, taker_ls, slot_ms):
    """Tadqiqotdagi (trading-backtest/build_events.py) belgilar — aynan o'sha formulalar bilan.
    h — nuqtada yopilgan oxirgi soat (shamning ochilishi nuqtadan 1 soat oldin), narx C[h] = nuqtadagi narx."""
    H, L, C, Q, TB = (hist['k'][:, j] for j in range(5))
    h = MODEL_HOURS - 1
    ch = lambda n: C[h] / C[h - n] - 1
    ret1 = np.r_[np.nan, C[1:] / C[:-1] - 1]
    w = slice(h - 23, h + 1)
    hi24 = np.nanmax(H[w]) if not np.isnan(H[w]).all() else np.nan
    lo24 = np.nanmin(L[w]) if not np.isnan(L[w]).all() else np.nan
    r24 = ret1[w][~np.isnan(ret1[w])]
    v24 = Q[w].sum() if not np.isnan(Q[w]).any() else np.nan            # rolling(24, min_periods=24)
    q4, tb4 = Q[h - 3:h + 1], TB[h - 3:h + 1]
    rates = hist['funding']
    return {
        "ch1": ch(1), "ch4": ch(4), "ch24": ch(24), "ch72": ch(72),
        "range_pos": (C[h] - lo24) / (hi24 - lo24) if hi24 > lo24 else np.nan,
        "from_high": C[h] / hi24 - 1,
        "volat24": float(r24.std(ddof=1)) if len(r24) > 1 else np.nan,
        "log_vol24": np.log10(v24) if v24 > 0 else np.nan,
        "vol_spike1": Q[h] / _nanmean(Q[h - 168:h]),
        "vol_spike24": v24 / (_nanmean(Q[h - 168:h - 23]) * 24),
        "taker1": TB[h] / Q[h] if Q[h] > 0 else np.nan,
        "taker4": np.nansum(tb4) / np.nansum(q4) if np.nansum(q4) > 0 else np.nan,
        "funding": rates[-1] if rates else np.nan,
        "funding3": float(np.mean(rates[-3:])) if rates else np.nan,
        "hour": datetime.fromtimestamp(slot_ms / 1000, timezone.utc).hour,
        "taker_ls": taker_ls if taker_ls is not None else np.nan,
    }


def model_score(features):
    """Modelga ko'ra SHORT maqsadga (−10%) stopdan (+3%) oldin yetish ehtimoli, 0–1"""
    x = np.array([[features[name] for name in SHORT_MODEL['features']]], dtype=float)
    x[~np.isfinite(x)] = np.nan
    return float(SHORT_MODEL['model'].predict_proba(x)[0, 1])


def model_line():
    m = SHORT_MODEL
    return (f"🧠 Qarorni AI model qiladi (gradient boosting, {m['period']} dagi {m['n']:,} holatdan o'rgangan): "
            f"maqsadga yetish ehtimoli ≥ {m['threshold'] * 100:.0f}% bo'lsa SHORT (eng ishonchli ~5%)")


def loop_sleep_seconds(now=None):
    """Asosiy sikl pauzasi. Qoida botida nuqtaga aniq uyg'onadi (nuqtadan RULE_SLOT_DELAY_SEC keyin),
    sham hali yopilmagan coinlar bo'lsa tezroq qayta so'raydi; qolgan vaqtda — 60 s.
    Sikl nuqtadan sal oldin aylanib, ishi nuqtadan o'tib ketsa ham joriy nuqta tekshirilmaguncha
    60 s kutilmaydi (2026-12-06 10:00 da shu sabab 62 s kech kirilgan)."""
    if not RULE_MODE:
        return 60
    now = now or datetime.now(timezone.utc)
    t = now.timestamp()
    slot = rule_slot_ms(now) / 1000
    if RULE_PENDING:
        return 2
    if RULE_SLOT != rule_slot_ms(now) and t - slot < RULE_WAIT_MIN * 60:
        return max(0.2, slot + RULE_SLOT_DELAY_SEC - t)     # joriy nuqta hali tekshirilmagan
    left = slot + RULE_EVERY_HOURS * 3600 + RULE_SLOT_DELAY_SEC - t
    return max(1.0, left if left <= 75 else 60.0)           # nuqtaga 75 s dan kam qolsa — to'g'ri unga


def rule_scan(now=None):
    """Har 2 soatda: 24 soatda eng ko'p sakragan TOP 20 kripto ichidan sotuvchilar ustun bo'lganlariga SHORT.
    Nuqtadan keyin RULE_WAIT_MIN daqiqa ichida ishlaydi; bot kechroq yongan bo'lsa keyingi nuqtani kutadi."""
    global RULE_SLOT, RULE_PENDING, LAST_ANALYSIS_TIME
    now = now or datetime.now(timezone.utc)
    slot = rule_slot_ms(now)
    minutes = (now.timestamp() * 1000 - slot) / 60_000
    if slot != RULE_SLOT:
        if minutes >= RULE_WAIT_MIN:
            return
        if now.timestamp() * 1000 - slot < RULE_SLOT_DELAY_SEC * 1000 - 100:   # 0.1 s — soat aniqligi uchun
            return          # sham hali yopilmagan — sikl nuqtadan RULE_SLOT_DELAY_SEC keyin qayta chaqiradi
        RULE_SLOT = slot
        LAST_ANALYSIS_TIME = datetime.utcnow()
        RULE_PENDING = get_volatile_symbols(TOP_N, fallback=False)
    if not RULE_PENDING:
        return
    if minutes >= RULE_WAIT_MIN:
        logger.warning(f"⚠️ 5 daqiqalik ma'lumot chiqmadi, o'tkazib yuborildi: {', '.join(RULE_PENDING)}")
        RULE_PENDING = []
        return

    position_size = round(get_free_balance() * BALANCE_PERCENT, 2)
    if position_size < 5:
        logger.warning(f"⚠️ Balans juda kam: position size ${position_size}")
        RULE_PENDING = []
        return

    # kirish narxi har soniyada muhim: nisbatlar bir vaqtda so'raladi, narxlar bitta so'rovda olinadi
    todo = [s for s in RULE_PENDING if s not in ACTIVE_POSITIONS]
    need_btc = MARKET_FILTER and RULE_MARKET.get('slot') != slot
    with ThreadPoolExecutor(max_workers=20 if MODEL_MODE else 10) as ex:
        btc_job = ex.submit(_btc24_or_none, slot) if need_btc else None    # nisbatlar bilan bir vaqtda
        hist_jobs = {s: ex.submit(_model_history_or_none, s, slot) for s in todo} if MODEL_MODE else {}
        got = dict(zip(todo, ex.map(lambda s: _ratio_or_none(s, slot), todo)))
        btc24 = btc_job.result() if btc_job else None
        hists = {s: job.result() for s, job in hist_jobs.items()}
    if need_btc:
        if btc24 is None:
            logger.warning("⚠️ BTC ma'lumoti yo'q — bu safar bozor filtrisiz")
        else:
            RULE_MARKET.update(slot=slot, btc24=btc24)
    market_ok = market_allows_short(slot)
    scores = {}                     # AI model: coin → maqsadga yetish ehtimoli (0–1)
    if MODEL_MODE:
        for s in todo:
            if got.get(s) is None or hists.get(s) is None:
                continue
            try:
                scores[s] = model_score(model_features(hists[s], got[s], slot))
            except Exception as e:
                logger.error(f"❌ {s} model bahosi xatosi: {e}")
    try:
        prices = {p['symbol']: float(p['price']) for p in client.futures_symbol_ticker()}
    except Exception as e:
        logger.warning(f"⚠️ Narxlarni birdan olib bo'lmadi, har biri alohida olinadi: {e}")
        prices = {}
    delay = time.time() - slot / 1000
    if MODEL_MODE:
        any_signal = any(p >= SHORT_MODEL['threshold'] for p in scores.values())
    else:
        any_signal = any(v is not None and v <= TAKER_EDGE for v in got.values())
    if any_signal:
        logger.info(f"⏱ Kirish narxi nuqtadan {delay:.1f} s keyin olindi")

    waiting, ratios, opinions, opened, blocked = [], [], [], [], []
    btc_now = RULE_MARKET.get('btc24') if RULE_MARKET.get('slot') == slot else None
    for symbol in todo:
        if not BOT_RUNNING:
            break
        if symbol in ACTIVE_POSITIONS or len(ACTIVE_POSITIONS) >= MAX_POSITIONS:
            continue
        ratio = got.get(symbol)
        if ratio is None or (MODEL_MODE and symbol not in scores):
            waiting.append(symbol)    # keyingi daqiqada qayta so'raladi
            continue
        if MODEL_MODE:
            prob = scores[symbol]
            ratios.append(f"{symbol} {prob * 100:.0f}%")
            want = prob >= SHORT_MODEL['threshold']
            reason = (f"AI model: maqsadga yetish ehtimoli {prob * 100:.1f}% "
                      f"(chegara {SHORT_MODEL['threshold'] * 100:.1f}%)")
        else:
            prob = None
            ratios.append(f"{symbol} {ratio:.2f}")
            want = ratio <= TAKER_EDGE
            reason = f"Sotuvchilar ustun: oxirgi 5 daqiqada xarid/sotuv = {ratio:.3f} (chegara {TAKER_EDGE})"
        if want:
            if not market_ok:
                blocked.append(symbol)      # bozor filtri: BTC 24 soatda tushgan — SHORT ochilmaydi
                continue
            signal = {
                "action": "SHORT", "confidence": prob * 100 if prob is not None else 0,
                "taker_ratio": ratio, "btc24": btc_now, "reason": reason,
            }
            if GEMINI_FILTER:
                # filtr rejimi: avval Gemini so'raladi; javob bo'lmasa qoida o'zi qaror qiladi
                op = gemini_opinion(symbol, ratio)
                if op:
                    signal['gemini'] = op
                    opinions.append((symbol, op))
                    if op['verdict'] == 'KIRMA':
                        logger.info(f"⛔ {symbol}: Gemini «KIRMA» dedi ({op['prob']:.0f}%) — savdo ochilmadi")
                        continue
            if open_position(symbol, signal, position_size, None, price=prices.get(symbol)):
                opened.append(symbol)
    RULE_PENDING = waiting
    if ratios and MODEL_MODE:
        logger.info(f"🧠 Model ehtimoli (chegara {SHORT_MODEL['threshold'] * 100:.0f}%): {', '.join(ratios)}")
    elif ratios:
        logger.info(f"📊 Xarid/sotuv (chegara {TAKER_EDGE}): {', '.join(ratios)}"
                    + (f" | BTC 24 soatda {btc_now:+.2f}%" if btc_now is not None else ""))
    if blocked:
        state = "tushgan" if btc_now < 0 else "deyarli o'zgarmagan"
        logger.info(f"🌍 Bozor filtri: BTC 24 soatda {btc_now:+.2f}% — SHORT ochilmadi: {', '.join(blocked)}")
        send_telegram(f"🌍 <b>Bozor filtri</b>: BTC oxirgi 24 soatda {btc_now:+.2f}% ({state}).\n"
                      f"SHORT signali bor edi, lekin ochilmadi: {', '.join(blocked)}\n"
                      f"ℹ️ Tarixda BTC tushgan paytda SHORT biroz yomonroq ishlagan.")

    if RULE_GEMINI and not GEMINI_FILTER:
        # kuzatuv rejimi: savdolar qoida bo'yicha allaqachon ochildi (kirish narxi kechikmasin),
        # endi har biriga Gemini fikri so'raladi va faqat jurnalga yoziladi
        for symbol in opened:
            pos = ACTIVE_POSITIONS.get(symbol)
            if not pos or not BOT_RUNNING:
                continue
            op = gemini_opinion(symbol, pos['taker_ratio'])
            if op:
                set_gemini(pos, op)
                opinions.append((symbol, op))
        if opinions:
            save_journal()
    if opinions:
        GEMINI_DIGEST.extend((slot, symbol, op) for symbol, op in opinions)   # 5 soatda bir yuboriladi


def set_gemini(pos, op):
    pos['gemini_verdict'], pos['gemini_prob'], pos['gemini_reason'] = op['verdict'], op['prob'], op['reason']


def gemini_opinion(symbol, ratio):
    """Gemini'ning ikkinchi fikri qoida signaliga: {'verdict': 'SHORT'|'KIRMA', 'prob': 0–100, 'reason': str}.
    Limit tugagan, ma'lumot yoki javob yo'q bo'lsa None (qoida boti Gemini'siz davom etadi)."""
    global AI_CALLS_TODAY, AI_PAUSED_UNTIL, AI_LAST_CALL, AI_QUOTA_NOTIFIED_DATE
    if not ai_budget_ok():
        return None
    md = get_market_data(symbol)
    if not md:
        return None
    try:
        ch24 = f"{float(client.futures_ticker(symbol=symbol)['priceChangePercent']):+.1f}%"
    except Exception:
        ch24 = "noma'lum"
    try:
        funding = f"{float(client.futures_mark_price(symbol=symbol)['lastFundingRate']) * 100:+.4f}%"
    except Exception:
        funding = "noma'lum"
    price = md['current_price']
    sl, tp = calc_levels('SHORT', price)
    prompt = f"""Sen tajribali kripto futures treyderisan. Avtomatik qoida {symbol} bo'yicha SHORT ochdi/ochmoqchi.
Sening vazifang — ikkinchi fikr berish.

QOIDA NIMA DEYDI:
- Bu coin 24 soatda eng ko'p o'zgargan TOP {TOP_N} ichida (24 soatlik o'zgarish: {ch24})
- Oxirgi 5 daqiqada bozor narxida sotib olingan / sotilgan hajm nisbati {ratio:.3f} (≤ {TAKER_EDGE} — sotuvchilar ustun)
- Tarixda (2025-11..2026-11, ~94 ming holat) shunday holatlarda SHORT taxminan {RULE_HISTORY_PCT}% hollarda
  maqsadga yetgan — oddiy tanlov bilan deyarli bir xil (23–24%), ya'ni qoidaning o'zi ustunlik bermaydi;
  LONG esa hech qachon ishlamagan

SAVDO REJASI: SHORT, kirish ${price:,.6f}, stop +{STOP_LOSS_PERCENT}% (${sl:,.6f}),
maqsad −{TAKE_PROFIT_PERCENT}% (${tp:,.6f}), {LEVERAGE}x. Zarar qilmaslik uchun kamida {BREAKEVEN_WIN_PCT:.1f}% yutish kerak.

BOZOR MA'LUMOTI:
4H: RSI {md['rsi_4h']:.1f} | hajm sakrashi {md['vol_spike_4h']:.2f}x | o'zgarish {md['price_change_4h']:+.2f}% |
    oxirgi 12 soat eng yuqori ${md['highest_high_4h']:,.6f}, eng past ${md['lowest_low_4h']:,.6f}
1H: RSI {md['rsi_1h']:.1f} | hajm sakrashi {md['vol_spike_1h']:.2f}x | o'zgarish {md['price_change_1h']:+.2f}%
15M: RSI {md['rsi_15m']:.1f} | hajm sakrashi {md['vol_spike_15m']:.2f}x | o'zgarish {md['price_change_15m']:+.2f}%
Funding (8 soatlik): {funding} (manfiy bo'lsa SHORT ochgan tomon funding to'laydi)

SAVOL: narx avval {STOP_LOSS_PERCENT}% ko'tarilib stopga urilmasdan, {TAKE_PROFIT_PERCENT}% tushib maqsadga
yetish ehtimoli qancha? Halol baholang: odatiy holat {RULE_HISTORY_PCT}% atrofida. {RULE_HISTORY_PCT}% dan
aniq yuqori deb hisoblasang qaror "SHORT", aks holda "KIRMA".

FAQAT JSON (o'zbek tilida), boshqa hech narsa yozma:
{{"qaror": "SHORT" yoki "KIRMA", "ehtimol": 0-100, "sabab": "1-2 qisqa jumla"}}"""

    wait = AI_MIN_INTERVAL_SEC - (time.monotonic() - AI_LAST_CALL)
    if wait > 0:
        time.sleep(wait)
    AI_LAST_CALL = time.monotonic()
    AI_CALLS_TODAY += 1
    try:
        text, error = ask_gemini(prompt)
    except Exception as e:
        text, error = None, str(e)
    if not text:
        if error == 'quota':
            AI_PAUSED_UNTIL = datetime.utcnow() + timedelta(minutes=CREDIT_PAUSE_MIN)
            if AI_QUOTA_NOTIFIED_DATE != datetime.utcnow().date():
                AI_QUOTA_NOTIFIED_DATE = datetime.utcnow().date()
                send_telegram(f"⚠️ Gemini bepul limiti tugadi. Qoida boti savdolarni Gemini fikrisiz davom "
                              f"ettiradi, {CREDIT_PAUSE_MIN} daqiqadan keyin Gemini qayta so'raladi.")
        logger.error(f"❌ Gemini fikri olinmadi ({symbol}): {error}")
        return None
    try:
        data = json.loads(text[text.find('{'):text.rfind('}') + 1])
        verdict = 'SHORT' if str(data.get('qaror', '')).strip().upper() == 'SHORT' else 'KIRMA'
        prob = min(100.0, max(0.0, float(data.get('ehtimol', 0))))
        reason = " ".join(str(data.get('sabab', '')).split())[:300]
    except (ValueError, TypeError, AttributeError) as e:
        logger.error(f"❌ Gemini javobini o'qib bo'lmadi ({symbol}): {e} | {text[:200]}")
        return None
    logger.info(f"🤖 Gemini {symbol}: {verdict} {prob:.0f}% — {reason}")
    return {"verdict": verdict, "prob": prob, "reason": reason}


def send_gemini_digest(force=False):
    """Gemini fikrlari yig'ilib, GEMINI_DIGEST_HOURS soatda bir marta bitta xabar bo'lib yuboriladi
    (har 2 soatlik tekshiruvda emas). Xabar Telegram chegarasidan (4096 belgi) oshsa — bo'linadi."""
    global GEMINI_DIGEST_AT
    now = datetime.now(timezone.utc)
    if GEMINI_DIGEST_AT is None:
        GEMINI_DIGEST_AT = now          # birinchi xabar ishga tushgandan GEMINI_DIGEST_HOURS keyin
    if not force and now - GEMINI_DIGEST_AT < timedelta(hours=GEMINI_DIGEST_HOURS):
        return
    GEMINI_DIGEST_AT = now
    if not GEMINI_DIGEST:
        return
    items = list(GEMINI_DIGEST)
    GEMINI_DIGEST.clear()
    yes = sum(1 for _, _, op in items if op['verdict'] == 'SHORT')
    head = (f"🤖 <b>Gemini fikri</b> — oxirgi {GEMINI_DIGEST_HOURS:g} soat, {len(items)} ta signal\n"
            f"✅ SHORT: {yes} ta | ⛔ kirma: {len(items) - yes} ta")
    if GEMINI_FILTER:
        foot = "ℹ️ Gemini «kirma» degan savdolar ochilmadi."
    else:
        foot = "ℹ️ Sinov: savdolar baribir ochildi. Gemini foyda beradimi — /hisobot da solishtiriladi."
    lines = []
    for slot, symbol, op in items:
        at = datetime.fromtimestamp(slot / 1000, timezone.utc) + timedelta(hours=5)   # Toshkent vaqti
        mark = "✅" if op['verdict'] == 'SHORT' else "⛔"
        reason = op['reason'] if len(op['reason']) <= 160 else op['reason'][:157].rstrip() + "…"
        lines.append(f"{at:%H:%M} {mark} <b>{symbol}</b> {op['prob']:.0f}%: {html.escape(reason, quote=False)}")
    chunk = head
    for line in lines:
        if len(chunk) + len(line) > 3700:
            send_telegram(chunk)
            chunk = "🤖 <b>Gemini fikri</b> (davomi)"
        chunk += "\n" + line
    send_telegram(chunk + "\n" + foot)


def analysis_due():
    """Oxirgi tahlildan beri ANALYSIS_INTERVAL_MIN o'tdimi"""
    if LAST_ANALYSIS_TIME is None:
        return True
    return datetime.utcnow() - LAST_ANALYSIS_TIME >= timedelta(minutes=ANALYSIS_INTERVAL_MIN)


def rule_ai_line():
    if GEMINI_FILTER:
        return f"🤖 Gemini ({GEMINI_MODEL}) har signalni tekshiradi: «kirma» desa savdo ochilmaydi"
    if RULE_GEMINI:
        return (f"🤖 Gemini ({GEMINI_MODEL}) har savdoga ikkinchi fikr beradi — faqat yoziladi, savdoga "
                f"ta'sir qilmaydi; fikrlari {GEMINI_DIGEST_HOURS:g} soatda bitta xabar bo'lib keladi, "
                "foyda beradimi — /hisobot da solishtiriladi")
    return "🧠 AI ishlatilmaydi — qarorni shu qoida qiladi"


def startup_text(size_note, journal_note, commands_note):
    if MODEL_MODE:
        return f"""
🚀 <b>AI model boti ishga tushdi!</b>
{'━' * 35}
🔥 Har {RULE_EVERY_HOURS} soatda (00, 02, 04 … UTC) TOP {TOP_N} sakrayotgan coin tekshiriladi
{model_line()}
📉 Faqat SHORT; har coin uchun 16 ta belgi: narx o'zgarishi, hajm, xarid/sotuv, funding, soat
{size_note}
🛑 Stop Loss: {STOP_LOSS_PERCENT}% | TP: {TAKE_PROFIT_PERCENT}%
📊 Tarixda (model ko'rmagan davrlarda) {MODEL_HISTORY_WIN} yutgan, lekin foyda isbotlanmagan (har savdo −0.8% … +1.1%) — bu sinov
⏰ Keyingi tekshiruv: {next_rule_slot_text(datetime.now(timezone.utc))}
{journal_note}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{commands_note}"""
    if RULE_MODE:
        return f"""
🚀 <b>SHORT qoidasi boti ishga tushdi!</b>
{'━' * 35}
🔥 Har {RULE_EVERY_HOURS} soatda (00, 02, 04 … UTC) TOP {TOP_N} sakrayotgan coin tekshiriladi
📉 Faqat SHORT: oxirgi 5 daqiqada bozor narxida xarid/sotuv ≤ {TAKER_EDGE} bo'lsa (sotuvchilar ustun)
{market_line()}
{rule_ai_line()}
{size_note}
🛑 Stop Loss: {STOP_LOSS_PERCENT}% | TP: {TAKE_PROFIT_PERCENT}%
📊 Tarixda shu qoida {RULE_HISTORY_WIN} yutgan — tasodifiy SHORT bilan deyarli bir xil; zararsizlik uchun {BREAKEVEN_WIN_PCT:.1f}% kerak
🧾 Har stopda haqiqiy birjadagi taxminiy sirpanish ham yoziladi
⏰ Keyingi tekshiruv: {next_rule_slot_text(datetime.now(timezone.utc))}
{journal_note}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{commands_note}"""
    return f"""
🚀 <b>Smart Money AI Futures Agent ishga tushdi!</b>
{'━' * 35}
🔥 Har siklda TOP {TOP_N} volatile coin
{size_note}
{'📉 Faqat SHORT signallar (LONG ochilmaydi)' if ONLY_SHORT else '🎯 LONG va SHORT signallar'}
⏰ Bo'sh slot bo'lsa har {ANALYSIS_INTERVAL_MIN} daqiqada tahlil (pozitsiya yopilsa — darhol)
🧠 AI: {AI_NAME} ({AI_MODEL}) | chegarasi: kuniga {MAX_AI_CALLS_PER_DAY} ta chaqiruv
💪 Min confidence: {CONFIDENCE_THRESHOLD}%
🛑 Stop Loss: {STOP_LOSS_PERCENT}% | TP: {TAKE_PROFIT_PERCENT}%
{journal_note}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{commands_note}"""


def trading_loop():
    if MODEL_MODE:
        logger.info(f"🚀 AI model boti ishga tushdi: har {RULE_EVERY_HOURS} soatda TOP {TOP_N}, model ehtimoli ≥ "
                    f"{SHORT_MODEL['threshold'] * 100:.1f}% → SHORT | {LEVERAGE}x | SL {STOP_LOSS_PERCENT}% "
                    f"TP {TAKE_PROFIT_PERCENT}% | o'qitilgan: {SHORT_MODEL.get('trained_utc', '?')}")
    elif RULE_MODE:
        logger.info(f"🚀 SHORT qoidasi boti ishga tushdi: har {RULE_EVERY_HOURS} soatda TOP {TOP_N}, "
                    f"xarid/sotuv ≤ {TAKER_EDGE} → SHORT | {LEVERAGE}x | SL {STOP_LOSS_PERCENT}% TP {TAKE_PROFIT_PERCENT}%")
    else:
        logger.info("🚀 Smart Money AI Futures Agent ishga tushdi!")
        logger.info(f"📋 Har siklda TOP {TOP_N} volatile coin tahlil qilinadi")
        logger.info(f"💰 Har savdoga: bo'sh balansning {BALANCE_PERCENT * 100:.0f}% | {LEVERAGE}x | Min confidence: {CONFIDENCE_THRESHOLD}%")
        logger.info(f"⏰ Tahlil oralig'i: {ANALYSIS_INTERVAL_MIN} daqiqa | {AI_NAME} ({AI_MODEL}) chegarasi: kuniga {MAX_AI_CALLS_PER_DAY} ta")
        if SL_COOLDOWN_HOURS > 0:
            logger.info(f"⏸ Stopdan keyin o'sha coinga {SL_COOLDOWN_HOURS:g} soat qayta kirilmaydi")

    total, still_open = load_journal()
    logger.info(f"📒 Jurnal: {JOURNAL_PATH} | tiklandi: {total} ta savdo, ochiq: {still_open}")
    journal_note = "📒 Har bir signal va natijasi jurnalga yoziladi — /hisobot"
    if total:
        journal_note += f"\n♻️ Jurnaldan tiklandi: {total} ta savdo (ochiq: {still_open})"
    if not JOURNAL_PERSISTENT:
        journal_note += ("\n⚠️ Jurnal doimiy diskda emas (JOURNAL_PATH berilmagan): bot qayta ishga tushsa "
                         "jurnal yo'qolishi mumkin. Har kuni nusxasi shu chatga yuboriladi.")
    if PAPER_MODE:
        size_note = (f"📝 Qog'oz rejimi: haqiqiy pul yo'q, har savdoga ${PAPER_BALANCE * BALANCE_PERCENT:.0f} "
                     f"virtual marja ({LEVERAGE}x)")
    else:
        size_note = f"💰 Har savdoga: bo'sh balansning {BALANCE_PERCENT * 100:.0f}% ({LEVERAGE}x)"
    commands_note = ("📱 Buyruqlar: /help" if TELEGRAM_COMMANDS else
                     "📱 Buyruqlarni asosiy bot qabul qiladi: /hisobot — barcha AI'lar natijasi")

    send_telegram(startup_text(size_note, journal_note, commands_note))

    # Telegram listener alohida threadda (yonma-yon ikkinchi botda o'chiq — buyruqlarni asosiy bot o'qiydi)
    if TELEGRAM_COMMANDS:
        listener_thread = threading.Thread(target=telegram_listener, daemon=True)
        listener_thread.start()

    while BOT_RUNNING:
        try:
            if RULE_MODE:
                # qoida boti faqat 2 soatlik nuqtalarda kiradi (stopdan keyin darhol qayta kirmaydi);
                # sikl boshida — hisobot va pozitsiyalar tekshiruvi kirishni kechiktirmasin
                rule_scan()

            send_daily_report()

            prev_count = len(ACTIVE_POSITIONS)

            # Pozitsiyalarni kuzat
            if ACTIVE_POSITIONS:
                monitor_positions()

            if RULE_MODE:
                if RULE_GEMINI:
                    send_gemini_digest()
            else:
                # Yangi tahlil: pozitsiya yopilganda darhol, aks holda bo'sh slot bo'lsa
                # har ANALYSIS_INTERVAL_MIN daqiqada (oldin har ~4 daqiqada 20 ta AI chaqiruvi bo'lardi)
                just_closed = len(ACTIVE_POSITIONS) < prev_count
                if len(ACTIVE_POSITIONS) < MAX_POSITIONS and (just_closed or analysis_due()):
                    logger.info("🔄 Bo'sh slot bor → yangi tahlil boshlandi")
                    analyze_and_open()

            closed = [t for t in TRADES if t.get('status') == 'CLOSED']
            wins = sum(1 for t in closed if t['pnl'] > 0)
            total_pnl = sum(t['pnl'] for t in closed)
            logger.info(f"⏳ Ochiq: {len(ACTIVE_POSITIONS)}/{MAX_POSITIONS} | PnL: ${total_pnl:+,.2f} | Wins: {wins}/{len(closed)}")

            time.sleep(loop_sleep_seconds())  # odatda har 1 daqiqada; qoida botida nuqtaga aniq uyg'onadi

        except Exception as e:
            logger.error(f"❌ Loop xatosi: {e}")
            send_telegram(f"❌ Bot xatosi: {e}")
            time.sleep(60)

    send_telegram("🛑 Bot to'xtatildi.")
    logger.info("🛑 Bot to'xtatildi.")


if __name__ == "__main__":
    trading_loop()
