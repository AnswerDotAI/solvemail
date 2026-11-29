"""MIME message construction, base64url serialization, and Gmail payload parsing helpers.

Build RFC 2822 `EmailMessage` objects with `mk_email`, convert to and from Gmail's base64url raw format with `raw_email` and `parse_raw`, and extract headers, text/HTML bodies, or attachments from Gmail API payload dicts.

```{python}
msg = mk_email(to='a@example.com', subj='Hello', body='hi', html='<b>hi</b>')
restored = parse_raw(raw_email(msg))
assert restored['Subject'] == 'Hello'
```
"""
# - order: 3
# - title: MIME and payload helpers

from fastcore.utils import *
import base64, mimetypes
from pathlib import Path
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, make_msgid

__all__ = [
    'mk_email', 'raw_email', 'parse_raw',
    'hdrs_dict', 'walk_parts', 'txt_part', 'html_part', 'att_parts', 'b64e', 'b64d',
]


"""## Building and serializing

Construct `EmailMessage` objects with plain text, HTML alternatives, and attachments, then encode or decode Gmail's unpadded base64url wire format.
"""


def mk_email(
    to: str | list[str] = None,  # Recipient email address(es)
    subj: str = None,            # Subject line
    body: str = None,            # Plain text body
    html: str = None,            # Optional HTML alternative body
    cc: str | list[str] = None,  # CC recipient(s)
    bcc: str | list[str] = None, # BCC recipient(s)
    frm: str = None,             # From address
    reply_to: str = None,        # Reply-To address
    headers: dict = None,        # Additional RFC 2822 headers
    rfcid: str = None,           # RFC `Message-ID` header (generated via `make_msgid()` if omitted)
    date: bool = True,           # Include a local `Date` header
    att: list = None,            # Attachment paths, `(filename, bytes)`, or `(filename, bytes, mime_type)` tuples
) -> EmailMessage:
    "Create an `EmailMessage` from text/HTML bodies, headers, and optional attachments."
    m = EmailMessage()
    if frm:      m['From'] = frm
    if to:       m['To'] = _as_addr(to)
    if cc:       m['Cc'] = _as_addr(cc)
    if bcc:      m['Bcc'] = _as_addr(bcc)
    if reply_to: m['Reply-To'] = reply_to
    if subj:     m['Subject'] = subj
    if date:     m['Date'] = formatdate(localtime=True)
    m['Message-ID'] = rfcid or make_msgid()
    for k, v in (headers or {}).items(): m[k] = v
    m.set_content(ifnone(body, ''))
    if html: m.add_alternative(html, subtype='html')
    for a in L(att): _add_att(m, a)
    return m


def raw_email(email: EmailMessage) -> str:
    "Encode `email` to Gmail's unpadded base64url `raw` string."
    return b64e(email.as_bytes())


def parse_raw(raw: str | bytes) -> EmailMessage:
    "Decode a Gmail base64url `raw` payload into an `EmailMessage`."
    return BytesParser(policy=policy.default).parsebytes(b64d(raw))


"""## Parsing Gmail payloads

Extract lowercased headers, MIME parts, decoded text/HTML bodies, and attachment metadata from Gmail API `payload` dictionaries.
"""


def hdrs_dict(hdrs: list[dict]) -> dict[str, str]:
    "Convert a Gmail API header list into a lowercased `{name: value}` dict."
    return {h['name'].lower(): h['value'] for h in (hdrs or [])}


def walk_parts(p: dict):
    "Yield all MIME parts in a Gmail `payload` depth-first."
    if not p: return
    yield p
    for c in p.get('parts', []) or []: yield from walk_parts(c)


def txt_part(p: dict) -> str | None:
    "Return the first decoded `text/plain` body from Gmail `payload`."
    for o in walk_parts(p):
        if o.get('mimeType') == 'text/plain' and 'data' in o.get('body', {}): return b64d(o['body']['data']).decode(errors='replace')
    return None


def html_part(p: dict) -> str | None:
    "Return the first decoded `text/html` body from Gmail `payload`."
    for o in walk_parts(p):
        if o.get('mimeType') == 'text/html' and 'data' in o.get('body', {}): return b64d(o['body']['data']).decode(errors='replace')
    return None


def att_parts(p: dict) -> L:
    "Return attachment part dicts (having `filename` and `body.attachmentId`) from Gmail `payload`."
    return L(walk_parts(p)).filter(lambda o: o.get('filename') and o.get('body', {}).get('attachmentId'))


def b64e(b: bytes | str) -> str:
    "Base64url encode `b` without `=` padding."
    if isinstance(b, str): b = b.encode()
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def b64d(s: str | bytes) -> bytes:
    "Base64url decode `s`, restoring omitted padding automatically."
    if isinstance(s, str): s = s.encode()
    s += b'=' * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s)


def _as_addr(x): return ', '.join(map(str, L(x))) if is_listy(x) else x


def _add_att(m, a):
    if a is None: return
    if isinstance(a, (str, Path)): a = Path(a)
    if isinstance(a, Path):
        mt, _ = mimetypes.guess_type(a.name)
        maintype, subtype = (mt or 'application/octet-stream').split('/', 1)
        m.add_attachment(a.read_bytes(), maintype=maintype, subtype=subtype, filename=a.name)
        return
    if len(a) == 2: fn, data, mt = a[0], a[1], None
    else: fn, data, mt = a
    mt = mt or mimetypes.guess_type(fn)[0] or 'application/octet-stream'
    maintype, subtype = mt.split('/', 1)
    m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fn)
