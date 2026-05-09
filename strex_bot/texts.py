"""User-facing text snippets. Centralised so they're easy to tweak."""

from __future__ import annotations

WELCOME = (
    "👋 <b>Welcome to Strex OTP Bot!</b>\n\n"
    "I help you rent virtual numbers from <b>stexsms.com</b> and forward incoming "
    "OTP/SMS to you instantly.\n\n"
    "<b>Quick start:</b>\n"
    "1️⃣ Open <b>⚙️ Settings</b> → link your Strex account\n"
    "2️⃣ Tap <b>📲 Get Number</b> and paste a range\n"
    "3️⃣ Wait — incoming OTPs are delivered here in real time\n\n"
    "Use <b>📜 History</b> any time to review past numbers and OTPs."
)

NOT_LINKED = (
    "🔒 <b>No Strex account linked</b>\n\n"
    "Tap <b>⚙️ Settings → 🔑 Link Strex Account</b> to plug in your stexsms credentials.\n"
    "Your password is stored encrypted (Fernet/AES-128) — only this bot can decrypt it."
)

LINK_PROMPT_EMAIL = (
    "🔑 <b>Step 1 / 2 — Email</b>\n\n"
    "Send your <b>stexsms.com</b> account email.\n"
    "Send /cancel to abort."
)

LINK_PROMPT_PASSWORD = (
    "🔑 <b>Step 2 / 2 — Password</b>\n\n"
    "Now send your <b>stexsms.com</b> password.\n"
    "Once verified I'll delete the message immediately. Send /cancel to abort."
)

LINK_INVALID_EMAIL = "❌ That doesn't look like an email. Try again, or send /cancel."

LINK_LOGIN_FAILED = (
    "❌ <b>Login failed:</b> {reason}\n\n"
    "Double-check the email/password on stexsms.com, then run <b>⚙️ Settings → 🔑 Link Strex Account</b> again."
)

LINK_SUCCESS = (
    "✅ <b>Linked successfully!</b>\n\n"
    "Account: <code>{email}</code>\n"
    "Username: <b>{username}</b>\n"
    "Balance: <b>${balance:.2f}</b>\n"
    "Token valid for ~<b>{ttl_h:.1f} h</b>\n\n"
    "I'll auto-renew your token whenever it gets close to expiry."
)

UNLINK_DONE = "🗑 Strex account unlinked and credentials removed from this bot."

GET_NUMBER_PROMPT = (
    "📲 <b>Get a number</b>\n\n"
    "Send the range pattern you want. Example:\n"
    "<code>2327636XXXXXX</code>\n\n"
    "Send /cancel to abort."
)

GET_NUMBER_SUCCESS = (
    "✅ <b>Number ready</b>\n\n"
    "📞 <code>{number}</code>\n"
    "🌍 {country} · {operator}\n"
    "🆔 <code>{nid}</code>\n\n"
    "Tap the number above to copy it. I'll forward incoming OTP/SMS as soon as it arrives."
)

GET_NUMBER_FAILED = "❌ Couldn't allocate a number: {reason}"

OTP_INCOMING = (
    "📨 <b>New OTP/SMS</b>\n\n"
    "📞 <code>{number}</code>\n"
    "🔢 Code: <b><code>{code}</code></b>\n\n"
    "<b>Message:</b>\n<blockquote>{message}</blockquote>"
)

OTP_INCOMING_NO_CODE = (
    "📨 <b>New SMS</b>\n\n"
    "📞 <code>{number}</code>\n"
    "<b>Message:</b>\n<blockquote>{message}</blockquote>"
)

INFO_BLOCK = (
    "👤 <b>Account</b>\n"
    "Email: <code>{email}</code>\n"
    "Username: <b>{username}</b>\n"
    "Balance: <b>${balance:.2f}</b>\n\n"
    "📊 <b>Today</b>\n"
    "OTPs: <b>{today_otp}</b>\n"
    "Earnings: <b>${today_earning:.2f}</b>\n\n"
    "📊 <b>Yesterday</b>\n"
    "OTPs: <b>{yesterday_otp}</b>\n"
    "Earnings: <b>${yesterday_earning:.2f}</b>\n\n"
    "🔐 Token TTL: <b>{ttl_h:.1f} h</b>"
)

HISTORY_EMPTY = "📜 No OTPs in your history yet. Once you receive one, it'll show up here."

ACTIVE_EMPTY = "📭 You don't have any active numbers right now."

CANCELLED = "Cancelled."

HELP = (
    "ℹ️ <b>How this bot works</b>\n\n"
    "• <b>⚙️ Settings</b> — link/unlink your Strex (stexsms.com) account.\n"
    "• <b>📲 Get Number</b> — paste a range pattern (e.g. <code>2327636XXXXXX</code>) "
    "and I'll allocate a number from that range.\n"
    "• <b>📞 My Numbers</b> — see numbers currently being polled for OTPs.\n"
    "• <b>📜 History</b> — review every OTP you've received via this bot.\n"
    "• <b>📊 Info</b> — your Strex balance and stats.\n\n"
    "<b>OTP delivery</b>\n"
    "I poll Strex every few seconds for active numbers. The moment an OTP arrives "
    "I forward it to you here.\n\n"
    "<b>Token refresh</b>\n"
    "Your stexsms.com login token is auto-refreshed before it expires, and again on "
    "any 401/403 — so you don't have to log in again.\n\n"
    "<b>Privacy</b>\n"
    "Your stexsms password is encrypted with Fernet (AES-128-CBC + HMAC) before being "
    "stored on this bot's database. Use /unlink any time to wipe it."
)
