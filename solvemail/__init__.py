"""Fastai-style Gmail API client with module-level convenience proxies.

Call `solvemail.init(...)` once to create a global `Gmail` instance, after which every public `Gmail` method (such as `search_emails`, `view_inbox`, `create_draft`, `send`) is callable directly at package top level. Use `Gmail(...)` from `solvemail.core` directly when managing multiple accounts.
"""
# - order: 4
# - title: Package entry points

__version__ = "0.1.10"

from fastcore.utils import *
from functools import wraps
from pathlib import Path
import time
from . import auth, core
from .auth import *
from .core import *

__all__ = ['init', 'g', 'solvemail_tools', 'refresh_solvemail', 'wait_secs'] + auth.__all__ + core.__all__ + [
    k for k in dir(Gmail) if not k.startswith('_')]

def __dir__(): return __all__

_g = None


def init(
    creds=None,                                  # Existing Google credentials (calls `oauth_creds` when `None`)
    creds_path: str | Path = 'credentials.json', # OAuth client secrets path
    token_path: str | Path = 'token.json',       # Cached OAuth token path
    scopes: list[str] = None,                    # OAuth scopes (defaults to `df_scopes`)
    user_id: str = 'me',                         # Gmail user ID
    interactive: bool = True,                    # Allow interactive OAuth flow when no valid token exists
    redirect_uri: str = None,                    # Optional custom OAuth redirect URI
    retries: int = 3,                            # Retry count on HTTP 429/500/503 errors
) -> None:
    "Create the global `Gmail` client backing top-level proxy functions."
    global _g
    if creds is None: creds = oauth_creds(creds_path=creds_path, token_path=token_path, scopes=scopes, interactive=interactive, redirect_uri=redirect_uri)
    _g = Gmail(creds=creds, user_id=user_id, retries=retries)


def g() -> Gmail: # Active global `Gmail` client
    "Return the global `Gmail` client, raising `AttributeError` if `init()` has not been called."
    if _g is None: raise AttributeError('Call solvemail.init(...) first')
    return _g


def solvemail_tools() -> str: # Solveit tool-exposure string listing top-level Gmail helper functions
    "Return a Solveit `&`[...]`` tool-list string for the top-level Gmail helpers."
    return '&`[search_threads, search_emails, thread, draft, drafts, labels, label, find_labels, profile, send, reply_draft, reply_to_thread, create_label, trash_emails, view_inbox, view_inbox_threads, view_email, view_thread, batch_delete, batch_label, create_draft, email, send_drafts, report_spam]`'


def wait_secs(
    secs: float = 1.0, # Seconds to sleep
) -> str: # Confirmation string `'Waited <secs>s'`
    "Pause for `secs` seconds; useful when backing off from Gmail rate limits."
    time.sleep(secs)
    return f"Waited {secs}s"


def refresh_solvemail() -> None:
    "Rebind top-level module proxy functions from `Gmail`'s current public methods."
    for _k in dir(Gmail):
        if callable(getattr(Gmail, _k)) and not _k.startswith('_'): globals()[_k] = _proxy(_k)


def _proxy(name):
    method = getattr(Gmail, name)
    @wraps(method)
    def fn(*a, **kw): return getattr(g(), name)(*a, **kw)
    return fn


refresh_solvemail()
