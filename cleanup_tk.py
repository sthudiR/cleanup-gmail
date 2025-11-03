#!/usr/bin/env python3
"""
Gmail Cleaner – Tkinter GUI (no PySimpleGUI dependency)

Features
- Keywords + sender emails (comma/newline separated)
- Inbox-only toggle and optional result limit
- Preview (dry-run) of From + Subject
- Archive (remove INBOX), Trash (recoverable), Delete (permanent)
- Progress bar + log panel
- Safe confirmation for destructive actions

Setup
1) pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
2) Create OAuth Desktop client in Google Cloud Console, download JSON as credentials.json
3) Save credentials.json next to this file and run: python cleanup_tk.py
"""

from __future__ import annotations
from pathlib import Path
import threading
import queue
import time
from typing import List, Optional, Tuple

import tkinter as tk
from tkinter import ttk, messagebox

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from google.auth.transport.requests import Request
import webbrowser
import os
import sys

# ---------------- Paths & constants ----------------
APP_DIR = Path(__file__).resolve().parent
TOKEN_FILE = APP_DIR / "token.json"
CREDS_FILE = APP_DIR / "credentials.json"
USER = "me"

# Scope that allows archive, trash and permanent delete
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
# If you hit insufficientPermissions on batchDelete, bump to:
# SCOPE = "https://mail.google.com/"

# we'll populate this after auth in main()
GMAIL_SERVICE = None  # type: ignore


# ---------------- Auth helpers ----------------
def _creds_have_scope(creds: Optional[Credentials], required_scope: str) -> bool:
    if not creds:
        return False
    if not creds.valid:
        return False
    try:
        return creds.has_scopes([required_scope])
    except Exception:
        return False


def authenticate_gmail(required_scope: str) -> Credentials:
    """
    Returns valid, scoped Credentials. Handles refresh, browser auth, and fallback.
    Writes/updates token.json on success.
    """
    creds: Optional[Credentials] = None

    # 1. Load token.json if present
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
        except Exception:
            creds = None

    # 2. Refresh if expired
    if creds and creds.refresh_token and (not creds.valid or not _creds_have_scope(creds, required_scope)):
        try:
            creds.refresh(Request())
        except Exception:
            # refresh failed, will do full flow
            creds = None

    # 3. If still no good creds (no token.json, wrong scope, etc.) → interactive login
    if not _creds_have_scope(creds, required_scope):
        # make sure credentials.json exists
        if not CREDS_FILE.exists():
            raise FileNotFoundError(
                f"Missing {CREDS_FILE}. "
                "Download your OAuth client secret JSON (Desktop app) and save it as credentials.json next to this script."
            )

        # Prefer opening browser in GUI mode on main thread
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDS_FILE), [required_scope])

        # Be explicit about which browser to try. This helps on Linux.
        # We'll try to register firefox if available, then fall back.
        for candidate in ("/usr/bin/firefox", "/snap/bin/firefox", "/usr/bin/google-chrome", "/usr/bin/chromium-browser"):
            if Path(candidate).exists():
                try:
                    webbrowser.register(
                        "manualbrowser",
                        None,
                        webbrowser.BackgroundBrowser(candidate)
                    )
                    os.environ["BROWSER"] = "manualbrowser"
                    break
                except Exception:
                    pass  # not fatal

        try:
            # This should pop your browser automatically.
            creds = flow.run_local_server(
                port=0,
                open_browser=True,
                prompt="consent",  # always show consent so you can pick the right account
            )
        except Exception as e_local:
            print(f"[WARN] Browser auth via local server failed: {e_local}", file=sys.stderr)
            print("[INFO] Falling back to console auth (copy/paste code).", file=sys.stderr)
            # Fallback: manual copy/paste flow in terminal
            creds = flow.run_console(prompt="consent")

        # Save token.json
        with TOKEN_FILE.open("w") as f:
            f.write(creds.to_json())

    # Final sanity check
    if not _creds_have_scope(creds, required_scope):
        raise RuntimeError("Failed to obtain valid Gmail credentials with required scope.")

    return creds  # type: ignore[return-value]


def get_gmail_service(creds: Credentials):
    """Small helper to build the Gmail API client."""
    return build("gmail", "v1", credentials=creds)


# ---------------- Query + Gmail ops ----------------
def build_query(keywords: List[str], senders: List[str], inbox_only: bool) -> str:
    parts = []
    senders = [s.strip() for s in senders if s.strip()]
    keywords = [k.strip() for k in keywords if k.strip()]

    if senders:
        parts.append("(" + " OR ".join([f'from:"{s}"' for s in senders]) + ")")

    if keywords:
        def q(w: str) -> str:
            # wrap multi-word terms in quotes
            return f'"{w}"' if (" " in w and not (w.startswith('"') and w.endswith('"'))) else w
        parts.append("(" + " OR ".join([q(k) for k in keywords]) + ")")

    if inbox_only:
        parts.append("in:inbox")

    return " ".join(parts).strip()


def list_message_ids(service, query: str, limit: Optional[int]) -> List[str]:
    ids: List[str] = []
    token = None
    while True:
        resp = service.users().messages().list(
            userId=USER,
            q=query,
            pageToken=token,
            maxResults=500
        ).execute()
        ids.extend([m["id"] for m in resp.get("messages", [])])

        if limit and len(ids) >= limit:
            return ids[:limit]

        token = resp.get("nextPageToken")
        if not token:
            break

    return ids


def fetch_preview_rows(service, ids: List[str], max_preview: int = 200) -> List[Tuple[str, str, str]]:
    rows = []
    for mid in ids[:max_preview]:
        msg = service.users().messages().get(
            userId=USER,
            id=mid,
            format="metadata",
            metadataHeaders=["From", "Subject"]
        ).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        rows.append(
            (
                mid,
                headers.get("From", "?"),
                headers.get("Subject", "(no subject)")
            )
        )
    return rows


def batch_archive(service, ids: List[str]):
    # remove INBOX label in chunks
    for i in range(0, len(ids), 1000):
        service.users().messages().batchModify(
            userId=USER,
            body={"ids": ids[i:i+1000], "removeLabelIds": ["INBOX"]}
        ).execute()


def trash_individually(service, ids: List[str], progress_cb=None):
    # Gmail doesn't offer batchTrash on the API, so we loop
    for idx, mid in enumerate(ids, start=1):
        service.users().messages().trash(userId=USER, id=mid).execute()
        if progress_cb:
            progress_cb(idx, len(ids))
        time.sleep(0.03)  # be gentle on API quota


def batch_delete(service, ids: List[str]):
    for i in range(0, len(ids), 1000):
        service.users().messages().batchDelete(
            userId=USER,
            body={"ids": ids[i:i+1000]}
        ).execute()


# ---------------- Worker thread -------------------
def run_operation(op: str,
                  keywords: List[str],
                  senders: List[str],
                  inbox_only: bool,
                  limit: Optional[int],
                  outq: queue.Queue):
    """
    Runs in a background thread after you click Run.
    Uses the already-authenticated global GMAIL_SERVICE.
    """
    global GMAIL_SERVICE
    try:
        if GMAIL_SERVICE is None:
            outq.put(("error", "Gmail service not initialized. (Auth failed?)"))
            return

        query = build_query(keywords, senders, inbox_only)
        if not query:
            outq.put(("error", "Please enter at least one keyword or one sender."))
            return

        svc = GMAIL_SERVICE

        outq.put(("status", f"Running query: {query}"))
        ids = list_message_ids(svc, query, limit)
        outq.put(("count", len(ids)))

        if op == "preview":
            rows = fetch_preview_rows(svc, ids)
            outq.put(("preview_rows", rows))
            outq.put(("done", f"Preview ready. Showing {len(rows)} of {len(ids)} matches."))
            return

        if not ids:
            outq.put(("done", "No messages matched the query."))
            return

        if op == "archive":
            batch_archive(svc, ids)
            outq.put(("done", f"Archived {len(ids)} messages (removed from Inbox)."))

        elif op == "trash":
            def cb(done, total):
                outq.put(("progress", (done, total)))
            trash_individually(svc, ids, progress_cb=cb)
            outq.put(("done", f"Moved {len(ids)} messages to Trash."))

        elif op == "delete":
            batch_delete(svc, ids)
            outq.put(("done", f"Permanently deleted {len(ids)} messages."))

        else:
            outq.put(("error", f"Unknown operation: {op}"))

    except HttpError as e:
        outq.put(("error", f"Gmail API error: {e}"))
    except Exception as e:
        outq.put(("error", f"Unexpected error: {e!r}"))


# ---------------- Tkinter GUI --------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gmail Cleaner (Tk)")
        self.geometry("980x600")

        # State
        self.worker_q: Optional[queue.Queue] = None
        self.worker_thread: Optional[threading.Thread] = None

        # Top: inputs
        frm_input = ttk.Frame(self, padding=10)
        frm_input.grid(row=0, column=0, sticky="nsew")

        ttk.Label(frm_input, text="Keywords (comma or newline separated):").grid(row=0, column=0, sticky="w")
        self.txt_keywords = tk.Text(frm_input, width=60, height=4)
        self.txt_keywords.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        ttk.Label(frm_input, text="From (emails, comma or newline separated):").grid(row=2, column=0, sticky="w")
        self.txt_senders = tk.Text(frm_input, width=60, height=3)
        self.txt_senders.grid(row=3, column=0, sticky="ew", pady=(0, 6))

        row4 = ttk.Frame(frm_input)
        row4.grid(row=4, column=0, sticky="w", pady=(0, 6))
        self.var_inbox_only = tk.BooleanVar(value=True)
        ttk.Checkbutton(row4, text="Search Inbox only", variable=self.var_inbox_only).pack(side="left")
        ttk.Label(row4, text="Limit:").pack(side="left", padx=(12, 4))
        self.var_limit = tk.StringVar()
        ttk.Entry(row4, width=10, textvariable=self.var_limit).pack(side="left")

        # Action radios
        row5 = ttk.Frame(frm_input)
        row5.grid(row=5, column=0, sticky="w", pady=(0, 6))
        ttk.Label(row5, text="Action:").pack(side="left", padx=(0, 8))
        self.var_action = tk.StringVar(value="preview")
        for text, val in [
            ("Preview (dry-run)", "preview"),
            ("Archive", "archive"),
            ("Trash", "trash"),
            ("Delete (permanent!)", "delete"),
        ]:
            ttk.Radiobutton(row5, text=text, value=val, variable=self.var_action).pack(side="left", padx=(0, 10))

        row6 = ttk.Frame(frm_input)
        row6.grid(row=6, column=0, sticky="w", pady=(4, 8))
        self.btn_run = ttk.Button(row6, text="Run", command=self.on_run)
        self.btn_run.pack(side="left", padx=(0, 6))
        ttk.Button(row6, text="Exit", command=self.destroy).pack(side="left")

        # Middle: results
        frm_results = ttk.Frame(self, padding=10)
        frm_results.grid(row=1, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        frm_results.columnconfigure(0, weight=1)
        frm_results.rowconfigure(1, weight=1)

        topbar = ttk.Frame(frm_results)
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(topbar, text="Matches:").pack(side="left")
        self.lbl_count = ttk.Label(topbar, text="0")
        self.lbl_count.pack(side="left", padx=(4, 10))

        # Treeview for preview (From, Subject)
        self.tree = ttk.Treeview(frm_results, columns=("from", "subject"), show="headings", height=12)
        self.tree.heading("from", text="From")
        self.tree.heading("subject", text="Subject")
        self.tree.column("from", width=360, anchor="w")
        self.tree.column("subject", width=560, anchor="w")
        yscroll = ttk.Scrollbar(frm_results, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        yscroll.grid(row=1, column=1, sticky="ns")

        # Progress + log
        self.progress = ttk.Progressbar(frm_results, orient="horizontal", mode="determinate", maximum=100)
        self.progress.grid(row=2, column=0, sticky="ew", pady=(8, 6))
        self.txt_log = tk.Text(frm_results, height=6, state="disabled")
        self.txt_log.grid(row=3, column=0, sticky="nsew")

        # Start polling queue
        self.after(120, self.poll_queue)

    # -------- helpers --------
    def append_log(self, text: str):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", text + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def set_running(self, flag: bool):
        self.btn_run.configure(state=("disabled" if flag else "normal"))

    def clear_table(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

    # -------- queue polling --------
    def poll_queue(self):
        if self.worker_q is not None:
            try:
                ev, payload = self.worker_q.get_nowait()
                if ev == "status":
                    self.append_log(str(payload))
                elif ev == "count":
                    self.lbl_count.config(text=str(payload))
                elif ev == "preview_rows":
                    self.clear_table()
                    for _id, frm, subj in payload:
                        self.tree.insert("", "end", values=(frm, subj))
                elif ev == "progress":
                    done, total = payload
                    pct = int((done / max(total, 1)) * 100)
                    self.progress["value"] = pct
                elif ev == "done":
                    self.append_log(str(payload))
                    self.progress["value"] = 0
                    self.worker_q = None
                    self.worker_thread = None
                    self.set_running(False)
                elif ev == "error":
                    self.append_log(f"ERROR: {payload}")
                    self.progress["value"] = 0
                    self.worker_q = None
                    self.worker_thread = None
                    self.set_running(False)
            except queue.Empty:
                pass
        self.after(120, self.poll_queue)

    # -------- run button --------
    def on_run(self):
        # Collect inputs
        def split_multi(s: str) -> List[str]:
            parts = []
            for piece in s.replace(",", "\n").splitlines():
                piece = piece.strip()
                if piece:
                    parts.append(piece)
            return parts

        kw = self.txt_keywords.get("1.0", "end").strip()
        sd = self.txt_senders.get("1.0", "end").strip()
        keywords = split_multi(kw)
        senders = split_multi(sd)
        inbox_only = self.var_inbox_only.get()
        lim = self.var_limit.get().strip()
        limit = int(lim) if lim.isdigit() else None
        op = self.var_action.get()

        if op in ("archive", "trash", "delete"):
            msg = {
                "archive": "Archive (remove from Inbox)",
                "trash": "Move to Trash",
                "delete": "PERMANENTLY DELETE"
            }[op]
            if not messagebox.askokcancel(
                "Confirm",
                f"About to {msg} matching messages.\nProceed?"
            ):
                return

        # Reset UI
        self.clear_table()
        self.lbl_count.config(text="0")
        self.progress["value"] = 0
        self.append_log(f"Starting '{op}' ...")
        self.set_running(True)

        # Start worker
        self.worker_q = queue.Queue()
        self.worker_thread = threading.Thread(
            target=run_operation,
            args=(op, keywords, senders, inbox_only, limit, self.worker_q),
            daemon=True,
        )
        self.worker_thread.start()


if __name__ == "__main__":
    # 1. Authenticate ON MAIN THREAD so browser can pop
    creds = authenticate_gmail(SCOPE)

    # 2. Build Gmail API client once, stash globally
    GMAIL_SERVICE = get_gmail_service(creds)

    # 3. Launch UI
    App().mainloop()