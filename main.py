"""
╔══════════════════════════════════════════════════════════════╗
║   VIDEO DOWNLOADER BOT  v3  —  YouTube · TikTok · Instagram  ║
║   Facebook · X/Twitter · Reddit · Pinterest · Vimeo · more   ║
╚══════════════════════════════════════════════════════════════╝
RUN:  python main.py

সব সেটিং এই ফাইলের ভিতরেই বসানো যায় (নিচে CONFIG অংশ) — .env লাগবেই না।
চাইলে .env / host Variables দিয়েও দেওয়া যায় (সেগুলো কোডের মানের সাথে যোগ হয়)।

Optional env: BOT_TOKEN, OWNER_ID / OWNER_ID2 / OWNER_IDS (comma separated), DEV_CONTACT, DATA_DIR,
              COOKIES_FILE, PROXY_URL, COBALT_API_URL, COBALT_API_KEY, LOCAL_BOT_API,
              MAX_UPLOAD_MB, MAX_PARALLEL, AUTO_UPDATE_YTDLP (1/0)
"""
import asyncio, csv, html, importlib, importlib.util, io, logging, os, re, secrets, shutil, sqlite3
import subprocess, sys, tempfile, time
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse, quote

# ============================================================================
#                              ★  CONFIG  ★
#   এখানে সরাসরি বসিয়ে দিন — আলাদা .env বা Variables না দিলেও চলবে।
# ============================================================================
BOT_TOKEN_INLINE = "9243070674:AAHSj4Q_cSyQYwTAWoh8vMYBTme7K87DHNk"                 # যেমন: "123456:ABC-DEF..."
OWNER_IDS_INLINE = [6753121703,8639874063]                 # যেমন: [123456789, 987654321]   ← মালিকদের Telegram numeric ID
DEV_CONTACT_INLINE = "@Rafsanvai0"
PROXY_INLINE = ""                     # optional, যেমন "http://user:pass@host:port" (YouTube/IG datacenter-IP block এড়াতে)
COBALT_API_INLINE = ""                # optional fallback downloader (self-hosted cobalt API url)
COBALT_KEY_INLINE = ""
IG_API_INLINE = ""                    # আপনার PHP Instagram API-র লিংক, যেমন "https://yourdomain.com/reel.php"
IG_API_KEY_INLINE = ""                # PHP ফাইলের API_KEY যদি সেট করা থাকে (না থাকলে খালি রাখুন)

# 🌐 জেনারেল ভিডিও ডাউনলোড API (YouTube + Instagram উভয়ের জন্য ব্যবহার হয়, yt-dlp-এর আগে প্রথমে চেষ্টা হবে)
# এটা একটা GET এন্ডপয়েন্ট যার শেষে ?url=<ভিডিও লিংক> বসিয়ে কল করা হয়।
GENERIC_API_INLINE = "https://r-gengpt-api.vercel.app/api/video/download?url="
GENERIC_API_KEY_INLINE = ""           # এই API-তে Key লাগলে এখানে বসান (না লাগলে খালি রাখুন)
# ============================================================================

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

DATA_DIR = os.environ.get("DATA_DIR", ".")
os.makedirs(DATA_DIR, exist_ok=True)


def _bootstrap_ytdlp():
    """yt-dlp পুরনো হয়ে গেলে YouTube/Instagram 'DownloadError' দেয় — তাই বুট হওয়ার আগে লেটেস্টে আপডেট করা হয়
    (৬ ঘণ্টায় একবার)। নেট না থাকলে চুপচাপ স্কিপ করে।"""
    if os.environ.get("AUTO_UPDATE_YTDLP", "1") != "1":
        return
    marker = os.path.join(DATA_DIR, ".ytdlp_updated")
    try:
        if time.time() - os.path.getmtime(marker) < 6 * 3600:
            return
    except OSError:
        pass
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "--pre", "--quiet", "--disable-pip-version-check",
                        "yt-dlp[default]"], timeout=240, check=False, capture_output=True)
    except Exception:
        pass
    try:
        with open(marker, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


_bootstrap_ytdlp()

from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (FSInputFile, BufferedInputFile, Message, CallbackQuery, ErrorEvent, ReplyKeyboardMarkup,
                           KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand,
                           BotCommandScopeChat)
import aiohttp
import yt_dlp

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")


# ====================== CONFIG LOADING ======================
def _parse_owner_ids():
    ids = []
    sources = [OWNER_IDS_INLINE] + [os.environ.get(k, "") for k in ("OWNER_ID", "OWNER_ID2", "OWNER_ID_2", "OWNER_IDS")]
    for src in sources:
        toks = src if isinstance(src, (list, tuple, set)) else re.findall(r"-?\d+", str(src))
        for t in toks:
            try:
                v = int(t)
            except (TypeError, ValueError):
                continue
            if v and v not in ids:
                ids.append(v)
    if not ids:
        raise SystemExit("❌ কোনো OWNER ID নেই। ফাইলের উপরের CONFIG অংশে OWNER_IDS_INLINE = [আপনার_ID] লিখুন "
                         "(অথবা OWNER_ID variable দিন)।")
    return tuple(ids)


BOT_TOKEN = (BOT_TOKEN_INLINE or os.environ.get("BOT_TOKEN", "")).strip()
if not BOT_TOKEN:
    raise SystemExit("❌ BOT_TOKEN নেই। CONFIG অংশে BOT_TOKEN_INLINE বসান অথবা BOT_TOKEN variable দিন।")
OWNER_LIST = _parse_owner_ids()
OWNER_IDS = frozenset(OWNER_LIST)
OWNER_ID = OWNER_LIST[0]
DEV_CONTACT = os.environ.get("DEV_CONTACT", DEV_CONTACT_INLINE).strip() or "@your_username_here"
PROXY_URL = (os.environ.get("PROXY_URL", "") or PROXY_INLINE).strip()
COBALT_API = (os.environ.get("COBALT_API_URL", "") or COBALT_API_INLINE).strip()
COBALT_KEY = (os.environ.get("COBALT_API_KEY", "") or COBALT_KEY_INLINE).strip()
LOCAL_API = os.environ.get("LOCAL_BOT_API", "").strip()
IG_API = (os.environ.get("IG_API_URL", "") or IG_API_INLINE).strip()
IG_API_KEY = (os.environ.get("IG_API_KEY", "") or IG_API_KEY_INLINE).strip()
GENERIC_API = (os.environ.get("GENERIC_API_URL", "") or GENERIC_API_INLINE).strip()
GENERIC_API_KEY = (os.environ.get("GENERIC_API_KEY", "") or GENERIC_API_KEY_INLINE).strip()
MAX_UPLOAD_MB = float(os.environ.get("MAX_UPLOAD_MB", "1900" if LOCAL_API else "48"))
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)
MAX_PARALLEL = max(1, int(os.environ.get("MAX_PARALLEL", "3")))
DL_DIR = os.path.join(DATA_DIR, "downloads")
os.makedirs(DL_DIR, exist_ok=True)
COOKIES_UPLOADED = os.path.join(DATA_DIR, "cookies.txt")
BOOT_TIME = time.time()
FFMPEG = shutil.which("ffmpeg")
def _find_js():
    local = os.path.join(os.path.dirname(sys.executable), "deno")      # pip install deno → venv/bin/deno
    for n in ("deno", "node", "bun", "quickjs"):
        p = shutil.which(n) or (local if n == "deno" and os.path.isfile(local) else None)
        if p:
            return n, p
    return None, None


JS_RUNTIME, JS_PATH = _find_js()
HAS_EJS_PKG = importlib.util.find_spec("yt_dlp_ejs") is not None
BOT_USERNAME = [""]


def is_owner(uid):
    try:
        return int(uid) in OWNER_IDS
    except (TypeError, ValueError):
        return False


async def notify_owners(bot, *args, **kwargs):
    for oid in OWNER_IDS:
        try:
            await bot.send_message(oid, *args, **kwargs)
        except Exception:
            log.warning("could not notify owner %s", oid, exc_info=True)


def h(x):
    return html.escape(str(x))


def norm(e):
    return str(e).replace("\ufe0f", "")


def ytdlp_version():
    try:
        return importlib.metadata.version("yt-dlp")
    except Exception:
        try:
            return yt_dlp.version.__version__
        except Exception:
            return "?"


import importlib.metadata  # noqa: E402


# ====================== DB ======================
db = sqlite3.connect(os.path.join(DATA_DIR, "data.db"))
db.executescript("""
CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, name TEXT, username TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS downloads(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, platform TEXT,
                                     url TEXT, ok INTEGER, size_mb REAL, created INTEGER);
CREATE TABLE IF NOT EXISTS premium(emoji TEXT PRIMARY KEY, cid TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
""")


def _ensure_col(table, col, decl):
    cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


_ensure_col("users", "joined", "INTEGER")
_ensure_col("users", "last_seen", "INTEGER")
_ensure_col("downloads", "err", "TEXT")
_ensure_col("downloads", "kind", "TEXT")
_ensure_col("downloads", "took", "REAL")
db.commit()

SET = {k: v for k, v in db.execute("SELECT key, value FROM settings").fetchall()}
DEFAULTS = {"bold": "1", "open_access": "1", "maintenance": "0", "maint_msg": "", "notify_dl": "1",
            "fwd_owner": "1", "daily_limit": "0", "p_youtube": "1", "p_tiktok": "1", "p_instagram": "1",
            "p_facebook": "1", "p_other": "1"}


def setting(key, default=None):
    return SET.get(key, DEFAULTS.get(key, default if default is not None else "0"))


def set_setting(key, val):
    SET[key] = str(val)
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, str(val)))
    db.commit()


def flag(key):
    return setting(key) == "1"


def count(sql, *a):
    return db.execute(sql, a).fetchone()[0] or 0


PREMIUM = {}
for _e, _c in db.execute("SELECT emoji, cid FROM premium").fetchall():
    PREMIUM[norm(_e)] = _c


def log_dl(uid, platform, url, ok, size_mb, err=None, kind="video", took=0):
    db.execute("INSERT INTO downloads(user_id,platform,url,ok,size_mb,created,err,kind,took) VALUES(?,?,?,?,?,?,?,?,?)",
               (uid, platform, url[:300], 1 if ok else 0, size_mb or 0, int(time.time()), (err or "")[:300], kind, took))
    db.commit()


def day_start():
    return int(time.time()) // 86400 * 86400


def today_count(uid):
    return count("SELECT COUNT(*) FROM downloads WHERE user_id=? AND ok=1 AND created>=?", uid, day_start())


# ====================== premium emoji (পুরো সিস্টেম — main(2) থেকে) ======================
# /setemoji  → একটা মেসেজে এই ক্রমে প্রিমিয়াম ইমোজি পাঠান
# /setpack   → একটা emoji-pack লিংক দিলেই পুরো বট প্রিমিয়াম হয়ে যায়
# /emojimanager → এক এক স্লট আলাদা করে বদলান
SLOTS = [
    ("▶️", "YouTube"), ("🎵", "TikTok"), ("📸", "Instagram"), ("📘", "Facebook"), ("🌐", "More sites"),
    ("🔐", "Admin"), ("👑", "Owner"), ("📥", "Requests"), ("👥", "Users"), ("🚫", "Ban"),
    ("📢", "Broadcast"), ("📊", "Stats"), ("⚙️", "Settings"), ("👨‍💻", "Developer"),
    ("✅", "Success"), ("❌", "Failed"), ("⏳", "Working"), ("🟢", "Online / ON"), ("🔴", "Offline / OFF"),
    ("🔑", "Login"), ("🔙", "Back"), ("🎉", "Celebrate"), ("💎", "Premium"), ("🔗", "Link"),
    ("📎", "Attachment"), ("📩", "Inbox"), ("🧹", "Clear"), ("🔛", "Toggle on"), ("🔚", "Toggle off"),
    ("🕒", "Uptime"), ("🏓", "Ping"), ("ℹ️", "About"), ("📜", "Recent"), ("✦", "Header sparkle"),
    ("⚠️", "Warning"), ("🎬", "Video"), ("⬅", "Prev"), ("➡", "Next"), ("🎧", "Audio / MP3"),
    ("📦", "File size"), ("🎞", "Quality"), ("⏱", "Duration"), ("🔄", "Update"), ("🍪", "Cookies"),
    ("🧪", "Test"), ("🛠", "Tools"), ("🔔", "Notify"), ("🔍", "Find"), ("👤", "User"), ("🔒", "Private"),
    ("⛔", "Blocked"), ("❎", "Cancelled"), ("♻️", "Reset"), ("✨", "Sparkle"), ("🚀", "Fast"),
    ("📨", "Contact"), ("🆔", "ID"), ("🔠", "Bold"), ("🛡", "Maintenance"), ("🎛", "Controls"),
    ("🆘", "Help"), ("📈", "My stats"), ("🔥", "Fire"), ("💾", "Export"), ("📤", "Upload"),
    ("🗑", "Delete"), ("🔓", "Open access"), ("🌍", "Region"), ("🔞", "Age"), ("©️", "Copyright"),
    ("🔁", "Retry"), ("📌", "Pin"), ("📡", "Network"), ("🧊", "Cache"), ("📅", "Today"), ("🏆", "Top"),
]


def split_icon(label):
    nl = norm(label)
    for e, cid in PREMIUM.items():
        if nl.startswith(e):
            return nl[len(e):].strip(), cid
    return label, None


def ibtn(label, data, style=None):
    text, icon = split_icon(label)
    return InlineKeyboardButton(text=text, callback_data=data, style=style, icon_custom_emoji_id=icon)


def ikb(*rows):
    """rows of (label, callback_data[, style]); style = primary | success | danger"""
    return InlineKeyboardMarkup(inline_keyboard=[[ibtn(*b) for b in r] for r in rows])


def rbtn(label, style=None):
    e, name = label.split(" ", 1)
    text = name if norm(e) in PREMIUM else label
    return KeyboardButton(text=text, style=style, icon_custom_emoji_id=PREMIUM.get(norm(e)))


def ANY(label):
    return F.text.in_({label, label.split(" ", 1)[1]})


B_YT, B_TT, B_IG, B_FB = "▶️ YouTube", "🎵 TikTok", "📸 Instagram", "📘 Facebook"
B_MORE, B_MYSTATS, B_HELP = "🌐 More Sites", "📈 My Stats", "🆘 Help"
B_ADMIN, B_DEV, B_BACK = "🔐 Admin", "👨‍💻 Developer", "🔙 Back"
B_SETTINGS, B_UPTIME, B_PING, B_ABOUT = "⚙️ Settings", "🕒 Uptime", "🏓 Ping", "ℹ️ About"

PLAT = {"youtube": ("▶️", "YouTube"), "tiktok": ("🎵", "TikTok"), "instagram": ("📸", "Instagram"),
        "facebook": ("📘", "Facebook"), "other": ("🌐", "More sites")}


def hd(icon, title, sub=""):
    return f"✦ {icon} <b>{title.upper()}</b> ✦" + (f"\n<i>{sub}</i>" if sub else "") + "\n▬▬▬▬▬▬▬▬▬▬▬▬\n\n"


def tree(*lines, expand=False):
    lines = [l for l in lines if l]
    tag = "blockquote expandable" if expand else "blockquote"
    return f"<{tag}>" + "\n".join(lines) + f"</{tag.split()[0]}>"


def kb(uid):
    rows = [[rbtn(B_YT, "danger"), rbtn(B_TT, "primary")],
            [rbtn(B_IG, "primary"), rbtn(B_FB, "primary")],
            [rbtn(B_MYSTATS, "primary"), rbtn(B_HELP, "success")]]
    if is_owner(uid):
        rows.append([rbtn(B_ADMIN, "danger"), rbtn(B_SETTINGS, "primary")])
    rows.append([rbtn(B_DEV, "primary")])
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=rows)


def back_kb():
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[rbtn(B_BACK, "danger")]])


_CAPTION_METHODS = {"SendVideo", "SendAudio", "SendDocument", "SendPhoto", "EditMessageCaption"}
_TEXT_METHODS = {"SendMessage", "EditMessageText"}


def _field_of(method):
    n = type(method).__name__
    if n in _TEXT_METHODS:
        return "text"
    if n in _CAPTION_METHODS:
        return "caption"
    return None


class PremiumMW(BaseRequestMiddleware):
    """আউটগোয়িং মেসেজ/ক্যাপশনের সাধারণ ইমোজিকে প্রিমিয়াম (custom) ইমোজি বানায়।
    Self-healing: Telegram কোনো ID reject করলে (ENTITY_TEXT_INVALID) ওই ইমোজি বাদ দিয়ে plain text-এ আবার পাঠায়।"""

    async def __call__(self, make_request, bot, method):
        field = _field_of(method)
        val = getattr(method, field, None) if field else None
        original = val if isinstance(val, str) else None
        used = []
        if PREMIUM and original:
            pat = re.compile("(" + "|".join(re.escape(k) for k in sorted(PREMIUM, key=len, reverse=True)) + ")\ufe0f?")

            def _sub(mo):
                emoji, cid = mo.group(1), PREMIUM[mo.group(1)]
                used.append((emoji, cid))
                return f'<tg-emoji emoji-id="{cid}">{emoji}</tg-emoji>'

            setattr(method, field, pat.sub(_sub, original))
        try:
            return await make_request(bot, method)
        except TelegramBadRequest as e:
            if "ENTITY_TEXT_INVALID" in str(e) and original is not None:
                for emoji, cid in used:
                    if PREMIUM.get(emoji) == cid:
                        PREMIUM.pop(emoji, None)
                        db.execute("DELETE FROM premium WHERE emoji=? AND cid=?", (emoji, cid))
                db.commit()
                setattr(method, field, original)
                return await make_request(bot, method)
            raise


_BOLD_MAP = {}
for _i, _c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _BOLD_MAP[_c] = chr(0x1D400 + _i)
for _i, _c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _BOLD_MAP[_c] = chr(0x1D41A + _i)
for _i, _c in enumerate("0123456789"):
    _BOLD_MAP[_c] = chr(0x1D7CE + _i)
_DEV_ESC = html.escape(DEV_CONTACT)
# বোল্ড হবে না: HTML ট্যাগ, <code>/<pre>/<a>, লিংক, @username, HTML entity (&amp; ইত্যাদি), dev contact
_PROTECT_RE = re.compile(r"(<pre>.*?</pre>|<code>.*?</code>|<a .*?</a>|<[^>]+>|https?://[^\s<]+|@[A-Za-z0-9_]{3,32}"
                         r"|&#?\w+;|" + re.escape(_DEV_ESC) + r")", re.S)


def to_bold(text):
    out = []
    for part in _PROTECT_RE.split(text):
        if _PROTECT_RE.fullmatch(part or ""):
            out.append(part)
        else:
            out.append("".join(_BOLD_MAP.get(ch, ch) for ch in part))
    return "".join(out)


class BoldMW(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        field = _field_of(method)
        if field and flag("bold"):
            v = getattr(method, field, None)
            if isinstance(v, str) and v.strip():
                setattr(method, field, to_bold(v))
        return await make_request(bot, method)


class S(StatesGroup):
    wait_link = State()
    broadcast = State()
    emoji_pack = State()
    emoji_one = State()
    cookies = State()
    find_user = State()
    test_link = State()


# ====================== access control ======================
ACCESS_PROMPT = (
    "⏳ <b>Your access request is waiting for the owner's approval.</b>\n"
    "আপনার রিকোয়েস্ট মালিকের অনুমোদনের অপেক্ষায় আছে — অনুমোদন হলেই জানিয়ে দেব।\n\n"
    f"📨 Questions? Inbox {h(DEV_CONTACT)}"
)


class Guard(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = getattr(event, "from_user", None)
        if not u or u.is_bot:
            return
        is_msg = isinstance(event, Message)

        async def say(t):
            if is_msg:
                await event.answer(t)
            else:
                await event.answer(re.sub(r"<[^>]+>", "", t)[:190], show_alert=True)

        if is_owner(u.id):
            return await handler(event, data)
        if flag("maintenance"):
            return await say(setting("maint_msg", "") or
                             "🛠 <b>Maintenance mode</b>\nবটে এখন আপডেটের কাজ চলছে, একটু পরে আবার চেষ্টা করুন।")
        row = db.execute("SELECT status FROM users WHERE user_id=?", (u.id,)).fetchone()
        st = row[0] if row else None
        if st == "banned":
            return await say("⛔ You are permanently banned from this bot.")
        if st != "approved" and flag("open_access"):
            now = int(time.time())
            db.execute("INSERT INTO users(user_id,name,username,status,joined,last_seen) VALUES(?,?,?,'approved',?,?) "
                       "ON CONFLICT(user_id) DO UPDATE SET status='approved', last_seen=excluded.last_seen",
                       (u.id, u.full_name, u.username or "", now, now))
            db.commit()
            if st is None:
                try:
                    uname = f"@{h(u.username)}" if u.username else "—"
                    await notify_owners(data["bot"], f"🔔 <b>New user joined</b>\n👤 {h(u.full_name)} · {uname} · 🆔 <code>{u.id}</code>")
                except Exception:
                    pass
            st = "approved"
        if st == "approved":
            db.execute("UPDATE users SET last_seen=? WHERE user_id=?", (int(time.time()), u.id))
            db.commit()
            if is_msg and event.text in (B_ADMIN, B_ADMIN.split(" ", 1)[1]):
                return await say("⛔ Admin only.")
            return await handler(event, data)
        if st == "pending":
            return await say(ACCESS_PROMPT)
        now = int(time.time())
        uname = f"@{h(u.username)}" if u.username else "—"
        if flag("open_access"):
            db.execute("INSERT OR REPLACE INTO users(user_id,name,username,status,joined,last_seen) VALUES(?,?,?,'approved',?,?)",
                       (u.id, u.full_name, u.username or "", now, now))
            db.commit()
            try:
                await notify_owners(data["bot"], f"🔔 <b>New user joined</b>\n👤 {h(u.full_name)} · {uname} · 🆔 <code>{u.id}</code>")
            except Exception:
                pass
            return await handler(event, data)
        db.execute("INSERT OR REPLACE INTO users(user_id,name,username,status,joined,last_seen) VALUES(?,?,?,'pending',?,?)",
                   (u.id, u.full_name, u.username or "", now, now))
        db.commit()
        await say(ACCESS_PROMPT)
        try:
            await notify_owners(
                data["bot"], f"🔔 <b>New access request</b>\n\n👤 {h(u.full_name)}\n🔗 {uname}\n🆔 <code>{u.id}</code>",
                reply_markup=ikb([("✅ Accept", f"ap:{u.id}", "success"), ("❌ Reject", f"rj:{u.id}", "danger")]))
        except Exception:
            log.warning("owner notify failed", exc_info=True)


dp = Dispatcher(storage=MemoryStorage())
dp.message.outer_middleware(Guard())
dp.callback_query.outer_middleware(Guard())


# ====================== helpers: format ======================
def fmt_dur(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return "—"
    hh, rem = divmod(sec, 3600)
    mm, ss = divmod(rem, 60)
    return f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm}:{ss:02d}"


def bar(pct, n=12):
    pct = max(0, min(100, pct or 0))
    full = int(round(n * pct / 100))
    return "▰" * full + "▱" * (n - full)


def fmt_ago(ts):
    if not ts:
        return "—"
    d = int(time.time() - ts)
    if d < 60:
        return f"{d}s ago"
    if d < 3600:
        return f"{d // 60}m ago"
    if d < 86400:
        return f"{d // 3600}h ago"
    return f"{d // 86400}d ago"


# ====================== downloader: URL handling ======================
PLATFORM_DOMAINS = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com", "instagr.am"),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
    "other": ("x.com", "twitter.com", "threads.net", "threads.com", "reddit.com", "redd.it", "pinterest.com",
              "pin.it", "vimeo.com", "dailymotion.com", "snapchat.com", "likee.video", "twitch.tv",
              "streamable.com", "bsky.app"),
}


def detect_platform(url):
    try:
        host = urlparse(url).netloc.lower().split("@")[-1].split(":")[0]
    except Exception:
        return None
    for platform, domains in PLATFORM_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return platform
    return None


def clean_url(url, platform):
    """ট্র্যাকিং প্যারামিটার ফেলে দিয়ে লিংককে সবচেয়ে স্থিতিশীল রূপে আনে (si=, igsh=, music./m. সাবডোমেইন ইত্যাদি)।"""
    url = url.strip().rstrip(").,;>]'\"")
    try:
        p = urlparse(url)
    except Exception:
        return url
    host = p.netloc.lower()
    if platform == "youtube":
        if host in ("music.youtube.com", "m.youtube.com", "youtube.com"):
            host = "www.youtube.com"
        if "youtu.be" in host:
            return urlunparse(("https", host, p.path, "", "", ""))
        if p.path.startswith(("/shorts/", "/live/", "/embed/")):
            return urlunparse(("https", host, p.path, "", "", ""))
        v = parse_qs(p.query).get("v", [""])[0]
        if p.path == "/watch" and v:
            return urlunparse(("https", host, "/watch", "", urlencode({"v": v}), ""))
        return url
    if platform in ("instagram", "tiktok"):
        if platform == "instagram" and host != "instagr.am":
            host = "www.instagram.com"
        return urlunparse(("https", host, p.path, "", "", ""))
    return url


# ====================== downloader: engine ======================
class TooBig(Exception):
    def __init__(self, info=None):
        super().__init__("too big")
        self.info = info or {}


class DownloadFailed(Exception):
    def __init__(self, errors):
        super().__init__(errors[-1][1] if errors else "failed")
        self.errors = errors


MOBILE_UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/124.0.0.0 Mobile Safari/537.36")
YT_CLIENT_SETS = (["tv", "web_safari"], ["mweb"], ["android_vr"], ["ios"], ["web_embedded", "web"])
DEFINITIVE = {"private", "unavailable", "copyright", "unsupported"}


def active_cookies():
    env = os.environ.get("COOKIES_FILE", "").strip()
    if env and os.path.isfile(env):
        return env
    if os.path.isfile(COOKIES_UPLOADED):
        return COOKIES_UPLOADED
    return None


def classify_error(e):
    msg = str(e).lower()
    if "larger than max-filesize" in msg:
        return "size"
    if "not a bot" in msg or "confirm you" in msg and "bot" in msg:
        return "botcheck"
    if "private" in msg:
        return "private"
    if "age" in msg and ("restrict" in msg or "confirm your age" in msg or "inappropriate" in msg):
        return "age"
    if "sign in" in msg or "log in" in msg or "login" in msg or "cookies" in msg or "rate-limit reached" in msg \
            or "requires authentication" in msg:
        return "login"
    if "requested format is not available" in msg or "po token" in msg or "http error 403" in msg or "n challenge" in msg \
            or "nsig" in msg or "signature" in msg or "javascript runtime" in msg or "js runtime" in msg:
        return "format"
    if "copyright" in msg:
        return "copyright"
    if "unavailable" in msg or "not available" in msg or "removed" in msg or "has been terminated" in msg \
            or "does not exist" in msg or "404" in msg:
        if "country" in msg or "geo" in msg or "your location" in msg:
            return "geo"
        return "unavailable"
    if "geo" in msg or "country" in msg:
        return "geo"
    if "429" in msg or "too many requests" in msg or "rate limit" in msg:
        return "rate"
    if "unsupported url" in msg or "no video formats" in msg or "no video could be found" in msg:
        return "unsupported"
    if "ffmpeg" in msg or "ffprobe" in msg:
        return "ffmpeg"
    if "timed out" in msg or "connection" in msg or "network" in msg or "403" in msg:
        return "network"
    return "other"


ERR_USER = {
    "private": "🔒 এই ভিডিওটা <b>private</b> — মালিক ছাড়া কেউ দেখতে পারে না।\n<i>This video is private.</i>",
    "age": "🔞 এই ভিডিওটা <b>age-restricted</b>।\n<i>Age-restricted content can't be fetched right now.</i>",
    "unavailable": "🚫 ভিডিওটা <b>ডিলিট হয়ে গেছে বা পাওয়া যাচ্ছে না</b>।\n<i>Deleted or unavailable.</i>",
    "copyright": "©️ কপিরাইট দাবির কারণে ভিডিওটা সরিয়ে ফেলা হয়েছে।\n<i>Removed for copyright.</i>",
    "geo": "🌍 ভিডিওটা বট-সার্ভারের দেশে <b>ব্লক করা</b>।\n<i>Blocked in the server's region.</i>",
    "rate": "⏳ প্ল্যাটফর্ম এখন অনেক রিকোয়েস্ট আটকাচ্ছে — কয়েক মিনিট পর আবার দিন।\n<i>Rate-limited, retry shortly.</i>",
    "unsupported": "🔗 এই লিংকটা সাপোর্টেড নয়। সরাসরি ভিডিও/পোস্ট/রিলস লিংক দিন (প্রোফাইল বা সার্চ পেজ নয়)।\n<i>Send a direct post/video link.</i>",
    "login": "🔑 প্ল্যাটফর্ম এই ভিডিওর জন্য লগইন চাইছে। মালিককে জানানো হয়েছে — কিছুক্ষণ পর আবার চেষ্টা করুন।\n<i>Owner has been alerted.</i>",
    "botcheck": "🛡 YouTube এখন সার্ভারকে বট ভাবছে। মালিককে জানানো হয়েছে — কিছুক্ষণ পর আবার চেষ্টা করুন।\n<i>Owner has been alerted.</i>",
    "format": "🛠 ডাউনলোড-ইঞ্জিন আপডেট দরকার। মালিককে জানানো হয়েছে — একটু পর আবার চেষ্টা করুন।\n<i>Engine needs an update — owner alerted.</i>",
    "ffmpeg": "🛠 সার্ভারে ffmpeg নেই। মালিককে জানানো হয়েছে।\n<i>ffmpeg missing — owner alerted.</i>",
    "network": "📡 নেটওয়ার্ক সমস্যা হয়েছে। আবার চেষ্টা করুন।\n<i>Network hiccup — please retry.</i>",
    "other": "⚠️ ডাউনলোড করা গেল না। আবার চেষ্টা করুন বা অন্য লিংক দিন।\n<i>Download failed — please retry.</i>",
}
OWNER_FIX = {
    "botcheck": "YouTube bot-check। সমাধান: (১) Admin → Tools → Upload cookies দিয়ে YouTube cookies.txt দিন, "
                "(২) PROXY_URL (residential) বসান, (৩) Tools → Update yt-dlp।",
    "login": "Login দরকার (Instagram/age-restricted)। সমাধান: Admin → Tools → Upload cookies (logged-in ব্রাউজার থেকে "
             "এক্সপোর্ট করা cookies.txt)।",
    "format": "YouTube 403 / PO-token সমস্যা — yt-dlp nightly লাগে আর JS runtime (deno/node) লাগে। সমাধান: Admin → Tools → Update yt-dlp (এটা এখন nightly নেয়), requirements.txt-এ deno রাখুন।",
    "ffmpeg": "ffmpeg ইনস্টল নেই — nixpacks.toml-এ ffmpeg যোগ করুন।",
}
_LAST_ALERT = {}


def friendly_error(e):
    code = classify_error(e)
    return code, ERR_USER.get(code, ERR_USER["other"])


def _wipe(workdir):
    for f in os.listdir(workdir):
        if f == "cookies.txt":
            continue
        fp = os.path.join(workdir, f)
        try:
            if os.path.isdir(fp):
                shutil.rmtree(fp, ignore_errors=True)
            else:
                os.remove(fp)
        except OSError:
            pass


def _outputs(workdir):
    bad = (".part", ".ytdl", ".temp", ".txt", ".json", ".vtt", ".srt", ".webp", ".jpg", ".png")
    files = [os.path.join(workdir, f) for f in os.listdir(workdir)
             if os.path.isfile(os.path.join(workdir, f)) and not f.endswith(bad)]
    return sorted(files, key=lambda p: -os.path.getsize(p))


def _format_for(audio, height):
    if audio:
        return "bestaudio[ext=m4a]/bestaudio/best"
    if FFMPEG:
        cap = f"[height<={height}]" if height else ""
        return (f"bv*{cap}[vcodec^=avc1]+ba[ext=m4a]/bv*{cap}[ext=mp4]+ba[ext=m4a]/b{cap}[ext=mp4]/"
                f"bv*{cap}+ba/b{cap}/b")
    cap = f"[height<={height}]" if height else ""
    return f"b{cap}[ext=mp4]/b{cap}/b[ext=mp4]/b"


def _common_opts(workdir, prog):
    def hook(d):
        if d.get("status") == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            prog["pct"] = (done * 100 / tot) if tot else None
            prog["speed"] = d.get("speed")
            prog["eta"] = d.get("eta")
            prog["stage"] = "downloading"
        elif d.get("status") == "finished":
            prog["stage"] = "processing"

    o = {
        "outtmpl": os.path.join(workdir, "%(id)s.%(ext)s"),
        "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
        "merge_output_format": "mp4",
        "max_filesize": MAX_UPLOAD_BYTES,
        "geo_bypass": True, "retries": 5, "fragment_retries": 10, "extractor_retries": 3,
        "socket_timeout": 30, "nocheckcertificate": True, "concurrent_fragment_downloads": 4,
        "progress_hooks": [hook],
    }
    if PROXY_URL:
        o["proxy"] = PROXY_URL
    ck = active_cookies()
    if ck:
        try:
            dst = os.path.join(workdir, "cookies.txt")     # প্রতি ডাউনলোডে আলাদা কপি — একসাথে চললে ফাইল নষ্ট হবে না
            if not os.path.isfile(dst):
                shutil.copyfile(ck, dst)
            o["cookiefile"] = dst
        except OSError:
            pass
    if JS_RUNTIME:
        o["js_runtimes"] = {JS_RUNTIME: {"path": JS_PATH}}
    if not HAS_EJS_PKG:
        o["remote_components"] = ["ejs:github"]
    return o


def _ydl(opts):
    try:
        return yt_dlp.YoutubeDL(opts)
    except Exception:
        o = {k: v for k, v in opts.items() if k not in ("js_runtimes", "remote_components")}
        return yt_dlp.YoutubeDL(o)


def _strategies(platform):
    st = [{"label": "default", "extra": {}}]
    if platform == "youtube":
        for c in YT_CLIENT_SETS:
            st.append({"label": "+".join(c), "extra": {"extractor_args": {"youtube": {"player_client": c}}}})
    else:
        st.append({"label": "mobile-ua", "extra": {"http_headers": {"User-Agent": MOBILE_UA}}})
    if active_cookies():
        st.append({"label": "no-cookies", "extra": {"cookiefile": None}})
    return st


def _ladder(platform, audio):
    if audio:
        return [None]
    if platform == "youtube":
        return [1080, 720, 480, 360, 240]
    return [None, 720, 480, 360, 240]


def _first_entry(info):
    if info and info.get("entries"):
        for en in info["entries"]:
            if en:
                return en
    return info or {}


def blocking_download(url, platform, workdir, audio, prog):
    """থ্রেডে চলে। একাধিক কৌশল (YouTube-এ ৬টা client, অন্যদের mobile-UA, cookies ছাড়া) ক্রমান্বয়ে চেষ্টা করে।
    ফাইল বড় হলে নিজে থেকেই কম কোয়ালিটিতে নামে। Returns dict(files, info, height, method)."""
    strategies = _strategies(platform)
    errors = []
    too_big_info = None
    for si, strat in enumerate(strategies, 1):
        prog["attempt"] = (si, len(strategies), strat["label"])
        size_blocked = False
        try:
            for height in _ladder(platform, audio):
                _wipe(workdir)
                opts = _common_opts(workdir, prog)
                opts.update(strat["extra"])
                opts["format"] = _format_for(audio, height)
                if audio and FFMPEG:
                    opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                               "preferredquality": "192"}]
                prog["pct"], prog["stage"] = None, "downloading"
                try:
                    with _ydl(opts) as ydl:
                        info = ydl.extract_info(url, download=True)
                except Exception as e:
                    if classify_error(e) == "size":
                        size_blocked = True
                        too_big_info = locals().get("info") or too_big_info
                        continue
                    raise
                files = _outputs(workdir)
                ok_files = [f for f in files if os.path.getsize(f) <= MAX_UPLOAD_BYTES]
                if ok_files:
                    return {"files": ok_files[:6], "info": _first_entry(info), "height": height, "method": strat["label"]}
                size_blocked = True
                too_big_info = _first_entry(info)
            if size_blocked:
                raise TooBig(too_big_info)
        except TooBig:
            raise
        except Exception as e:
            code = classify_error(e)
            errors.append((strat["label"], str(e)[:400], code))
            log.info("strategy %s failed: %s", strat["label"], str(e)[:200])
            if code in DEFINITIVE:
                break
    raise DownloadFailed(errors)


def blocking_probe(url, platform):
    """/test কমান্ড: ডাউনলোড না করে প্রতিটি কৌশল পরীক্ষা করে রিপোর্ট দেয়।"""
    tmp = tempfile.mkdtemp(dir=DL_DIR)
    lines = []
    try:
        for strat in _strategies(platform):
            opts = _common_opts(tmp, {})
            opts.update(strat["extra"])
            opts["format"] = "best"
            opts["skip_download"] = True
            t0 = time.time()
            try:
                with _ydl(opts) as ydl:
                    info = _first_entry(ydl.extract_info(url, download=False))
                fm = len(info.get("formats") or [])
                lines.append(f"✅ <b>{h(strat['label'])}</b> — {fm} formats · {h((info.get('title') or '')[:40])} "
                             f"· {time.time() - t0:.1f}s")
            except Exception as e:
                lines.append(f"❌ <b>{h(strat['label'])}</b> — <code>{h(str(e)[:140])}</code>")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return lines


async def cobalt_fetch(url, workdir, audio):
    """ঐচ্ছিক ফলব্যাক: নিজের cobalt API সার্ভার থাকলে yt-dlp ফেল করার পর সেটা দিয়ে চেষ্টা হয়।"""
    if not COBALT_API:
        return None
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if COBALT_KEY:
        headers["Authorization"] = f"Api-Key {COBALT_KEY}"
    payload = {"url": url, "videoQuality": "1080", "downloadMode": "audio" if audio else "auto"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300)) as s:
            async with s.post(COBALT_API.rstrip("/") + "/", json=payload, headers=headers) as r:
                data = await r.json(content_type=None)
            st = data.get("status")
            if st in ("tunnel", "redirect"):
                dl, name = data.get("url"), data.get("filename") or "video.mp4"
            elif st == "picker" and data.get("picker"):
                dl, name = data["picker"][0].get("url"), "video.mp4"
            else:
                return None
            if not dl:
                return None
            path = os.path.join(workdir, re.sub(r"[^\w.\-]", "_", name)[:80])
            total = 0
            async with s.get(dl) as r:
                if r.status != 200:
                    return None
                with open(path, "wb") as f:
                    async for chunk in r.content.iter_chunked(1 << 16):
                        total += len(chunk)
                        if total > MAX_UPLOAD_BYTES:
                            return None
                        f.write(chunk)
            return {"files": [path], "info": {"title": os.path.splitext(os.path.basename(path))[0]},
                    "height": None, "method": "cobalt"}
    except Exception:
        log.warning("cobalt fallback failed", exc_info=True)
        return None


async def ig_api_fetch(url, workdir, prog):
    """আপনার PHP Instagram API (SnapSave-ভিত্তিক) দিয়ে রিল ডাউনলোড। ফেল করলে ডাকার জায়গায় yt-dlp-তে ফলব্যাক হয়।"""
    headers = {"User-Agent": "Mozilla/5.0"}
    if IG_API_KEY:
        headers["X-Api-Key"] = IG_API_KEY
    timeout = aiohttp.ClientTimeout(total=330, sock_connect=20)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(IG_API, params={"reel": url}, headers=headers) as r:
            if r.status != 200:
                raise RuntimeError(f"IG API {r.status}: {(await r.text())[:160]}")
            ctype = r.headers.get("Content-Type", "").lower()
            if "video" not in ctype and "octet" not in ctype:
                raise RuntimeError(f"IG API bad content-type: {ctype}")
            total = int(r.headers.get("Content-Length") or 0)
            if total > MAX_UPLOAD_BYTES:
                raise TooBig()
            mo = re.search(r'filename="?([^";]+)"?', r.headers.get("Content-Disposition", ""))
            name = re.sub(r"[^\w.\-]", "_", mo.group(1))[:80] if mo else "reel.mp4"
            path = os.path.join(workdir, name)
            done = 0
            with open(path, "wb") as f:
                async for chunk in r.content.iter_chunked(65536):
                    done += len(chunk)
                    if done > MAX_UPLOAD_BYTES:
                        raise TooBig()
                    f.write(chunk)
                    prog["stage"] = "downloading"
                    prog["pct"] = (done * 100 / total) if total else None
    if done < 2048:
        raise RuntimeError("IG API returned an empty file")
    return {"files": [path], "info": {"title": "Instagram Reel"}, "height": None, "method": "ig-api"}


# কোয়ালিটি বোঝার জন্য পরিচিত শব্দ/লেবেল ও তাদের আনুমানিক স্কোর (উচ্চ স্কোর = ভালো কোয়ালিটি)
_QUALITY_WORDS = (
    ("4k", 2160), ("2160p", 2160), ("uhd", 2160),
    ("1440p", 1440), ("2k", 1440),
    ("1080p", 1080), ("fullhd", 1080), ("full_hd", 1080), ("full hd", 1080), ("fhd", 1080),
    ("hdplay", 900), ("nowm", 850), ("no_watermark", 850), ("no watermark", 850),
    ("hd", 720), ("720p", 720),
    ("sd", 480), ("480p", 480),
    ("360p", 360), ("240p", 240), ("144p", 144), ("lowest", 100), ("low", 150),
)


def _quality_score(item, key_name=""):
    """আইটেম/ফিল্ড-নেইম থেকে ভিডিওর কোয়ালিটি স্কোর অনুমান করে — সব candidate-এর মধ্যে সবচেয়ে ভালো
    কোয়ালিটিরটা বেছে নেওয়ার জন্য ব্যবহার হয়। স্পষ্ট height/width নাম্বার পেলে সেটাই সরাসরি স্কোর হয়।"""
    score = 0
    texts = [str(key_name).lower()]
    if isinstance(item, dict):
        for k in ("quality", "label", "resolution", "name", "type", "format", "itag", "key"):
            v = item.get(k)
            if v is not None:
                texts.append(str(v).lower())
        for k in ("height", "width"):
            v = item.get(k)
            if isinstance(v, (int, float)) and v > 0:
                score = max(score, int(v))
    for t in texts:
        m = re.search(r"(\d{3,4})\s*p\b", t)
        if m:
            score = max(score, int(m.group(1)))
        for word, val in _QUALITY_WORDS:
            if word in t:
                score = max(score, val)
    return score


def _collect_candidates(data, key_name=""):
    """JSON রেসপন্সের ভিতরে যত জায়গায় সম্ভাব্য ভিডিও-লিংক থাকতে পারে, সবগুলো (লিংক, কোয়ালিটি-স্কোর)
    আকারে জোগাড় করে — বিভিন্ন API বিভিন্ন shape/key ব্যবহার করে বলে পুরো রেসপন্স রিকার্সিভলি স্ক্যান হয়।"""
    out = []
    if isinstance(data, str):
        if data.startswith("http") and any(x in data.lower() for x in (
                ".mp4", ".m3u8", ".mov", ".webm", ".mkv", "video", "download", "dl", "cdn", "media")):
            out.append((data, _quality_score(None, key_name)))
        return out
    if isinstance(data, list):
        for item in data:
            out.extend(_collect_candidates(item, key_name))
        return out
    if not isinstance(data, dict):
        return out

    direct_keys = ("url", "download_url", "downloadUrl", "video_url", "videoUrl", "link", "video",
                   "hd", "hdplay", "sd", "mp4", "nowm", "no_watermark", "play", "src", "file")
    for k in direct_keys:
        v = data.get(k)
        if isinstance(v, str) and v.startswith("http"):
            out.append((v, _quality_score(data, k)))

    for container_key in ("data", "result", "response", "medias", "media", "formats", "links",
                           "urls", "picker", "downloads", "qualities", "variants", "sources", "videos"):
        inner = data.get(container_key)
        if inner is not None:
            out.extend(_collect_candidates(inner, container_key))
    return out


def _pick_direct_url(data):
    """সবগুলো candidate লিংকের মধ্যে থেকে সবচেয়ে বেশি কোয়ালিটি-স্কোরওয়ালা লিংকটা বেছে নেয়
    (অর্থাৎ API যে সর্বোচ্চ কোয়ালিটি দিতে পারে, সেটাই নামানো হবে — প্রথম যেটা পাওয়া যায় সেটা না)।"""
    candidates = _collect_candidates(data)
    if not candidates:
        return None
    # একই লিংক একাধিকবার থাকলে ডুপ্লিকেট বাদ, সর্বোচ্চ স্কোর রেখে
    best = {}
    for link, score in candidates:
        if link not in best or score > best[link]:
            best[link] = score
    return max(best.items(), key=lambda kv: kv[1])[0]


def _pick_title(data, fallback="Video"):
    if isinstance(data, dict):
        for k in ("title", "caption", "description", "filename"):
            v = data.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()[:150]
        for container_key in ("data", "result", "response"):
            inner = data.get(container_key)
            if isinstance(inner, dict):
                t = _pick_title(inner, None)
                if t:
                    return t
    return fallback


async def generic_api_fetch(url, platform, workdir, prog):
    """বাইরের জেনারেল ভিডিও ডাউনলোড API (YouTube + Instagram) — প্রথমে এটা ট্রাই হয়, কাজ না করলে yt-dlp-তে ফলব্যাক হয়।
    এন্ডপয়েন্ট: GENERIC_API + urlencode(ভিডিও লিংক)। রেসপন্স JSON (এর ভিতরে ডাউনলোড লিংক) অথবা সরাসরি ভিডিও বাইট — দুটোই সাপোর্টেড।"""
    if not GENERIC_API:
        return None
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
               "Accept": "application/json, video/*;q=0.8, */*;q=0.5"}
    if GENERIC_API_KEY:
        headers["Authorization"] = f"Bearer {GENERIC_API_KEY}"
        headers["X-Api-Key"] = GENERIC_API_KEY

    sep = "" if GENERIC_API.endswith("=") else ("&url=" if "?" in GENERIC_API else "?url=")
    api_call_url = GENERIC_API + sep + quote(url, safe="")
    timeout = aiohttp.ClientTimeout(total=120, sock_connect=20)

    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(api_call_url, headers=headers) as r:
            if r.status != 200:
                raise RuntimeError(f"Generic API {r.status}: {(await r.text())[:160]}")
            ctype = r.headers.get("Content-Type", "").lower()

            # কেস ১: API সরাসরি ভিডিও বাইট ফেরত দিচ্ছে
            if "video" in ctype or "octet-stream" in ctype:
                mo = re.search(r'filename="?([^";]+)"?', r.headers.get("Content-Disposition", ""))
                name = re.sub(r"[^\w.\-]", "_", mo.group(1))[:80] if mo else f"{platform}.mp4"
                path = os.path.join(workdir, name)
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(path, "wb") as f:
                    async for chunk in r.content.iter_chunked(65536):
                        done += len(chunk)
                        if done > MAX_UPLOAD_BYTES:
                            raise TooBig()
                        f.write(chunk)
                        prog["stage"] = "downloading"
                        prog["pct"] = (done * 100 / total) if total else None
                if done < 2048:
                    raise RuntimeError("Generic API returned an empty file")
                if total and done != total:
                    raise RuntimeError(f"Generic API incomplete download ({done}/{total} bytes) — retrying via fallback")
                return {"files": [path], "info": {"title": f"{platform.title()}_Video"}, "height": None, "method": "generic-api"}

            # কেস ২: API JSON রেসপন্স দিচ্ছে, যার ভিতরে আসল ভিডিও লিংক আছে
            try:
                data = await r.json(content_type=None)
            except Exception:
                raise RuntimeError("Generic API: unreadable response")

    direct_url = _pick_direct_url(data)
    if not direct_url:
        raise RuntimeError("Generic API: no downloadable link in response")
    title = _pick_title(data, fallback=f"{platform.title()}_Video")

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300)) as sess:
        async with sess.get(direct_url, headers={"User-Agent": "Mozilla/5.0"}) as r:
            if r.status != 200:
                raise RuntimeError(f"Generic API direct link {r.status}")
            total = int(r.headers.get("Content-Length") or 0)
            path = os.path.join(workdir, f"{platform}_{secrets.token_hex(4)}.mp4")
            done = 0
            with open(path, "wb") as f:
                async for chunk in r.content.iter_chunked(1 << 16):
                    done += len(chunk)
                    if done > MAX_UPLOAD_BYTES:
                        raise TooBig()
                    f.write(chunk)
                    prog["stage"] = "downloading"
                    prog["pct"] = (done * 100 / total) if total else None
    if done < 2048:
        raise RuntimeError("Generic API returned an empty file")
    if total and done != total:
        raise RuntimeError(f"Generic API incomplete download ({done}/{total} bytes) — retrying via fallback")
    return {"files": [path], "info": {"title": title}, "height": None, "method": "generic-api"}


# ====================== downloader: Telegram side ======================
ACTIVE = set()
DL_SEM = None          # main() তে তৈরি হয় (event loop-এর ভিতরে)
LINK_CACHE = {}


def cache_link(url, platform):
    if len(LINK_CACHE) > 600:
        for k in sorted(LINK_CACHE, key=lambda k: LINK_CACHE[k][2])[:200]:
            LINK_CACHE.pop(k, None)
    tok = secrets.token_hex(4)
    LINK_CACHE[tok] = (url, platform, time.time())
    return tok


def render_progress(label_e, label, prog, queued=False):
    if queued:
        return hd("⏳", "In queue", f"{label}") + "অন্য ডাউনলোড চলছে — আপনার পালা আসছে…\n<i>Waiting for a free slot…</i>"
    stage = prog.get("stage", "start")
    att = prog.get("attempt")
    sub = f"{label_e} {label}" + (f" · method {att[0]}/{att[1]}" if att and att[0] > 1 else "")
    if stage == "processing":
        return hd("⚙️", "Processing", sub) + "ভিডিও প্রসেস/মার্জ হচ্ছে…\n<i>Merging video &amp; audio…</i>"
    pct = prog.get("pct")
    lines = []
    if pct is not None:
        lines.append(f"{bar(pct)} <b>{pct:.0f}%</b>")
    else:
        lines.append("▰▱▱▱▱▱▱▱▱▱▱▱ <b>…</b>")
    sp, eta = prog.get("speed"), prog.get("eta")
    if sp:
        lines.append(f"🚀 Speed — <b>{sp / 1048576:.1f} MB/s</b>")
    if eta:
        lines.append(f"⏱ ETA — <b>{fmt_dur(eta)}</b>")
    return (hd("⏳", "Downloading", sub) + "ডাউনলোড হচ্ছে, একটু অপেক্ষা করুন…\n" +
            tree(*lines) + "\n<i>Just a moment ✨</i>")


async def _ticker(status, label_e, label, prog, stop):
    last = ""
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=3)
        except asyncio.TimeoutError:
            pass
        if stop.is_set():
            return
        txt = render_progress(label_e, label, prog)
        if txt != last:
            last = txt
            try:
                await status.edit_text(txt)
            except TelegramRetryAfter as e:
                await asyncio.sleep(min(e.retry_after, 5))
            except Exception:
                pass


async def alert_owners_error(bot, code, url, e):
    fix = OWNER_FIX.get(code)
    if not fix:
        return
    if time.time() - _LAST_ALERT.get(code, 0) < 1800:
        return
    _LAST_ALERT[code] = time.time()
    await notify_owners(bot, hd("⚠️", "Engine alert", code) + tree(f"🔗 {h(url[:120])}", f"🧾 <code>{h(str(e)[:200])}</code>") +
                        f"\n\n🛠 {fix}\n\n<i>/test &lt;link&gt; দিয়ে প্রতিটি পদ্ধতি টেস্ট করতে পারেন।</i>")


async def do_download(bot, chat_id, user, url, platform, audio=False, reply_to=None):
    uid = user.id
    label_e, label = PLAT[platform]
    kind = "audio" if audio else "video"
    if not is_owner(uid):
        if not flag("p_" + platform):
            return await bot.send_message(chat_id, f"🚫 <b>{label}</b> ডাউনলোড এখন সাময়িকভাবে বন্ধ আছে।\n<i>Temporarily disabled by the owner.</i>")
        lim = int(setting("daily_limit", "0") or 0)
        if lim and today_count(uid) >= lim:
            return await bot.send_message(
                chat_id, hd("⛔", "Daily limit reached", f"{lim} downloads / day") +
                "আজকের ডাউনলোড লিমিট শেষ। কাল আবার আসুন! 🌙\n<i>Come back tomorrow.</i>")
    if uid in ACTIVE:
        return await bot.send_message(chat_id, "⏳ আপনার আগের ডাউনলোড এখনো চলছে — শেষ হলে নতুনটা দিন।\n<i>One download at a time please.</i>")
    ACTIVE.add(uid)
    workdir = tempfile.mkdtemp(dir=DL_DIR)
    prog = {}
    status = None
    stop = asyncio.Event()
    ticker = None
    t0 = time.time()
    try:
        url = clean_url(url, platform)
        status = await bot.send_message(chat_id, render_progress(label_e, label, prog, queued=DL_SEM.locked()),
                                        reply_to_message_id=reply_to)
        async with DL_SEM:
            ticker = asyncio.create_task(_ticker(status, label_e, label, prog, stop))
            res, err = None, None
            if platform in ("youtube", "instagram") and GENERIC_API and not audio:
                try:
                    res = await generic_api_fetch(url, platform, workdir, prog)
                except TooBig as e:
                    err = e
                except Exception as e:
                    log.info("Generic API failed, falling back: %s", str(e)[:200])
                    _wipe(workdir)
                    prog.clear()
            if res is None and err is None and platform == "instagram" and IG_API and not audio:
                try:
                    res = await ig_api_fetch(url, workdir, prog)
                except TooBig as e:
                    err = e
                except Exception as e:
                    log.info("IG API failed, falling back to yt-dlp: %s", str(e)[:200])
                    _wipe(workdir)
                    prog.clear()
            if res is None and err is None:
                try:
                    res = await asyncio.to_thread(blocking_download, url, platform, workdir, audio, prog)
                except TooBig as e:
                    err = e
                except Exception as e:
                    err = e
                    res = await cobalt_fetch(url, workdir, audio)
                    if res:
                        err = None
            stop.set()
            ticker.cancel()
        took = time.time() - t0

        if isinstance(err, TooBig):
            info = err.info or {}
            log_dl(uid, platform, url, False, 0, "too large", kind, took)
            direct = info.get("url") if platform != "youtube" else None
            txt = (hd("❌", "Too large to send", f"limit {MAX_UPLOAD_MB:.0f} MB") +
                   f"Telegram বট সর্বোচ্চ ~{MAX_UPLOAD_MB:.0f} MB পাঠাতে পারে। সবচেয়ে ছোট কোয়ালিটিও এর চেয়ে বড়।\n"
                   f"<i>Even the smallest quality exceeds the bot upload limit.</i>\n\n🔗 Original: {h(url)}")
            if direct:
                txt += f"\n\n⬇️ Direct: {h(direct)}"
            return await status.edit_text(txt, disable_web_page_preview=True)
        if err is not None:
            code, why = friendly_error(err)
            msg = str(err)
            if isinstance(err, DownloadFailed) and err.errors:
                msg = "; ".join(f"{a}: {b[:80]}" for a, b, _c in err.errors[-3:])
                codes = [c for _a, _b, c in err.errors]
                for pri in ("private", "unavailable", "copyright", "age", "botcheck", "login", "format", "geo", "rate"):
                    if pri in codes:
                        code, why = pri, ERR_USER[pri]
                        break
            log_dl(uid, platform, url, False, 0, f"{code}: {msg}", kind, took)
            log.warning("download failed [%s] %s -> %s", code, url, msg[:300])
            body = hd("❌", "Download failed") + why
            if is_owner(uid):
                body += f"\n\n🧾 <code>{h(msg[:400])}</code>\n🛠 /test {h(url[:80])}"
            await status.edit_text(body + "\n\n<i>Try another link, or /cancel.</i>")
            await alert_owners_error(bot, code, url, msg)
            return

        files, info = res["files"], res["info"]
        title = (info.get("title") or "Video")[:150]
        try:
            await status.edit_text(hd("📤", "Uploading", f"{label_e} {label}") + "টেলিগ্রামে পাঠানো হচ্ছে…\n<i>Almost there ✨</i>")
        except Exception:
            pass
        tok = cache_link(url, platform)
        total_mb = 0.0
        sent_msgs = []
        for idx, path in enumerate(files):
            size_mb = os.path.getsize(path) / 1048576
            total_mb += size_mb
            ext = os.path.splitext(path)[1].lower()
            q = f"🎞 {res['height']}p · " if res.get("height") and not audio else ""
            dur = info.get("duration")
            cap = (f"{'🎧' if audio else '🎬'} <b>{h(title)}</b>\n▬▬▬▬▬▬▬▬▬▬▬▬\n"
                   f"{label_e} {label} · {q}📦 {size_mb:.1f} MB" + (f" · ⏱ {fmt_dur(dur)}" if dur else "") +
                   (f"\n\n✨ via @{h(BOT_USERNAME[0])}" if BOT_USERNAME[0] else ""))
            rows = []
            if not audio and idx == len(files) - 1:
                rows.append([ibtn("🎧 Get MP3", f"mp3:{tok}", "primary")])
            if url.startswith("http"):
                rows[0:0] = [[InlineKeyboardButton(text=split_icon("🔗 Source")[0], url=url,
                                                   icon_custom_emoji_id=split_icon("🔗 Source")[1])]]
            markup = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
            fin = FSInputFile(path, filename=os.path.basename(path))
            if audio or ext in (".mp3", ".m4a", ".ogg", ".opus"):
                sent = await bot.send_audio(chat_id, fin, caption=cap, title=title[:60],
                                            performer=(info.get("uploader") or label)[:60], duration=int(dur or 0) or None,
                                            reply_markup=markup)
            elif ext in (".mp4", ".mov", ".m4v"):
                w, hh_ = info.get("width"), info.get("height")
                sent = await bot.send_video(chat_id, fin, caption=cap, supports_streaming=True,
                                            duration=int(dur or 0) or None,
                                            width=w if isinstance(w, int) else None,
                                            height=hh_ if isinstance(hh_, int) else None, reply_markup=markup)
            else:
                sent = await bot.send_document(chat_id, fin, caption=cap, reply_markup=markup)
            sent_msgs.append(sent)
        try:
            await status.delete()
        except Exception:
            pass
        log_dl(uid, platform, url, True, total_mb, None, kind, took)
        if not is_owner(uid):
            uname = f"@{h(user.username)}" if user.username else "—"
            if flag("notify_dl"):
                await notify_owners(bot, f"📥 <b>Download</b> · {label_e} {label}\n👤 {h(user.full_name)} ({uname}) · 🆔 <code>{uid}</code>\n"
                                         f"📦 {total_mb:.1f} MB · ⚙️ {h(res['method'])}\n🔗 {h(url)}",
                                    disable_web_page_preview=True)
            if flag("fwd_owner"):
                for oid in OWNER_IDS:
                    for sm in sent_msgs:
                        try:
                            await bot.copy_message(oid, chat_id, sm.message_id)
                        except Exception:
                            pass
    except Exception as e:
        log.exception("do_download crashed")
        log_dl(uid, platform, url, False, 0, f"crash: {e}", kind, time.time() - t0)
        try:
            if status:
                await status.edit_text(hd("❌", "Something went wrong") + "একটা অপ্রত্যাশিত সমস্যা হয়েছে, আবার চেষ্টা করুন।\n"
                                       + (f"<code>{h(str(e)[:200])}</code>" if is_owner(uid) else ""))
        except Exception:
            pass
    finally:
        stop.set()
        if ticker:
            ticker.cancel()
        ACTIVE.discard(uid)
        shutil.rmtree(workdir, ignore_errors=True)


# ====================== texts ======================
def welcome_text():
    return (
        "✨ <b>WELCOME TO THE VIDEO DOWNLOADER</b> ✨\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "▶️ YouTube · 🎵 TikTok · 📸 Instagram · 📘 Facebook · 🌐 More\n\n"
        "🚀 <b>যেকোনো লিংক পেস্ট করুন</b> — বাটন চাপতে হবে না, আমি নিজেই বুঝে ডাউনলোড করে দেব।\n"
        "🎧 ভিডিওর নিচের <b>Get MP3</b> চাপলে শুধু অডিও পাবেন।\n"
        "💎 সর্বোচ্চ কোয়ালিটি, টেলিগ্রামের সাইজে অটো-ফিট।\n\n"
        "<i>Paste any link and I'll fetch it instantly — buttons are optional.</i>\n\n"
        f"📨 Questions or want your own copy? Inbox {h(DEV_CONTACT)}\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )


def help_text():
    return (hd("🆘", "How to use", "সহজ ৩ ধাপ") +
            tree("1️⃣ ভিডিওর লিংক কপি করুন",
                 "2️⃣ এই চ্যাটে পেস্ট করুন (বাটন লাগবে না)",
                 "3️⃣ ভিডিও চলে আসবে 🎬") +
            "\n\n" + tree(
                "▶️ YouTube — videos, shorts, live replays",
                "🎵 TikTok — without hassle",
                "📸 Instagram — reels &amp; posts",
                "📘 Facebook — videos &amp; reels",
                "🌐 X/Twitter, Reddit, Pinterest, Vimeo, Threads…") +
            "\n\n<b>Commands</b>\n"
            "• <code>/mp3 &lt;link&gt;</code> — শুধু অডিও (MP3)\n"
            "• <code>/mystats</code> — আপনার ডাউনলোড সংখ্যা\n"
            "• <code>/cancel</code> — বাতিল\n\n"
            f"⚠️ Max file size ≈ <b>{MAX_UPLOAD_MB:.0f} MB</b> (Telegram limit) — বড় হলে অটো কম কোয়ালিটিতে নামে।\n"
            "🔒 Private ভিডিও ডাউনলোড করা সম্ভব নয়।")


# ====================== basic handlers ======================
@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(welcome_text())
    await m.answer(hd("🎬", "Video downloader", f"welcome, {h(m.from_user.first_name)}") +
                   "যেকোনো সাপোর্টেড লিংক এখানে পেস্ট করুন 👇\n<i>Or pick a platform below.</i>",
                   reply_markup=kb(m.from_user.id))


@dp.message(Command("help"))
@dp.message(ANY(B_HELP))
async def help_cmd(m: Message):
    await m.answer(help_text(), reply_markup=kb(m.from_user.id))


@dp.message(Command("cancel"))
@dp.message(ANY(B_BACK))
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("❎ Cancelled. / বাতিল করা হয়েছে।", reply_markup=kb(m.from_user.id))


async def _ask_link(m: Message, state: FSMContext, label, platform):
    await state.set_state(S.wait_link)
    await state.update_data(platform=platform)
    name = label.split(" ", 1)[1]
    await m.answer(hd(label.split(" ", 1)[0], f"{name} download") +
                   f"{name} এর লিংক পাঠান।\n<i>Send the {name} link.</i>\n\n/cancel to abort.", reply_markup=back_kb())


for _label, _platform in ((B_YT, "youtube"), (B_TT, "tiktok"), (B_IG, "instagram"), (B_FB, "facebook"), (B_MORE, "other")):
    def _make(label=_label, platform=_platform):
        async def _ask(m: Message, state: FSMContext):
            await _ask_link(m, state, label, platform)
        return _ask
    dp.message(ANY(_label))(_make())

URL_RE = re.compile(r"https?://[^\s<>\"']+")


def extract_links(text, limit=3):
    seen, out = set(), []
    for u in URL_RE.findall(text or ""):
        u = u.rstrip(").,;]")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:limit]


async def handle_links(m: Message, links, audio=False):
    done = 0
    for url in links:
        platform = detect_platform(url)
        if not platform:
            await m.answer("🔗 লিংকটা দেখলাম, কিন্তু এই সাইট এখনো সাপোর্টেড নয়।\n"
                           "<i>Supported: YouTube, TikTok, Instagram, Facebook, X, Reddit, Pinterest, Vimeo…</i>")
            continue
        await do_download(m.bot, m.chat.id, m.from_user, url, platform, audio=audio, reply_to=m.message_id)
        done += 1
    if done:
        await m.answer("আরেকটা লিংক পাঠান 👇 <i>Send another link anytime.</i>", reply_markup=kb(m.from_user.id))


@dp.message(S.wait_link)
async def got_link(m: Message, state: FSMContext):
    links = extract_links(m.text)
    if not links:
        return await m.answer("❌ http:// বা https:// দিয়ে শুরু হওয়া সঠিক লিংক দিন, অথবা /cancel।")
    await state.clear()
    await handle_links(m, links)


@dp.message(Command("mp3"))
async def mp3_cmd(m: Message):
    links = extract_links(m.text)
    if not links:
        return await m.answer("ব্যবহার: <code>/mp3 https://…</code>")
    await handle_links(m, links, audio=True)


@dp.callback_query(F.data.startswith("mp3:"))
async def mp3_cb(c: CallbackQuery):
    item = LINK_CACHE.get(c.data.split(":", 1)[1])
    if not item:
        return await c.answer("এই বাটনের মেয়াদ শেষ — লিংকটা আবার পাঠান।", show_alert=True)
    await c.answer("🎧 MP3 তৈরি হচ্ছে…")
    await do_download(c.bot, c.message.chat.id, c.from_user, item[0], item[1], audio=True)


@dp.message(Command("mystats"))
@dp.message(ANY(B_MYSTATS))
async def mystats(m: Message):
    uid = m.from_user.id
    ok = count("SELECT COUNT(*) FROM downloads WHERE user_id=? AND ok=1", uid)
    bad = count("SELECT COUNT(*) FROM downloads WHERE user_id=? AND ok=0", uid)
    mb = count("SELECT SUM(size_mb) FROM downloads WHERE user_id=? AND ok=1", uid)
    lim = int(setting("daily_limit", "0") or 0)
    await m.answer(hd("📈", "My stats", h(m.from_user.full_name)) +
                   tree(f"✅ Downloads — <b>{ok}</b>", f"❌ Failed — <b>{bad}</b>", f"📦 Data — <b>{mb:.0f} MB</b>",
                        f"📅 Today — <b>{today_count(uid)}</b>" + (f" / {lim}" if lim and not is_owner(uid) else "")),
                   reply_markup=kb(uid))


@dp.message(ANY(B_DEV))
async def dev_btn(m: Message):
    await m.answer(hd("👨‍💻", "Developer", "need help or want your own copy?") +
                   tree(f"📨 Contact — <b>{h(DEV_CONTACT)}</b>"), reply_markup=kb(m.from_user.id))


@dp.message(ANY(B_UPTIME))
async def uptime_btn(m: Message):
    secs = int(time.time() - BOOT_TIME)
    d, rem = divmod(secs, 86400); hrs, rem = divmod(rem, 3600); mins, sec = divmod(rem, 60)
    parts = ([f"{d}d"] if d else []) + ([f"{hrs}h"] if hrs or d else []) + [f"{mins}m", f"{sec}s"]
    await m.answer(hd("🕒", "Uptime") + tree("🟢 Online — <b>" + " ".join(parts) + "</b>"), reply_markup=kb(m.from_user.id))


@dp.message(ANY(B_PING))
async def ping_btn(m: Message):
    t0 = time.time()
    sent = await m.answer("🏓 Pinging...")
    ms = int((time.time() - t0) * 1000)
    try:
        await sent.edit_text(hd("🏓", "Pong", f"{ms} ms"))
    except Exception:
        pass


@dp.message(ANY(B_ABOUT))
async def about_btn(m: Message):
    total = count("SELECT COUNT(*) FROM downloads WHERE ok=1")
    users = count("SELECT COUNT(*) FROM users WHERE status='approved'")
    await m.answer(hd("ℹ️", "About this bot") +
                   tree("🎬 Video Downloader — YouTube · TikTok · Instagram · Facebook + more",
                        f"✅ Downloads delivered — <b>{total}</b>",
                        f"👥 Users — <b>{users}</b>",
                        f"📦 Max file — <b>{MAX_UPLOAD_MB:.0f} MB</b>",
                        f"👨‍💻 Developer — <b>{h(DEV_CONTACT)}</b>"), reply_markup=kb(m.from_user.id))


# ====================== settings (owner) ======================
def v_settings():
    txt = hd("⚙️", "Settings") + tree(f"🔠 Bold messages — <b>{'🔛 ON' if flag('bold') else '🔚 OFF'}</b>",
                                      f"💎 Premium emoji set — <b>{len(PREMIUM)}</b>")
    return txt, ikb([("🔠 Toggle Bold", "set:bold")],
                    [("💎 Emoji Manager", "set:emj"), ("♻️ Reset Emoji", "set:reset")],
                    [("🔙 Close", "x:close")])


@dp.message(ANY(B_SETTINGS))
async def settings_btn(m: Message):
    if not is_owner(m.from_user.id):
        return
    txt, markup = v_settings()
    await m.answer(txt, reply_markup=markup)


@dp.callback_query(F.data == "x:close")
async def close_cb(c: CallbackQuery):
    try:
        await c.message.delete()
    except Exception:
        pass
    await c.answer()


@dp.callback_query(F.data.startswith("set:"))
async def settings_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    act = c.data.split(":", 1)[1]
    if act == "emj":
        txt, markup = v_emoji_manager(0)
        await c.message.answer(txt, reply_markup=markup)
        return await c.answer()
    if act == "bold":
        set_setting("bold", "0" if flag("bold") else "1")
    elif act == "reset":
        PREMIUM.clear()
        db.execute("DELETE FROM premium"); db.commit()
    txt, markup = v_settings()
    try:
        await c.message.edit_text(txt, reply_markup=markup)
    except Exception:
        pass
    await c.answer("Updated")


@dp.message(Command("boldon"))
async def boldon(m: Message):
    if is_owner(m.from_user.id):
        set_setting("bold", "1")
        await m.answer("🔛 Bold messages: ON")


@dp.message(Command("boldoff"))
async def boldoff(m: Message):
    if is_owner(m.from_user.id):
        set_setting("bold", "0")
        await m.answer("🔚 Bold messages: OFF")


# ====================== premium emoji commands ======================
@dp.message(Command("setemoji"))
async def setemoji(m: Message, state: FSMContext):
    if not is_owner(m.from_user.id):
        return
    await state.set_state(S.emoji_pack)
    lst = "\n".join(f"{i}. {e}  {d}" for i, (e, d) in enumerate(SLOTS, 1))
    await m.answer(hd("💎", "Premium emoji setup", "owner account needs Telegram Premium") +
                   "এক মেসেজে এই ক্রমে প্রিমিয়াম ইমোজি পাঠান (মাঝে স্পেস চলবে):\n\n"
                   f"{lst}\n\nকম পাঠালে শুধু প্রথম কয়টা সেট হবে। /cancel বাতিল।", reply_markup=back_kb())


@dp.message(S.emoji_pack)
async def setemoji_do(m: Message, state: FSMContext):
    ents = [e for e in (m.entities or []) if e.type == "custom_emoji"]
    if not ents:
        return await m.answer("❌ কোনো প্রিমিয়াম ইমোজি পাওয়া যায়নি। আবার পাঠান, অথবা /cancel।")
    for e, (slot, _d) in zip(ents, SLOTS):
        PREMIUM[norm(slot)] = e.custom_emoji_id
        db.execute("INSERT OR REPLACE INTO premium(emoji,cid) VALUES(?,?)", (norm(slot), e.custom_emoji_id))
    db.commit()
    await state.clear()
    n = min(len(ents), len(SLOTS))
    await m.answer(hd("🎉", "Premium emoji saved", f"{n} of {len(SLOTS)} set") + "মেনু ও সব মেসেজে এখন এগুলো ব্যবহার হবে।",
                   reply_markup=kb(m.from_user.id))


@dp.message(Command("setpack"))
async def setpack(m: Message):
    if not is_owner(m.from_user.id):
        return
    args = (m.text or "").split()[1:]
    names = [re.sub(r".*/(?:addemoji|addstickers)/", "", a).strip("/ ") for a in args]
    if not names:
        return await m.answer(hd("💎", "Premium emoji pack", "one link = whole bot turns premium") +
                              "পাঠান:\n<code>/setpack https://t.me/addemoji/PackName</code>\n\n"
                              "লিংক পাওয়ার উপায়: যেকোনো প্রিমিয়াম ইমোজি চাপুন → প্যাকের নাম চাপুন → Share → Copy link।\n"
                              "একাধিক প্যাক স্পেস দিয়ে দেওয়া যায়।")
    by_emoji, pool, errs = {}, [], []
    for n in names:
        try:
            ss = await m.bot.get_sticker_set(n)
        except Exception as e:
            errs.append(f"{h(n)}: {h(e)}")
            continue
        for st in ss.stickers:
            cid = getattr(st, "custom_emoji_id", None)
            if cid:
                by_emoji.setdefault(norm(st.emoji or ""), cid)
                if cid not in pool:
                    pool.append(cid)
    if not pool:
        return await m.answer("❌ প্যাকটা পড়া গেল না (এটা অবশ্যই custom EMOJI pack হতে হবে)।\n" + "\n".join(errs))
    chosen = {}
    for slot, _d in SLOTS:
        if norm(slot) in by_emoji:
            chosen[norm(slot)] = by_emoji[norm(slot)]
    exact = len(chosen)
    spare = [c for c in pool if c not in chosen.values()]
    for slot, _d in SLOTS:
        if norm(slot) not in chosen and spare:
            chosen[norm(slot)] = spare.pop(0)
    for e, cid in by_emoji.items():
        if e and e not in chosen:
            chosen[e] = cid
    for e, cid in chosen.items():
        PREMIUM[e] = cid
        db.execute("INSERT OR REPLACE INTO premium(emoji,cid) VALUES(?,?)", (e, cid))
    db.commit()
    await m.answer(hd("🎉", "Premium pack applied", f"{len(chosen)} emoji ready") +
                   f"💎 Exact matches — <b>{exact}</b>\n⚡ Filled from pack — <b>{len(chosen) - exact}</b>\n\n"
                   "মেনু + সব মেসেজ + ভিডিও ক্যাপশনে এখন প্রিমিয়াম ইমোজি।", reply_markup=kb(m.from_user.id))


@dp.message(Command("resetemoji"))
async def resetemoji(m: Message):
    if not is_owner(m.from_user.id):
        return
    PREMIUM.clear()
    db.execute("DELETE FROM premium"); db.commit()
    await m.answer("♻️ Premium emoji cleared.", reply_markup=kb(m.from_user.id))


@dp.message(Command("emojiid"))
async def emojiid_help(m: Message):
    if is_owner(m.from_user.id):
        await m.answer("যেকোনো প্রিমিয়াম ইমোজি পাঠান — আমি তার ID বলে দেব।")


EMJ_PAGE = 8


def _unique_slots():
    seen = {}
    for e, d in SLOTS:
        seen.setdefault(norm(e), d)
    return list(seen.items())


def v_emoji_manager(page=0):
    items = _unique_slots()
    pages = max(1, (len(items) + EMJ_PAGE - 1) // EMJ_PAGE)
    page = max(0, min(page, pages - 1))
    lines, rows = [], []
    for i in range(page * EMJ_PAGE, min(len(items), (page + 1) * EMJ_PAGE)):
        e, d = items[i]
        lines.append(f"{'🟢' if e in PREMIUM else '⚪'} {e}  {d}")
        rows.append([(f"{e} {d}", f"emj:pick:{i}")])
    nav = []
    if page > 0:
        nav.append(("⬅ Prev", f"emj:page:{page - 1}"))
    nav.append((f"{page + 1}/{pages}", "emj:noop"))
    if page < pages - 1:
        nav.append(("Next ➡", f"emj:page:{page + 1}"))
    rows.append(nav)
    rows.append([("🔙 Close", "x:close")])
    return (hd("💎", "Emoji manager", "🟢 = premium set · ⚪ = default") + "\n".join(lines) +
            "\n\nএকটা রো চাপুন, তারপর ওই স্লটের জন্য একটা প্রিমিয়াম ইমোজি পাঠান।"), ikb(*rows)


@dp.message(Command("emojimanager"))
async def emoji_manager_cmd(m: Message):
    if is_owner(m.from_user.id):
        txt, markup = v_emoji_manager(0)
        await m.answer(txt, reply_markup=markup)


@dp.callback_query(F.data.startswith("emj:"))
async def emoji_manager_cb(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    parts = c.data.split(":")
    act = parts[1]
    if act == "noop":
        return await c.answer()
    if act == "page":
        txt, markup = v_emoji_manager(int(parts[2]))
        try:
            await c.message.edit_text(txt, reply_markup=markup)
        except Exception:
            pass
        return await c.answer()
    if act == "pick":
        items = _unique_slots()
        i = int(parts[2])
        if i >= len(items):
            return await c.answer()
        emoji = items[i][0]
        await state.set_state(S.emoji_one)
        await state.update_data(slot_emoji=emoji)
        cur = PREMIUM.get(emoji)
        await c.message.answer(f"💎 Setting premium emoji for: {emoji}\n\n"
                               f"Current: {'set' if cur else 'default (not set)'}\n\n"
                               "একটা প্রিমিয়াম ইমোজি পাঠান, অথবা /cancel।", reply_markup=back_kb())
        return await c.answer()


@dp.message(S.emoji_one)
async def emoji_one_do(m: Message, state: FSMContext):
    slot = (await state.get_data()).get("slot_emoji")
    ents = [e for e in (m.entities or []) if e.type == "custom_emoji"]
    if not ents:
        return await m.answer("❌ ওটা প্রিমিয়াম ইমোজি ছিল না। একটা প্রিমিয়াম ইমোজি পাঠান, অথবা /cancel।")
    cid = ents[0].custom_emoji_id
    PREMIUM[norm(slot)] = cid
    db.execute("INSERT OR REPLACE INTO premium(emoji,cid) VALUES(?,?)", (norm(slot), cid)); db.commit()
    await state.clear()
    await m.answer(f"✅ Saved for {slot}.", reply_markup=kb(m.from_user.id))
    txt, markup = v_emoji_manager(0)
    await m.answer(txt, reply_markup=markup)


# ====================== admin panel ======================
def v_panel():
    pend = count("SELECT COUNT(*) FROM users WHERE status='pending'")
    appr = count("SELECT COUNT(*) FROM users WHERE status='approved'")
    dls = count("SELECT COUNT(*) FROM downloads WHERE ok=1")
    fails = count("SELECT COUNT(*) FROM downloads WHERE ok=0")
    tdy = count("SELECT COUNT(*) FROM downloads WHERE ok=1 AND created>=?", day_start())
    modes = []
    if flag("maintenance"):
        modes.append("🛡 Maintenance ON")
    if flag("open_access"):
        modes.append("🔓 Open access ON")
    txt = (hd("🔐", "Admin panel", f"yt-dlp {h(ytdlp_version())}") +
           tree(f"👥 Approved users — <b>{appr}</b>", f"⏳ Pending — <b>{pend}</b>",
                f"✅ Downloads done — <b>{dls}</b> (today <b>{tdy}</b>)", f"❌ Downloads failed — <b>{fails}</b>",
                f"🔄 Active now — <b>{len(ACTIVE)}</b>", *modes))
    return txt, ikb([(f"📥 Requests · {pend}", "adm:req", "primary"), ("📊 Stats", "adm:stats", "success")],
                    [("👥 Users", "adm:users:0"), ("🔍 Find user", "adm:find")],
                    [("📜 Recent", "adm:recent", "primary"), ("❌ Failures", "adm:fails", "danger")],
                    [("🎛 Controls", "adm:ctl", "primary"), ("📅 Limits", "adm:lim")],
                    [("🛠 Tools", "adm:tools", "success"), ("💎 Emoji", "set:emj")],
                    [("📢 Broadcast", "adm:bc", "danger")])


BACK_HOME = ("🔙 Back", "adm:home")


def v_recent():
    rows = db.execute("SELECT user_id, platform, ok, size_mb, created, kind FROM downloads ORDER BY id DESC LIMIT 15").fetchall()
    lines = []
    for uid, platform, ok, size_mb, created, kind in rows:
        when = time.strftime("%m-%d %H:%M", time.localtime(created))
        lines.append(f"{'✅' if ok else '❌'} {h((platform or '').title())}{' 🎧' if kind == 'audio' else ''} · {size_mb:.1f} MB · 🆔 {uid}\n   <i>{when}</i>")
    return hd("📜", "Recent downloads") + ("\n".join(lines) if lines else "No downloads yet."), ikb([BACK_HOME])


def v_fails():
    rows = db.execute("SELECT user_id, platform, url, err, created FROM downloads WHERE ok=0 ORDER BY id DESC LIMIT 8").fetchall()
    lines = [f"❌ {h((p or '').title())} · 🆔 {u} · <i>{fmt_ago(c)}</i>\n   <code>{h((e or '')[:110])}</code>" for u, p, _url, e, c in rows]
    return hd("❌", "Recent failures") + ("\n\n".join(lines) if lines else "No failures 🎉"), ikb(
        [("🧪 Test a link", "tool:test")], [BACK_HOME])


def v_req():
    rows = db.execute("SELECT user_id, name FROM users WHERE status='pending'").fetchall()
    txt = hd("📥", "Requests") + ("\n".join(f"• {h(n or '—')} | 🆔 <code>{i}</code>" for i, n in rows) if rows else "No pending requests.")
    btns = [[(f"✅ {(n or str(i))[:14]}", f"ap:{i}", "success"), (f"❌ {(n or str(i))[:14]}", f"rj:{i}", "danger")] for i, n in rows[:25]]
    if rows:
        btns.append([("✅ Approve all", "ua:aall:0", "success")])
    return txt, ikb(*btns, [BACK_HOME])


USERS_PAGE = 8
ST_ICON = {"approved": "✅", "rejected": "❌", "banned": "⛔", "pending": "⏳"}


def v_users(page=0):
    total = count("SELECT COUNT(*) FROM users")
    pages = max(1, (total + USERS_PAGE - 1) // USERS_PAGE)
    page = max(0, min(page, pages - 1))
    rows = db.execute("SELECT user_id, name, status FROM users ORDER BY COALESCE(last_seen, joined, 0) DESC LIMIT ? OFFSET ?",
                      (USERS_PAGE, page * USERS_PAGE)).fetchall()
    btns = [[(f"{ST_ICON.get(s, '•')} {(n or str(i))[:22]}", f"usr:{i}")] for i, n, s in rows]
    nav = []
    if page > 0:
        nav.append(("⬅ Prev", f"adm:users:{page - 1}"))
    nav.append((f"{page + 1}/{pages}", "emj:noop"))
    if page < pages - 1:
        nav.append(("Next ➡", f"adm:users:{page + 1}"))
    return (hd("👥", "Users", f"{total} total") + "ইউজার চাপলে ডিটেইলস ও অ্যাকশন পাবেন।"), ikb(*btns, nav, [BACK_HOME])


def v_user(uid):
    r = db.execute("SELECT user_id, name, username, status, joined, last_seen FROM users WHERE user_id=?", (uid,)).fetchone()
    if not r:
        return hd("🔍", "User") + "পাওয়া যায়নি।", ikb([BACK_HOME])
    i, n, un, st, joined, seen = r
    ok = count("SELECT COUNT(*) FROM downloads WHERE user_id=? AND ok=1", i)
    bad = count("SELECT COUNT(*) FROM downloads WHERE user_id=? AND ok=0", i)
    mb = count("SELECT SUM(size_mb) FROM downloads WHERE user_id=? AND ok=1", i)
    txt = hd("👤", "User card") + tree(
        f"👤 {h(n or '—')}", f"🔗 {('@' + h(un)) if un else '—'}", f"🆔 <code>{i}</code>",
        f"{ST_ICON.get(st, '•')} Status — <b>{h(st)}</b>",
        f"📅 Joined — <b>{time.strftime('%Y-%m-%d', time.localtime(joined)) if joined else '—'}</b>",
        f"🕒 Last seen — <b>{fmt_ago(seen)}</b>",
        f"✅ {ok} downloads · ❌ {bad} failed · 📦 {mb:.0f} MB · 📅 today {today_count(i)}")
    row = []
    if st != "approved":
        row.append(("✅ Approve", f"ua:ap:{i}", "success"))
    if st != "banned":
        row.append(("🚫 Ban", f"ua:ban:{i}", "danger"))
    else:
        row.append(("🔓 Unban", f"ua:unban:{i}", "success"))
    return txt, ikb(row, [("🔙 Users", "adm:users:0")])


def v_stats():
    rows = db.execute("SELECT platform, COUNT(*), SUM(size_mb) FROM downloads WHERE ok=1 GROUP BY platform").fetchall()
    lines = [f"{PLAT.get(p, ('•', p))[0]} {h(p.title())} — <b>{n}</b> files · <b>{(mb or 0):.0f} MB</b>" for p, n, mb in rows] or ["No downloads yet."]
    ok = count("SELECT COUNT(*) FROM downloads WHERE ok=1")
    bad = count("SELECT COUNT(*) FROM downloads WHERE ok=0")
    rate = f"{ok * 100 / (ok + bad):.0f}%" if ok + bad else "—"
    wk = count("SELECT COUNT(*) FROM downloads WHERE ok=1 AND created>=?", int(time.time()) - 7 * 86400)
    mp3 = count("SELECT COUNT(*) FROM downloads WHERE ok=1 AND kind='audio'")
    top = db.execute("SELECT d.user_id, COALESCE(u.name,''), COUNT(*) c FROM downloads d LEFT JOIN users u ON u.user_id=d.user_id "
                     "WHERE d.ok=1 GROUP BY d.user_id ORDER BY c DESC LIMIT 5").fetchall()
    toplines = [f"{k}. {h(n[:18] or i)} — <b>{c}</b>" for k, (i, n, c) in enumerate(top, 1)] or ["—"]
    txt = (hd("📊", "Stats") + tree(*lines) + "\n\n" +
           tree(f"✅ Success rate — <b>{rate}</b>", f"📅 Today — <b>{count('SELECT COUNT(*) FROM downloads WHERE ok=1 AND created>=?', day_start())}</b>",
                f"📈 Last 7 days — <b>{wk}</b>", f"🎧 MP3 — <b>{mp3}</b>") + "\n\n🏆 <b>Top users</b>\n" + tree(*toplines))
    return txt, ikb([BACK_HOME])


CTL_KEYS = [("open_access", "🔓 Open access (approval লাগবে না)"), ("maintenance", "🛡 Maintenance mode"),
            ("notify_dl", "🔔 Notify me on downloads"), ("fwd_owner", "📎 Forward videos to me"),
            ("p_youtube", "▶️ YouTube"), ("p_tiktok", "🎵 TikTok"), ("p_instagram", "📸 Instagram"),
            ("p_facebook", "📘 Facebook"), ("p_other", "🌐 More sites")]


def v_controls():
    rows = []
    for k, lbl in CTL_KEYS:
        on = flag(k)
        rows.append([(f"{'🟢' if on else '🔴'} {lbl}", f"tg:{k}", "success" if on else "danger")])
    rows.append([BACK_HOME])
    return hd("🎛", "Controls", "tap to toggle") + "🟢 = ON · 🔴 = OFF", ikb(*rows)


def v_limits():
    cur = int(setting("daily_limit", "0") or 0)
    rows = [[(f"{'✅ ' if cur == n else ''}{'Unlimited' if n == 0 else n}", f"lim:{n}", "success" if cur == n else "primary") for n in (0, 5, 10)],
            [(f"{'✅ ' if cur == n else ''}{n}", f"lim:{n}", "success" if cur == n else "primary") for n in (20, 50, 100)],
            [BACK_HOME]]
    return hd("📅", "Daily limit", "per user · owners exempt") + tree(f"📅 Current — <b>{'Unlimited' if not cur else str(cur) + ' / day'}</b>"), ikb(*rows)


def v_tools():
    ck = active_cookies()
    txt = (hd("🛠", "Tools", "engine status") + tree(
        f"🔄 yt-dlp — <b>{h(ytdlp_version())}</b>",
        f"🎞 ffmpeg — <b>{'✅ yes' if FFMPEG else '❌ missing (HD merge/MP3 off)'}</b>",
        f"⚙️ JS runtime — <b>{h(JS_RUNTIME) if JS_RUNTIME else '❌ none (YouTube may fail)'}</b>",
        f"🍪 Cookies — <b>{'✅ loaded' if ck else '— none'}</b>",
        f"📡 Proxy — <b>{'✅ set' if PROXY_URL else '— none'}</b>",
        f"🔁 Cobalt fallback — <b>{'✅ set' if COBALT_API else '— none'}</b>",
        f"📸 Instagram API — <b>{'✅ set' if IG_API else '— none'}</b>",
        f"🌐 Generic API (YT+IG) — <b>{'✅ set' if GENERIC_API else '— none'}</b>",
        f"📦 Max upload — <b>{MAX_UPLOAD_MB:.0f} MB</b>{' (local API)' if LOCAL_API else ''}"))
    return txt, ikb([("🔄 Update yt-dlp", "tool:update", "primary"), ("🧪 Test link", "tool:test", "success")],
                    [("🍪 Upload cookies", "tool:cookies", "primary"), ("🗑 Delete cookies", "tool:delcookies", "danger")],
                    [("🧹 Clear temp", "tool:clean"), ("💾 Export users", "tool:export")],
                    [BACK_HOME])


@dp.message(Command("panel"))
@dp.message(ANY(B_ADMIN))
async def admin_panel(m: Message):
    if not is_owner(m.from_user.id):
        return await m.answer("⛔ Admin only.")
    txt, k = v_panel()
    await m.answer(txt, reply_markup=k)


async def show(c: CallbackQuery, view):
    text, markup = view
    try:
        await c.message.edit_text(text, reply_markup=markup)
    except Exception:
        try:
            await c.message.answer(text, reply_markup=markup)
        except Exception:
            pass


@dp.callback_query(F.data.startswith("adm:"))
async def admin_cb(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    parts = c.data.split(":")
    act = parts[1]
    views = {"home": v_panel, "req": v_req, "stats": v_stats, "recent": v_recent, "fails": v_fails,
             "ctl": v_controls, "lim": v_limits, "tools": v_tools}
    if act in views:
        await show(c, views[act]())
    elif act == "users":
        await show(c, v_users(int(parts[2]) if len(parts) > 2 else 0))
    elif act == "find":
        await state.set_state(S.find_user)
        await c.message.answer(hd("🔍", "Find user") + "ইউজারের ID বা @username পাঠান।\n\n/cancel to abort.", reply_markup=back_kb())
    elif act == "bc":
        await state.set_state(S.broadcast)
        await c.message.answer(hd("📢", "Broadcast") + "সব approved ইউজারকে যে মেসেজ পাঠাতে চান সেটা পাঠান (টেক্সট/ছবি/ভিডিও যেকোনো কিছু)।\n\n/cancel to abort.",
                               reply_markup=back_kb())
    await c.answer()


@dp.callback_query(F.data.startswith("tg:"))
async def toggle_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    k = c.data.split(":", 1)[1]
    if k in dict(CTL_KEYS):
        set_setting(k, "0" if flag(k) else "1")
        if k == "maintenance" and flag(k):
            await c.message.answer("🛡 Maintenance ON — শুধু owner বট ব্যবহার করতে পারবে। মেসেজ বদলাতে: <code>/maintmsg আপনার টেক্সট</code>")
    await show(c, v_controls())
    await c.answer("Updated")


@dp.message(Command("maintmsg"))
async def maintmsg(m: Message):
    if is_owner(m.from_user.id):
        t = (m.text or "").split(maxsplit=1)
        set_setting("maint_msg", t[1] if len(t) > 1 else "")
        await m.answer("✅ Maintenance message saved.")


@dp.callback_query(F.data.startswith("lim:"))
async def limit_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    set_setting("daily_limit", int(c.data.split(":")[1]))
    await show(c, v_limits())
    await c.answer("Saved")


@dp.callback_query(F.data.startswith("usr:"))
async def user_card_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    await show(c, v_user(int(c.data.split(":")[1])))
    await c.answer()


async def _set_status(bot, uid, status, tell=None):
    db.execute("INSERT INTO users(user_id,name,username,status,joined) VALUES(?,?,?,?,?) "
               "ON CONFLICT(user_id) DO UPDATE SET status=excluded.status", (uid, str(uid), "", status, int(time.time())))
    db.commit()
    if tell:
        try:
            await bot.send_message(uid, tell)
        except Exception:
            pass


@dp.callback_query(F.data.startswith("ua:"))
async def user_action_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    _, act, uid = c.data.split(":")
    uid = int(uid)
    if act == "aall":
        rows = db.execute("SELECT user_id FROM users WHERE status='pending'").fetchall()
        for (i,) in rows:
            await _set_status(c.bot, i, "approved", "✅ আপনার অ্যাক্সেস অনুমোদিত হয়েছে! /start দিয়ে শুরু করুন।")
        await show(c, v_req())
        return await c.answer(f"Approved {len(rows)}")
    if is_owner(uid) and act == "ban":
        return await c.answer("❌ Owner-কে ban করা যায় না।", show_alert=True)
    if act == "ap":
        await _set_status(c.bot, uid, "approved", "✅ আপনার অ্যাক্সেস অনুমোদিত হয়েছে! /start দিয়ে শুরু করুন।")
    elif act == "ban":
        await _set_status(c.bot, uid, "banned", "⛔ You have been permanently banned from this bot.")
    elif act == "unban":
        await _set_status(c.bot, uid, "approved", "✅ আপনার ban তুলে নেওয়া হয়েছে। /start দিন।")
    await show(c, v_user(uid))
    await c.answer("Done")


@dp.callback_query(F.data.startswith("ap:") | F.data.startswith("rj:"))
async def ap_rj_cb(c: CallbackQuery):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    act, uid = c.data.split(":")
    uid = int(uid)
    status = "approved" if act == "ap" else "rejected"
    db.execute("UPDATE users SET status=? WHERE user_id=?", (status, uid)); db.commit()
    msg = ("✅ <b>আপনার অ্যাক্সেস অনুমোদিত হয়েছে!</b> 🎉\n/start দিয়ে শুরু করুন।" if act == "ap"
           else "❌ আপনার অ্যাক্সেস রিকোয়েস্ট বাতিল করা হয়েছে।")
    try:
        await c.bot.send_message(uid, msg)
    except Exception:
        pass
    try:
        await c.message.edit_text((c.message.text or "") + f"\n\n{'✅ Accepted' if act == 'ap' else '❌ Rejected'}")
    except Exception:
        pass
    await c.answer("Done")


def _parse_uid(text):
    t = (text or "").strip().lstrip("@")
    if t.lstrip("-").isdigit():
        return int(t)
    r = db.execute("SELECT user_id FROM users WHERE LOWER(username)=?", (t.lower(),)).fetchone()
    return r[0] if r else None


@dp.message(S.find_user)
async def find_user_do(m: Message, state: FSMContext):
    await state.clear()
    uid = _parse_uid(m.text)
    if uid is None:
        return await m.answer("❌ ইউজার পাওয়া যায়নি।", reply_markup=kb(m.from_user.id))
    txt, markup = v_user(uid)
    await m.answer(txt, reply_markup=markup)


@dp.message(Command("user"))
async def user_cmd(m: Message):
    if not is_owner(m.from_user.id):
        return
    a = (m.text or "").split(maxsplit=1)
    uid = _parse_uid(a[1]) if len(a) > 1 else None
    if uid is None:
        return await m.answer("Usage: /user USER_ID বা @username")
    txt, markup = v_user(uid)
    await m.answer(txt, reply_markup=markup)


@dp.message(Command("ban"))
async def ban_cmd(m: Message):
    if not is_owner(m.from_user.id):
        return
    a = (m.text or "").split()[1:]
    if not a or not a[0].lstrip("-").isdigit():
        return await m.answer("Usage: /ban USER_ID")
    uid = int(a[0])
    if is_owner(uid):
        return await m.answer("❌ Can't ban an owner.")
    await _set_status(m.bot, uid, "banned", "⛔ You have been permanently banned from this bot.")
    await m.answer(f"🚫 User {uid} banned.")


@dp.message(Command("unban"))
async def unban_cmd(m: Message):
    if not is_owner(m.from_user.id):
        return
    a = (m.text or "").split()[1:]
    if not a or not a[0].lstrip("-").isdigit():
        return await m.answer("Usage: /unban USER_ID")
    await _set_status(m.bot, int(a[0]), "approved", "✅ আপনার ban তুলে নেওয়া হয়েছে। /start দিন।")
    await m.answer(f"✅ User {a[0]} unbanned.")


@dp.message(S.broadcast)
async def broadcast_do(m: Message, state: FSMContext):
    await state.clear()
    users = db.execute("SELECT user_id FROM users WHERE status='approved'").fetchall()
    note = await m.answer(f"📢 Sending to {len(users)} users…")
    ok = fail = 0
    for (uid,) in users:
        try:
            await m.bot.copy_message(uid, m.chat.id, m.message_id)
            ok += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
            try:
                await m.bot.copy_message(uid, m.chat.id, m.message_id)
                ok += 1
            except Exception:
                fail += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    try:
        await note.delete()
    except Exception:
        pass
    await m.answer(hd("📢", "Broadcast done") + tree(f"✅ Delivered — <b>{ok}</b>", f"❌ Failed — <b>{fail}</b>"), reply_markup=kb(m.from_user.id))


# ====================== tools: update / cookies / test / export ======================
async def pip_update():
    p = await asyncio.create_subprocess_exec(sys.executable, "-m", "pip", "install", "-U", "--pre", "--quiet",
                                             "--disable-pip-version-check", "yt-dlp[default]",
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(p.communicate(), 300)
    return p.returncode, out.decode(errors="ignore")[-400:]


def restart_process():
    os.execv(sys.executable, [sys.executable] + sys.argv)


async def run_update(bot, chat_id):
    old = ytdlp_version()
    msg = await bot.send_message(chat_id, "🔄 yt-dlp আপডেট হচ্ছে… <i>(১-২ মিনিট লাগতে পারে)</i>")
    try:
        rc, out = await pip_update()
    except Exception as e:
        return await msg.edit_text(f"❌ Update failed: <code>{h(e)}</code>")
    importlib.invalidate_caches()
    new = ytdlp_version()
    if rc != 0:
        return await msg.edit_text(f"❌ Update failed (code {rc})\n<code>{h(out)}</code>")
    if new != old:
        await msg.edit_text(hd("🎉", "Updated", f"{h(old)} → {h(new)}") + "নতুন ভার্সন চালু করতে বট রিস্টার্ট হচ্ছে…")
        await asyncio.sleep(1.5)
        restart_process()
    await msg.edit_text(hd("✅", "Already latest", h(new)) + "yt-dlp ইতিমধ্যে সর্বশেষ ভার্সনে আছে।")


@dp.message(Command("update"))
async def update_cmd(m: Message):
    if is_owner(m.from_user.id):
        await run_update(m.bot, m.chat.id)


@dp.callback_query(F.data.startswith("tool:"))
async def tool_cb(c: CallbackQuery, state: FSMContext):
    if not is_owner(c.from_user.id):
        return await c.answer("⛔ Admin only", show_alert=True)
    act = c.data.split(":", 1)[1]
    if act == "update":
        await c.answer("Updating…")
        return await run_update(c.bot, c.message.chat.id)
    if act == "cookies":
        await state.set_state(S.cookies)
        await c.message.answer(hd("🍪", "Upload cookies", "Netscape format") +
                               "লগইন করা ব্রাউজার থেকে এক্সপোর্ট করা <b>cookies.txt</b> ফাইলটা এখানে পাঠান।\n\n"
                               "• Instagram + YouTube দুটোর কুকি একই ফাইলে থাকলে সবচেয়ে ভালো।\n"
                               "• Chrome/Firefox এক্সটেনশন \"Get cookies.txt LOCALLY\" ব্যবহার করুন।\n"
                               "• ⚠️ এটা আপনার একাউন্টের লগইন — কাউকে দেবেন না; পাঠানোর পর চ্যাট থেকে মেসেজটা ডিলিট করে দিন।\n"
                               "• ভালো হয় একটা আলাদা (dummy) একাউন্টের কুকি ব্যবহার করলে।\n\n/cancel to abort.",
                               reply_markup=back_kb())
    elif act == "delcookies":
        try:
            os.remove(COOKIES_UPLOADED)
            await c.message.answer("🗑 Uploaded cookies deleted.")
        except OSError:
            await c.message.answer("কোনো uploaded cookies নেই।")
    elif act == "clean":
        if ACTIVE:
            return await c.answer("এখন ডাউনলোড চলছে — শেষ হলে আবার চাপুন।", show_alert=True)
        n = 0
        for f in os.listdir(DL_DIR):
            shutil.rmtree(os.path.join(DL_DIR, f), ignore_errors=True)
            n += 1
        await c.message.answer(f"🧹 Cleared {n} temp folders.")
    elif act == "export":
        rows = db.execute("SELECT user_id,name,username,status,joined,last_seen FROM users").fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["user_id", "name", "username", "status", "joined", "last_seen"])
        w.writerows(rows)
        await c.message.answer_document(BufferedInputFile(buf.getvalue().encode("utf-8-sig"), filename="users.csv"),
                                        caption="💾 Users export")
    elif act == "test":
        await state.set_state(S.test_link)
        await c.message.answer(hd("🧪", "Test link") + "একটা লিংক পাঠান — ডাউনলোড না করে সব পদ্ধতি টেস্ট করে রিপোর্ট দেব।\n\n/cancel to abort.",
                               reply_markup=back_kb())
    await c.answer()


@dp.message(S.cookies, F.document)
async def cookies_do(m: Message, state: FSMContext):
    doc = m.document
    if (doc.file_size or 0) > 3 * 1024 * 1024:
        return await m.answer("❌ ফাইল অনেক বড় (৩ MB এর বেশি)।")
    buf = io.BytesIO()
    await m.bot.download(doc, destination=buf)
    txt = buf.getvalue().decode("utf-8", "ignore")
    if "\t" not in txt:
        return await m.answer("❌ এটা Netscape cookies.txt ফরম্যাট মনে হচ্ছে না। আবার চেষ্টা করুন বা /cancel।")
    with open(COOKIES_UPLOADED, "w", encoding="utf-8") as f:
        f.write(txt)
    doms = {ln.split("\t")[0].lstrip(".") for ln in txt.splitlines() if ln and not ln.startswith("#") and "\t" in ln}
    has = lambda d: any(d in x for x in doms)
    await state.clear()
    await m.answer(hd("🍪", "Cookies saved") + tree(
        f"▶️ YouTube — <b>{'✅' if has('youtube') or has('google') else '—'}</b>",
        f"📸 Instagram — <b>{'✅' if has('instagram') else '—'}</b>",
        f"📘 Facebook — <b>{'✅' if has('facebook') else '—'}</b>",
        f"🎵 TikTok — <b>{'✅' if has('tiktok') else '—'}</b>") +
        "\nএখন থেকেই কাজ করবে (রিস্টার্ট লাগবে না)। নিরাপত্তার জন্য ফাইলের মেসেজটা ডিলিট করুন।", reply_markup=kb(m.from_user.id))


@dp.message(S.cookies)
async def cookies_wrong(m: Message):
    await m.answer("📎 cookies.txt ফাইলটা (document হিসেবে) পাঠান, অথবা /cancel।")


@dp.message(Command("cookies"))
async def cookies_cmd(m: Message, state: FSMContext):
    if is_owner(m.from_user.id):
        await state.set_state(S.cookies)
        await m.answer("🍪 cookies.txt ফাইলটা পাঠান (বা /cancel)।", reply_markup=back_kb())


@dp.message(Command("delcookies"))
async def delcookies_cmd(m: Message):
    if is_owner(m.from_user.id):
        try:
            os.remove(COOKIES_UPLOADED)
            await m.answer("🗑 Uploaded cookies deleted.")
        except OSError:
            await m.answer("কোনো uploaded cookies নেই।")


async def run_test(m: Message, url):
    platform = detect_platform(url)
    if not platform:
        return await m.answer("🔗 সাপোর্টেড নয় এমন সাইট।")
    url = clean_url(url, platform)
    note = await m.answer("🧪 Testing all methods…")
    lines = await asyncio.to_thread(blocking_probe, url, platform)
    await note.edit_text(hd("🧪", "Test report", PLAT[platform][1]) + "\n".join(lines) +
                         f"\n\n🔄 yt-dlp {h(ytdlp_version())} · ⚙️ JS {h(JS_RUNTIME or 'none')} · 🍪 {'yes' if active_cookies() else 'no'}",
                         disable_web_page_preview=True)


@dp.message(S.test_link)
async def test_state(m: Message, state: FSMContext):
    await state.clear()
    links = extract_links(m.text, 1)
    if not links:
        return await m.answer("❌ লিংক পাওয়া যায়নি।", reply_markup=kb(m.from_user.id))
    await run_test(m, links[0])


@dp.message(Command("test"))
async def test_cmd(m: Message):
    if not is_owner(m.from_user.id):
        return
    links = extract_links(m.text, 1)
    if not links:
        return await m.answer("Usage: <code>/test https://…</code>")
    await run_test(m, links[0])


@dp.message(Command("diag"))
async def diag_cmd(m: Message):
    if is_owner(m.from_user.id):
        txt, markup = v_tools()
        await m.answer(txt, reply_markup=markup)


# ====================== auto link detection (বাটন ছাড়াই) + fallbacks ======================
@dp.message(StateFilter(None), F.text.regexp(r"https?://\S+"))
async def auto_link(m: Message):
    """যেকোনো সাপোর্টেড লিংক সরাসরি চ্যাটে পেস্ট করলেই ডাউনলোড শুরু।"""
    await handle_links(m, extract_links(m.text))


def has_custom_emoji(m: Message):
    return is_owner(m.from_user.id) and any(e.type == "custom_emoji" for e in (m.entities or []))


@dp.message(StateFilter(None), has_custom_emoji)
async def emoji_ids(m: Message):
    lines = [f"{h(e.extract_from(m.text))} → <code>{e.custom_emoji_id}</code>" for e in m.entities if e.type == "custom_emoji"]
    await m.answer("\n".join(lines) + "\n\n/setemoji বা /setpack দিয়ে অটো সেভ হয় — কোড এডিট লাগে না।")


@dp.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def fallback_text(m: Message):
    await m.answer("🔗 একটা ভিডিও লিংক পাঠান — আমি ডাউনলোড করে দেব।\n<i>Paste a video link to begin.</i>", reply_markup=kb(m.from_user.id))


@dp.errors()
async def global_error_handler(event: ErrorEvent):
    exc = event.exception
    log.exception("unhandled update error", exc_info=(type(exc), exc, exc.__traceback__))
    upd = event.update
    try:
        if upd.message:
            await upd.message.answer("⚠️ দুঃখিত, সাময়িক সমস্যা হয়েছে। আবার চেষ্টা করুন।")
        elif upd.callback_query:
            await upd.callback_query.answer("⚠️ Error — try again", show_alert=True)
    except Exception:
        pass
    return True


# ====================== background jobs + main ======================
async def temp_cleaner():
    while True:
        await asyncio.sleep(1800)
        now = time.time()
        for f in os.listdir(DL_DIR):
            fp = os.path.join(DL_DIR, f)
            try:
                if now - os.path.getmtime(fp) > 3600:
                    shutil.rmtree(fp, ignore_errors=True)
            except OSError:
                pass
        for k in [k for k, v in LINK_CACHE.items() if now - v[2] > 86400]:
            LINK_CACHE.pop(k, None)


async def auto_updater(bot):
    """প্রতি ১২ ঘণ্টায় yt-dlp আপডেট চেক — নতুন ভার্সন এলে কোনো ডাউনলোড না চললে নিজে রিস্টার্ট হয়।"""
    if os.environ.get("AUTO_UPDATE_YTDLP", "1") != "1":
        return
    while True:
        await asyncio.sleep(12 * 3600)
        try:
            old = ytdlp_version()
            rc, _ = await pip_update()
            importlib.invalidate_caches()
            if rc == 0 and ytdlp_version() != old:
                while ACTIVE:
                    await asyncio.sleep(10)
                await notify_owners(bot, f"🔄 yt-dlp auto-updated <b>{h(old)} → {h(ytdlp_version())}</b> — restarting…")
                await asyncio.sleep(1)
                restart_process()
        except Exception:
            log.warning("auto update failed", exc_info=True)


async def main():
    global DL_SEM
    DL_SEM = asyncio.Semaphore(MAX_PARALLEL)
    if LOCAL_API:
        from aiogram.client.telegram import TelegramAPIServer
        session = AiohttpSession(api=TelegramAPIServer.from_base(LOCAL_API, is_local=True), timeout=3600)
    else:
        session = AiohttpSession(timeout=900)
    bot = Bot(BOT_TOKEN, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(PremiumMW())
    bot.session.middleware(BoldMW())
    try:
        me = await bot.get_me()
        BOT_USERNAME[0] = me.username or ""
    except Exception:
        log.warning("get_me failed", exc_info=True)
    try:
        user_cmds = [BotCommand(command="start", description="Start / শুরু"), BotCommand(command="help", description="How to use / সাহায্য"),
                     BotCommand(command="mp3", description="Audio only / শুধু অডিও"), BotCommand(command="mystats", description="My stats"),
                     BotCommand(command="cancel", description="Cancel")]
        await bot.set_my_commands(user_cmds)
        owner_cmds = user_cmds + [BotCommand(command="panel", description="Admin panel"), BotCommand(command="test", description="Test a link"),
                                  BotCommand(command="update", description="Update yt-dlp"), BotCommand(command="cookies", description="Upload cookies"),
                                  BotCommand(command="setpack", description="Premium emoji pack"), BotCommand(command="setemoji", description="Premium emoji setup"),
                                  BotCommand(command="emojimanager", description="Emoji manager"), BotCommand(command="diag", description="Engine status")]
        for oid in OWNER_IDS:
            try:
                await bot.set_my_commands(owner_cmds, scope=BotCommandScopeChat(chat_id=oid))
            except Exception:
                pass
    except Exception:
        log.warning("set commands failed", exc_info=True)
    warn = []
    if not FFMPEG:
        warn.append("⚠️ ffmpeg নেই — HD merge ও MP3 বন্ধ")
    if not JS_RUNTIME:
        warn.append("⚠️ nodejs/deno নেই — YouTube ফেল করতে পারে")
    try:
        await notify_owners(bot, "🟢 <b>Bot started.</b>\n" + tree(f"🔄 yt-dlp <b>{h(ytdlp_version())}</b>",
                                                                   f"🎞 ffmpeg <b>{'✅' if FFMPEG else '❌'}</b> · ⚙️ JS <b>{h(JS_RUNTIME or '❌')}</b>",
                                                                   f"🍪 cookies <b>{'✅' if active_cookies() else '—'}</b>", *warn))
    except Exception:
        pass
    asyncio.create_task(temp_cleaner())
    asyncio.create_task(auto_updater(bot))
    log.info("Bot startup complete. owners=%s", sorted(OWNER_IDS))
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
