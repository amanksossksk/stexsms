"""User-facing text snippets. Centralised so they're easy to tweak."""

from __future__ import annotations

BRAND = "🤖 <b>OTP Bot</b> · <i>Made by AMAN</i>"
FOOTER = "\n\n<i>— Made by AMAN</i>"

WELCOME = (
    "👋 <b>Welcome to OTP Bot!</b>\n"
    "<i>Made by AMAN</i>\n\n"
    "I help you rent virtual numbers and forward incoming OTP / SMS to you instantly.\n\n"
    "<b>Quick start:</b>\n"
    "1️⃣ Open <b>⚙️ Settings</b> → link your account\n"
    "2️⃣ Tap <b>📲 Get Number</b> and paste a range\n"
    "3️⃣ Tap <b>🔄 Check OTP</b> when an SMS arrives\n\n"
    "Use <b>📜 History</b> any time to review past OTPs."
)

NOT_LINKED = (
    "🔒 <b>No account linked</b>\n\n"
    "Tap <b>⚙️ Settings → 🔑 Link Account</b> to plug in your credentials.\n"
    "Your password is stored encrypted (Fernet / AES-128) — only this bot can decrypt it."
)

LINK_PROMPT_EMAIL = (
    "🔑 <b>Step 1 / 2 — Email</b>\n\nSend your account <b>email</b>.\nSend /cancel to abort."
)

LINK_PROMPT_PASSWORD = (
    "🔑 <b>Step 2 / 2 — Password</b>\n\n"
    "Now send your account <b>password</b>.\n"
    "Once verified I'll delete the message immediately. Send /cancel to abort."
)

LINK_INVALID_EMAIL = "❌ That doesn't look like an email. Try again, or send /cancel."

LINK_LOGIN_FAILED = (
    "❌ <b>Login failed:</b> {reason}\n\n"
    "Double-check your email/password, then run "
    "<b>⚙️ Settings → 🔑 Link Account</b> again."
)

LINK_SUCCESS = (
    "✅ <b>Linked successfully!</b>\n\n"
    "Account: <code>{email}</code>\n"
    "Username: <b>{username}</b>\n"
    "Balance: <b>${balance:.2f}</b>\n"
    "Token valid for ~<b>{ttl_h:.1f} h</b>\n\n"
    "I'll auto-renew your token whenever it gets close to expiry."
)

UNLINK_DONE = "🗑 Account unlinked and credentials removed from this bot."

GET_NUMBER_PROMPT = (
    "📲 <b>Get a number</b>\n\n"
    "Send the range pattern you want. Example:\n"
    "<code>2327636XXXXXX</code>\n\n"
    "Send /cancel to abort."
)

GET_NUMBER_SUCCESS = (
    "✅ <b>Number ready</b>\n\n"
    "📞 <code>{number}</code>\n"
    "🌍 {country} · {operator}\n\n"
    "Tap the number above to copy it. When the SMS / OTP arrives, hit "
    "<b>🔄 Check OTP</b> below."
)

GET_NUMBER_FAILED = "❌ Couldn't allocate a number: {reason}"

OTP_FOUND = (
    "✅ <b>OTP received</b>\n\n"
    "📞 <code>{number}</code>\n"
    "🔢 Code: <b><code>{code}</code></b>\n\n"
    "<b>Message:</b>\n<blockquote>{message}</blockquote>"
)

OTP_FOUND_NO_CODE = (
    "📨 <b>SMS received</b>\n\n"
    "📞 <code>{number}</code>\n\n"
    "<b>Message:</b>\n<blockquote>{message}</blockquote>"
)

OTP_PENDING = (
    "⏳ <b>Still waiting…</b>\n\n"
    "📞 <code>{number}</code>\n"
    "Status: <b>{status}</b>\n\n"
    "No SMS yet. Tap <b>🔄 Check Again</b> in a few seconds.\n"
    "<i>🕐 Last checked: {checked_at}</i>"
)

OTP_TERMINAL = (
    "⚠️ <b>Number is no longer active</b>\n\n"
    "📞 <code>{number}</code>\n"
    "Status: <b>{status}</b>\n\n"
    "No SMS arrived. Issue a new number with <b>📲 New Number</b> below."
)

OTP_NOT_FOUND = (
    "🔍 <b>Number not in your active list</b>\n\n"
    "Issue a new number first with <b>📲 Get Number</b>."
)

OTP_CHECK_FAILED = "❌ Couldn't fetch OTP: {reason}"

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

RANGE_ALERT = (
    "📡 <b>Range alert</b> · <code>{time}</code>\n\n"
    "🌍 <b>{country}</b> · {carrier}\n"
    "📲 <b>{app_name}</b>\n"
    "📞 <code>{number}</code>\n"
    "🎯 Range: <code>{range_pattern}</code>\n\n"
    "<b>SMS:</b>\n<blockquote>{sms}</blockquote>"
)

HELP = (
    "ℹ️ <b>How this bot works</b>\n"
    "<i>Made by AMAN</i>\n\n"
    "• <b>⚙️ Settings</b> — link / unlink your account.\n"
    "• <b>📲 Get Number</b> — paste a range pattern (e.g. <code>2327636XXXXXX</code>) "
    "and I'll allocate a number from that range.\n"
    "• <b>📞 My Numbers</b> — see your active numbers; tap any to check for the OTP.\n"
    "• <b>📜 History</b> — review every OTP you've received via this bot.\n"
    "• <b>📊 Info</b> — your balance and stats.\n\n"
    "<b>OTP check</b>\n"
    "After issuing a number, hit the <b>🔄 Check OTP</b> button to look it up. "
    "If the SMS hasn't arrived yet, just tap again in a few seconds. If you'd "
    "rather have OTPs auto-pushed instead of polled on demand, set "
    "<code>AUTO_POLL_OTPS=true</code> in your .env.\n\n"
    "<b>Token refresh</b>\n"
    "Your login token is auto-refreshed before it expires, and again on any "
    "401 / 403 — so you don't have to log in again.\n\n"
    "<b>Privacy</b>\n"
    "Your password is encrypted with Fernet (AES-128-CBC + HMAC) before being "
    "stored on this bot's database. Use /unlink any time to wipe it."
)
