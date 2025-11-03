# Gmail Cleaner (Tk) — README (with Pipenv)

A simple **desktop GUI** (Python + Tkinter) to **preview, archive, trash, or permanently delete** Gmail messages by **keywords** and/or **sender emails**. Designed for **personal use** with your own Gmail account.

> **Important note:** On some accounts, **Permanent Delete** via API may not work due to permission/scope quirks in Testing‑mode apps. In that case, **Trash** works reliably. You can then either **Empty Trash** manually from Gmail later, or let Gmail **auto‑delete after 30 days**.

---

## ✨ Features

* Search by **keywords** and/or **From addresses** (comma/newline separated)
* Scope toggle: **Inbox only** or **All Mail** (uncheck)
* **Limit** results for quick tests
* **Preview (dry-run)** shows From + Subject (no changes)
* **Archive** (remove INBOX), **Trash** (recoverable), **Delete** (permanent; may be restricted on some accounts)
* Progress bar + log
* Uses only free/bundled libs (Tkinter + Google API client)

---

## 🧰 Requirements

* Python **3.9+** (Windows, macOS, Linux)
* Either **pip** or **Pipenv** for dependency management (recommended: Pipenv)

### Option A — Plain pip

```bash
pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

### Option B — Pipenv (recommended)

```bash
# Install Pipenv if needed
python -m pip install --user pipenv

# Create a project-local virtualenv (recommended)
# Linux/macOS
export PIPENV_VENV_IN_PROJECT=1
# Windows PowerShell
$env:PIPENV_VENV_IN_PROJECT = "1"

# Initialize the env (choose your Python)
pipenv --python 3.11

# Install runtime deps
pipenv install google-api-python-client google-auth-httplib2 google-auth-oauthlib

# (Optional) dev tooling
pipenv install --dev black ruff
```

> After this, use `pipenv run ...` to execute commands (examples below), or `pipenv shell` to activate the venv.

---

## 🔐 One-time Google OAuth setup (free)

You do **not** need billing to use the Gmail API personally.

1. **Google Cloud Console** → create/select a project.
2. **Enable Gmail API**: APIs & Services → **Library** → "Gmail API" → **Enable**.
3. **OAuth consent screen**: User type **External** → fill *App name*, support email, developer email → add yourself under **Test users** → keep **Testing** status.
4. **Create OAuth client**: Credentials → **Create credentials** → **OAuth client ID** → **Desktop app** → **Download** JSON as **`credentials.json`** next to the script.
5. First run opens a browser → sign in → **Allow** → creates **`token.json`** locally.

**Scope requested:** `https://www.googleapis.com/auth/gmail.modify` (read, archive, trash, **permanent delete** via API). If Delete fails with insufficient scopes, set scope to `https://mail.google.com/`, delete `token.json`, and re-auth. If it *still* fails, use **Trash** and empty your Gmail Trash manually or wait 30 days.

---

## 📦 Project layout (suggested)

```
cleanup_gmail/
├─ cleanup_tk.py          # the app (your script)
├─ credentials.json       # OAuth client (do not commit)
└─ token.json             # created after first auth (do not commit)
```

**.gitignore additions**

```gitignore
credentials.json
token.json
.venv/
```

---

## ▶️ Run

### With Pipenv (recommended)

```bash
# One-off (no subshell):
pipenv run python cleanup_tk.py

# Or activate a shell first, then run:
pipenv shell
python cleanup_tk.py
```

### With plain pip

```bash
python cleanup_tk.py
```

(Windows PowerShell)

```powershell
python .\cleanup_tk.py
```

---

## 🖱️ Using the app

1. **Keywords**: words/phrases (comma/newline). Multi-word phrases are auto-quoted.
2. **From**: one or more emails (comma/newline), e.g. `news@example.com`.
3. **Search Inbox only**: check to limit to Inbox; uncheck to include All Mail.
4. **Limit**: cap results while testing (e.g., 10–50).
5. **Action**: Preview (no changes), Archive, Trash, or **Delete (permanent!)**.
6. **Run** and confirm destructive actions when prompted.

**Query logic:** senders are OR'd; keywords are OR'd; groups are AND-combined. Example:
`(from:a@example OR from:b@example) (refund OR "special offer") [in:inbox]`

---

## 🧪 Safe workflow

1. **Preview** with a small **Limit**.
2. Try **Trash** on a tiny set (recoverable).
3. Use **Delete** for larger batches once confident. If Delete is blocked, use **Trash** and **Empty Trash** in Gmail, or let Gmail auto‑delete in **30 days**.

---

## 🔧 Troubleshooting

**403 insufficientPermissions on Delete/Trash**
Delete `token.json` and re-run so the app re-requests the right scope. If still failing, switch scope to `https://mail.google.com/`, delete `token.json`, and re-auth. If that still fails on permanent delete, rely on **Trash** + **Empty Trash**.

**`credentials.json` not found**
Place it in the same folder as the script, named exactly `credentials.json`.

**Preview shows 0**
Uncheck **Search Inbox only** to include archived mail. Simplify keywords. Verify sender address exactly.

**Too many matches; slow**
Use **Limit** and refine filters, process in batches.

---

## 🔒 Privacy & Security

* `credentials.json` and `token.json` are local; keep them private and out of Git.
* Revoke access anytime: Google Account → Security → Third‑party access.

---

## 🧹 Uninstall / Reset

Delete the project folder (and `token.json`). Optionally delete the Cloud project.

---

## ✅ Quick start with Pipenv (copy‑paste)

```bash
# 1) Install Pipenv if needed
python -m pip install --user pipenv

# 2) Keep venv inside project
export PIPENV_VENV_IN_PROJECT=1   # macOS/Linux
$env:PIPENV_VENV_IN_PROJECT = "1" # Windows PowerShell

# 3) Create env & install deps
pipenv --python 3.11
pipenv install google-api-python-client google-auth-httplib2 google-auth-oauthlib

# 4) Add credentials.json next to cleanup_tk.py

# 5) Run
pipenv run python cleanup_tk.py
```

Start with **Preview**, confirm matches, then use **Trash**. If **Permanent Delete** is blocked for your account, empty Trash in Gmail (or wait 30 days).
