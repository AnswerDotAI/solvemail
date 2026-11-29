"""Google OAuth 2.0 and service-account authentication helpers for Gmail.

Call `oauth_creds` to load, refresh, or interactively authorize desktop OAuth credentials (defaulting to `df_scopes`: modify, compose, and labels), `svc_acct_creds` for Workspace service accounts, and `gmail_service` to construct the underlying `googleapiclient` Gmail v1 resource. `oauth_creds` raises `ValueError` when no valid token exists and `interactive=False`.
"""
# - order: 2
# - title: Authentication

from fastcore.utils import *
from pathlib import Path
import os, sys, webbrowser
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google.oauth2 import service_account
from google_auth_oauthlib.flow import Flow, InstalledAppFlow
from googleapiclient.discovery import build

__all__ = ['oauth_creds', 'svc_acct_creds', 'gmail_service', 'browser_available', 'df_scopes']

df_scopes = ['https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.compose', 'https://www.googleapis.com/auth/gmail.labels']


def oauth_creds(
    creds_path: str | Path = 'credentials.json', # Path to OAuth client secrets JSON downloaded from Google Cloud
    token_path: str | Path = 'token.json',       # Path where authorized/refreshed user token JSON is cached
    scopes: list[str] = None,                    # OAuth scopes (defaults to `df_scopes`)
    interactive: bool = True,                    # Launch local browser or print an auth URL when no valid token exists
    redirect_uri: str = None,                    # Custom OAuth redirect URI (forces manual code-paste flow when set)
) -> Credentials: # Authorized Google OAuth2 `Credentials`
    """Load, refresh, or interactively authorize OAuth credentials and persist them to `token_path`.

    Uses a local callback server when `browser_available()` is `True` and `redirect_uri` is unset; otherwise prints (or displays in notebooks) an authorization link and prompts for the code.
    """
    scopes = ifnone(scopes, df_scopes)
    creds_path, token_path = Path(creds_path), Path(token_path)
    creds = Credentials.from_authorized_user_file(str(token_path), scopes) if token_path.exists() else None
    if creds and creds.valid: return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json())
        return creds
    if not interactive: raise ValueError('Missing or invalid token, and `interactive=False`')
    if browser_available() and not redirect_uri:
        auth_flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), scopes=scopes)
        creds = auth_flow.run_local_server()
    else:
        auth_flow = Flow.from_client_secrets_file(str(creds_path), scopes=scopes)
        auth_flow.redirect_uri = ifnone(redirect_uri, 'http://localhost/')
        auth_url, _ = auth_flow.authorization_url(access_type='offline', prompt='consent')
        if IN_NOTEBOOK:
            from IPython.display import HTML, display
            handle = display(HTML(f'<a href="{auth_url}" target="_blank">Click to authorize</a>'), display_id=True)
        else: print(f'Authorize here: {auth_url}')
        code = input("Paste the code: ")
        auth_flow.fetch_token(code=code)
        creds = auth_flow.credentials
        if IN_NOTEBOOK: handle.update(HTML('<b>Auth complete</b>'))
    token_path.write_text(creds.to_json())
    return creds


def svc_acct_creds(
    sa_path: str | Path,      # Path to the service-account JSON key file
    scopes: list[str] = None, # OAuth scopes (defaults to `df_scopes`)
    subject: str = None,      # Optional Google Workspace user email for domain-wide delegation
) -> service_account.Credentials: # Service-account `Credentials`
    "Load service-account credentials from `sa_path`, optionally delegated to `subject`."
    scopes = ifnone(scopes, df_scopes)
    creds = service_account.Credentials.from_service_account_file(str(sa_path), scopes=scopes)
    return creds.with_subject(subject) if subject else creds


def gmail_service(
    creds,                       # Google OAuth2 or service-account credentials
    cache_discovery: bool = False, # Enable `googleapiclient` discovery document caching
): # Gmail API v1 `Resource` client
    "Build a `googleapiclient` Gmail v1 API service from `creds`."
    return build('gmail', 'v1', credentials=creds, cache_discovery=cache_discovery)


def browser_available() -> bool: # `True` when a local web browser can be launched
    "Check whether a local web browser can be opened in the current environment."
    if os.environ.get('NO_BROWSER'): return False
    if os.environ.get('SSH_CONNECTION') and not os.environ.get('DISPLAY'): return False
    if os.path.exists('/.dockerenv'): return False
    if os.environ.get('container'): return False
    if sys.platform.startswith('linux') and not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY'): return False
    try:
        webbrowser.get()
        return True
    except webbrowser.Error: return False
