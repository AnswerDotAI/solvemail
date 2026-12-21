"""Core Gmail client (`Gmail`) and resource models (`Email`, `Thread`, `Draft`, `Label`).

Create a `Gmail(creds)` client to search, batch-fetch, label, draft, reply to, and send messages. `send` and `Draft.send` emit Python `sys.audit` events (`'solvemail.send'` and `'solvemail.senddraft'`). API calls retry HTTP `429`, `500`, and `503` responses with exponential backoff (`retries=3`) before propagating `googleapiclient.errors.HttpError`; `Gmail.label` raises `KeyError` for unknown label names or IDs.
"""
# - order: 1
# - title: Gmail client and models

from fastcore.utils import *
from fastcore.meta import *
import re,time,html,httpx,mistletoe,sys
from email.utils import getaddresses, formataddr
from urllib.parse import urlsplit, parse_qs, unquote
from bs4 import BeautifulSoup
from googleapiclient.errors import HttpError
from .auth import gmail_service
from .email import b64d,mk_email,raw_email,parse_raw,hdrs_dict,att_parts,txt_part,html_part

__all__ = ['Gmail', 'Email', 'Thread', 'Draft', 'Label']

_sys_lbls = {o for o in 'INBOX SPAM TRASH UNREAD STARRED IMPORTANT SENT DRAFT CHAT CATEGORY_FORUMS CATEGORY_UPDATES CATEGORY_PERSONAL CATEGORY_PROMOTIONS CATEGORY_SOCIAL'.split()}

def _as_id(o): return getattr(o, 'id', o)
def _norm_lbl(l): return l.upper() if isinstance(l,str) and l.upper() in _sys_lbls else l
def _uniq(xs): return L(xs).filter().unique().items
def _exp_backoff(i,base=0.25,cap=4): time.sleep(min(cap,base*(2**i)))

def _inbox_query(unread): return 'in:inbox is:unread' if unread else 'in:inbox'

def _compose(body, subj, html=None, **kwargs):
    if html is None and body: html = mistletoe.markdown(body)
    return mk_email(body=body or '', subj=subj, html=html, **kwargs)

def _raw_message(email, thread_id, **kwargs):
    if email is None: email = mk_email(**kwargs)
    msg = dict(raw=raw_email(email))
    if thread_id: msg['threadId'] = thread_id
    return msg

class Gmail:
    "Gmail API client for searching, reading, drafting, sending, labeling, and batch-fetching emails and threads."
    def __init__(
        self,
        creds,               # Google OAuth2 or service-account credentials
        user_id: str = 'me', # Gmail API user ID
        retries: int = 3,    # Retry attempts with exponential backoff on HTTP 429/500/503
    ):
        store_attr()
        self.s = gmail_service(creds)
        self._u = self.s.users()
        self._lbls = None

    def _exec(self,req):
        for i in range(self.retries+1):
            try: return req.execute(num_retries=0)
            except HttpError as e:
                if e.resp.status in (429,500,503) and i<self.retries:
                    _exp_backoff(i)
                    continue
                raise

    def profile(self):  # Profile with `email` attribute
        "Return profile resource with `email` attribute"
        d = self._exec(self._u.getProfile(userId=self.user_id))
        return AttrDict(d,email=d.get('emailAddress'))

    def labels(self,
        refresh:bool=False  # Refresh cache?
    ):  # List of Label objects
        "List all labels"
        if refresh or self._lbls is None:
            d = self._exec(self._u.labels().list(userId=self.user_id))
            self._lbls = L(d.get('labels',[])).map(lambda o: Label(self,o))
        return self._lbls

    def label(self,
        lbl:str,            # Label id or name
        refresh:bool=False  # Refresh cache?
    ):  # Found label
        "Return label by id or name"
        lbl = _norm_lbl(lbl)
        if isinstance(lbl,Label): return lbl
        lbls = self.labels(refresh=refresh)
        by_id = {o.id:o for o in lbls}
        if lbl in by_id: return by_id[lbl]
        by_nm = {o.name:o for o in lbls}
        if lbl in by_nm: return by_nm[lbl]
        raise KeyError(f'Unknown label: {lbl}')

    def find_labels(self,
        term:str,           # Search term
        refresh:bool=False, # Refresh cache?
        regex:bool=False    # Use regex matching?
    ):  # Matching labels
        "Find labels matching `term`"
        lbls = self.labels(refresh=refresh)
        if regex:
            r = re.compile(term)
            return lbls.filter(lambda o: r.search(o.name))
        term = term.lower()
        return lbls.filter(lambda o: term in o.name.lower())

    def create_label(self,
        name:str,                              # Label name
        messageListVisibility:str='show',      # 'show' or 'hide' in message list
        labelListVisibility:str='labelShow'    # 'labelShow', 'labelShowIfUnread', or 'labelHide'
    ):  # Created label
        "Create a new label"
        d = dict(name=name,messageListVisibility=messageListVisibility,labelListVisibility=labelListVisibility)
        res = self._exec(self._u.labels().create(userId=self.user_id,body=d))
        self._lbls = None
        return Label(self,res)

    def lbl_ids(self,lbls):
        "Normalize labels (names/ids/Label) to label ids"
        def _one(l):
            l = _norm_lbl(l)
            if l is None: return None
            if isinstance(l,Label): return l.id
            if isinstance(l,str) and l in _sys_lbls: return l
            try: return self.label(l).id
            except KeyError: return l
        return _uniq(L(lbls).map(_one))

    def email(self,
        id:str,           # Email id
        fmt:str='full'    # Format: 'full', 'metadata', 'minimal', or 'raw'
    ):  # Fetched email
        "Fetch email by id"
        return Email(self,id=id).get(fmt=fmt)

    def thread(self,
        id:str,           # Thread id
        fmt:str='full'    # Format: 'full', 'metadata', or 'minimal'
    ):  # Fetched thread
        "Fetch thread by id"
        return Thread(self,id=id).get(fmt=fmt)

    def draft(self,
        id:str,           # Draft id
        fmt:str='full'    # Format: 'full', 'metadata', or 'minimal'
    ):  # Fetched draft
        "Fetch draft by id"
        return Draft(self,id=id).get(fmt=fmt)

    def _api(self, resource): return getattr(self._u, resource._key)()

    def _list(self, cls, q, limit, fmt=None, label_ids=None, spam=None):
        if limit == 0: return L()
        api, rows = self._api(cls), L()
        opts = dict(userId=self.user_id, maxResults=min(limit or 500, 500))
        if q: opts['q'] = q
        if spam is not None: opts['includeSpamTrash'] = spam
        if label_ids: opts['labelIds'] = self.lbl_ids(label_ids)
        while True:
            page = self._exec(api.list(**opts))
            rows.extend(page.get(cls._key) or [])
            if limit and len(rows)>=limit: break
            if not (token := page.get('nextPageToken')): break
            opts['pageToken'] = token
        rows = rows[:limit]
        if fmt: return self._batch_get(rows.itemgot('id'), cls, fmt)
        return L(cls(self, d=row) for row in rows)

    def search_emails(self,
        q:str=None,                     # Gmail search query (e.g. 'is:unread from:foo')
        label_ids:list=None,            # Filter by label ids/names
        max_results:int=50,             # Max emails to return (None for all)
        include_spam_trash:bool=False,  # Include spam/trash?
        fmt:str=None                    # Format: 'full', 'metadata', 'minimal' (None for ids only; use 'metadata' for snippets)
    ):
        "Search emails using Gmail query; set fmt='metadata' or 'full' to batch-fetch and see snippets/bodies"
        return self._list(Email, q, max_results, fmt, label_ids, include_spam_trash)

    def search_threads(self,
        q:str=None,                     # Gmail search query (e.g. 'is:unread from:foo')
        label_ids:list=None,            # Filter by label ids/names
        max_results:int=50,             # Max threads to return (None for all)
        include_spam_trash:bool=False,  # Include spam/trash?
        fmt:str=None                    # Format: 'full', 'metadata', 'minimal' (None for ids only; use 'metadata' for snippets)
    ):
        "Search threads using Gmail query; set fmt='metadata' or 'full' to batch-fetch and see snippets/bodies"
        return self._list(Thread, q, max_results, fmt, label_ids, include_spam_trash)

    def drafts(self,
        q:str=None,          # Gmail search query
        max_results:int=50   # Max drafts to return (None for all)
    ):  # List of Draft objects
        "List drafts"
        return self._list(Draft, q, max_results)

    def _send(self, email, thread_id:str=None):
        "Send `email` without auditing"
        body = _raw_message(email, thread_id)
        res = self._exec(self._u.messages().send(userId=self.user_id,body=body))
        return Email(self,d=res)

    @delegates(mk_email, but=['headers','att'])
    def send(self,
        email=None,         # EmailMessage to send, or None to build from kwargs
        thread_id:str=None,  # Thread id to reply in
        **kwargs
    ):
        "Send email (pass `to`, `subj`, `body` etc or an EmailMessage)"
        sys.audit('solvemail.send', kwargs.get('to'), kwargs.get('body'))
        if email is None: email = mk_email(**kwargs)
        return self._send(email, thread_id)

    def _create_draft(self, email, thread_id:str=None):
        "Create a draft from an EmailMessage"
        body = dict(message=_raw_message(email, thread_id))
        res = self._exec(self._u.drafts().create(userId=self.user_id, body=body))
        return Draft(self, d=res)

    def _fwd_body(self, fwd_email_id, body, subj, att, **kwargs):
        "Build forwarded email as EmailMessage"
        e = self.email(fwd_email_id, fmt='full')
        h = e.hdrs()
        fwd_hdr = f"""

---------- Forwarded email ---------

**From:** {h.get('from')}  
**Date:** {h.get('date')}  
**Subject:** {e.subj}  
**To:** {h.get('to')}

"""
        body = (body or '') + fwd_hdr
        html = mistletoe.markdown(body) + (e.html(clean=False) or '')
        def tup(p): return (p.get('filename'), e.att(p), p.get('mimeType', 'application/octet-stream'))
        att = att + [tup(p) for p in e.att_parts()]
        return mk_email(body=body, subj=subj or f"Fwd: {e.subj}", html=html, att=att, **kwargs)

    @delegates(mk_email, but=['html', 'body', 'headers'])
    def create_draft(self, email=None, body:str=None, subj:str=None, thread_id:str=None, fwd_email_id:str=None, att:list=None, **kwargs):
        "Create a draft (body is markdown)"
        if fwd_email_id: email = self._fwd_body(fwd_email_id, body, subj, list(att or []), **kwargs)
        elif email is None: email = _compose(body, subj, att=att, **kwargs)
        return self._create_draft(email, thread_id)

    @delegates(create_draft, but=['fwd_email_id', 'subj', 'thread_id', 'headers'])
    def reply_draft(self, o:str, to:str=None, subj:str=None, body:str=None, thread_id:str=None, **kwargs):
        "Create a reply draft for email/thread `o`"
        if isinstance(o, Email): o = o.thread_id or o.get('metadata').thread_id
        t = self.thread(o, fmt='metadata') if isinstance(o, str) else o
        return self._create_draft(t.last()._reply(to, subj, body, **kwargs), thread_id or t.id)

    def reply_to_thread(self,
        thread_id:str,       # Thread id to reply to
        body:str,            # Plain text body
        html:str=None,       # HTML body
        reply_all:bool=True  # Reply to all recipients?
    ):  # Created reply draft
        "Create a reply draft for a thread"
        t = self.thread(thread_id, fmt='metadata')
        cc = None
        if reply_all:
            h = t.last().hdrs()
            recipient = h.get('reply-to') or h.get('from', '')
            omit = {a.lower() for _,a in getaddresses([recipient, self.profile().email])}
            others = getaddresses([h.get('to',''),h.get('cc','')])
            cc = _uniq(formataddr((n,a)) for n,a in others if a and a.lower() not in omit)
        return t.reply_draft(body=body, html=html, cc=cc)

    def _labels(self, add, rm):
        return dict(addLabelIds=self.lbl_ids(add), removeLabelIds=self.lbl_ids(rm))

    def batch_label(self,
        ids:list,         # Email ids (no limit)
        add:list=None,    # Label ids/names to add
        rm:list=None,     # Label ids/names to remove
        chunk_sz:int=999, # Chunk size (max 1000)
        delay:float=0.5   # Delay between chunks in seconds
    ):  # List of API responses
        "Batch modify labels on emails, auto-chunking"
        ids = _uniq(L(ids).map(_as_id))
        if not ids: return []
        labels = self._labels(add, rm)
        results = []
        for i, chunk in enumerate(chunked(ids, chunk_sz)):
            if i and delay: time.sleep(delay)
            results.append(self._exec(self._u.messages().batchModify(userId=self.user_id, body=dict(ids=chunk, **labels))))
        return results

    def batch_delete(self,
        ids:list  # Email ids to delete permanently (max 1000)
    ):  # API response
        "Permanently delete emails (requires full mail scope)"
        ids = _uniq(L(ids).map(_as_id))
        body = dict(ids=ids)
        return self._exec(self._u.messages().batchDelete(userId=self.user_id,body=body))

    def trash_emails(self,
        ids:list  # Email ids to trash
    ):  # List of trashed emails
        "Move emails to trash"
        return L(ids).map(_as_id).map(lambda i: self._exec(self._u.messages().trash(userId=self.user_id,id=i)))

    def report_spam(self,
        ids:list  # Email ids to report as spam
    ):
        "Report emails as spam"
        return self.batch_label(ids, add=['SPAM'], rm=['INBOX'])

    def _batch_get(self, items, cls, fmt, callback=None):
        ids = [_as_id(o) for o in items]
        api, results = self._api(cls), {}
        def receive(_, resp, exc):
            if exc: raise exc
            obj = cls(self, d=resp)
            results[obj.id] = obj
            if callback: callback(obj)
        for i,chunk in enumerate(chunked(ids, 10)):
            if i: time.sleep(0.1)
            batch = self.s.new_batch_http_request(callback=receive)
            for id in chunk: batch.add(api.get(userId=self.user_id, id=id, format=fmt))
            batch.execute(http=self.s._http)
        return L(results[id] for id in ids)

    def send_drafts(self,
        ids: str|list[str] # id(s) of drafts to send
    ):
        "Send one or more drafts by id"
        return L(Draft(self, id=i).send() for i in listify(ids))

    def get_emails(self, emails, fmt='metadata', callback=None):
        "Batch fetch multiple emails"
        return self._batch_get(emails, Email, fmt, callback)

    def get_threads(self, threads, fmt='metadata', callback=None):
        "Batch fetch multiple threads"
        return self._batch_get(threads, Thread, fmt, callback)

    def view_inbox(self, max_emails=20, unread=False):
        "Search and batch-fetch inbox emails"
        return self.search_emails(_inbox_query(unread), max_results=max_emails, fmt='full')

    def view_inbox_threads(self, max_threads=20, unread=False):
        "Search and batch-fetch inbox threads"
        return self.search_threads(_inbox_query(unread), max_results=max_threads, fmt='full')

    def view_emails(self,
        ids:list,            # Email ids to fetch
        fmt:str='metadata'   # Format: 'full', 'metadata', or 'minimal'
    ):
        "Batch fetch emails and return summary dicts"
        emails = self.get_emails(ids, fmt=fmt)
        return [dict(id=e.id, thread_id=e.thread_id, frm=e.frm, to=e.to, subject=e.subj, snippet=e.snip) for e in emails]

    def view_threads(self,
        ids:list,            # Thread ids to fetch
        fmt:str='metadata'   # Format: 'full', 'metadata', or 'minimal'
    ):
        "Batch fetch threads and return summary with email list"
        threads = self.get_threads(ids, fmt=fmt)
        return [dict(id=t.id, emails=[dict(id=e.id, frm=e.frm, to=e.to, subject=e.subj,
            snippet=e.snip, labels=list(e.label_ids)) for e in t.emails()]) for t in threads]

    def view_email(self,
        id:str,              # Email id
        clean:bool=True,     # Strip reply quotations and signatures?
        as_text:bool=True,   # Return text body (vs HTML)?
        as_json:bool=True    # Return dict (vs formatted string)?
    ):
        "View email body with optional headers/metadata. This is primarily for LLM and programmatic use. Humans use `email()` to get HTML view."
        return self.email(id)._view(clean, as_text, as_json)

    def view_thread(self,
        id:str,              # Thread id
        clean:bool=True,     # Strip reply quotations and signatures?
        as_text:bool=True,   # Return text body (vs HTML)?
        as_json:bool=True    # Return dict (vs formatted string)?
    ):
        "View thread emails with optional headers/metadata. This is primarily for LLM and programmatic use. Humans use `thread()` to get HTML view."
        t = self.thread(id, fmt='full')
        res = {e.id: e._view(clean, as_text, as_json) for e in t.emails()}
        if as_json: return res
        return ('\n\n' + '='*60 + '\n\n').join(res.values())

class _Resource:
    def __init__(self, gmail, id: str = None, d: dict = None):
        store_attr('gmail')
        self.d = d or {}
        self._id = ifnone(id,self.d.get('id'))
        self._cache = {}

    @property
    def id(self): return self._id

    @property
    def _api(self): return self.gmail._api(self)

    def _replace(self, request):
        self.d = self.gmail._exec(request)
        self._cache.clear()
        return self

    def delete(self):
        "Delete permanently. Messages and threads require the full mail scope."
        return self.gmail._exec(self._api.delete(userId=self.gmail.user_id,id=self.id))


class _Labeled(_Resource):
    def get(self,
        fmt:str='full',           # Format: 'full', 'metadata', 'minimal', or 'raw'
        metadata_headers=None     # Headers to include in metadata format
    ):
        "Fetch message or thread data from Gmail"
        body = dict(userId=self.gmail.user_id,id=self.id,format=fmt)
        if metadata_headers: body['metadataHeaders'] = L(metadata_headers).items
        return self._replace(self._api.get(**body))

    def modify(self,
        add:list=None,  # Label ids/names to add
        rm:list=None    # Label ids/names to remove
    ):
        "Modify labels on this email or thread"
        body = self.gmail._labels(add, rm)
        return self._replace(self._api.modify(userId=self.gmail.user_id, id=self.id, body=body))

    def add_labels(self,*lbls): return self.modify(add=lbls)
    def rm_labels(self,*lbls):  return self.modify(rm=lbls)

    def trash(self):
        "Move to trash"
        return self._replace(self._api.trash(userId=self.gmail.user_id, id=self.id))

    def untrash(self):
        "Remove from trash"
        return self._replace(self._api.untrash(userId=self.gmail.user_id, id=self.id))

    def reply_draft(self,
        body:str=None,  # Plain text body
        html:str=None,  # HTML body
        **kwargs
    ):
        "Create a reply draft"
        return self.gmail.reply_draft(self,body=body,html=html,**kwargs)

    def reply(self,
        body:str=None,  # Plain text body
        html:str=None,  # HTML body
        **kwargs
    ):
        "Send a reply"
        return self.reply_draft(body=body,html=html,**kwargs).send()

class Email(_Labeled):
    "Single Gmail message with lazy header, body, attachment, label, and reply helpers."
    _key = 'messages'

    def _reply(self, to, subj, body, html=None, **kwargs):
        h = self.hdrs()
        if to is None: to = h.get('reply-to') or h.get('from')
        if subj is None: subj = h.get('subject') or ''
        if not subj.lower().startswith('re:'): subj = f'Re: {subj}'
        headers = {}
        refs = self.refs or ''
        if mid := self.rfcid:
            headers['In-Reply-To'] = mid
            if mid not in refs: refs = f'{refs} {mid}'.strip()
        if refs: headers['References'] = refs
        return _compose(body, subj, html=html, to=to, headers=headers, **kwargs)

    def __repr__(self):
        if not self.d.get('payload'): return f'Email({self.id})'
        lbls = ','.join(self.label_ids) if self.label_ids else ''
        att = '📎' if self.has_att else ''
        return f'Email({self.id}: [{lbls}] {att}{self.frm} | {self.subj}\n{self.snip})'

    @property
    def thread_id(self): return self.d.get('threadId')
    @property
    def label_ids(self): return L(self.d.get('labelIds',[]))
    @property
    def snip(self): return html.unescape(self.d.get('snippet') or '')
    @property
    def has_att(self):
        if not self.d.get('payload'): return None
        return self.d['payload'].get('mimeType') == 'multipart/mixed'

    def hdrs(self,
        refresh:bool=False  # Refresh from API?
    ):
        "Get lowercased headers dict"
        if refresh or 'hdrs' not in self._cache:
            if refresh or not self.d.get('payload'): self.get(fmt='metadata')
            self._cache['hdrs'] = hdrs_dict(self.d.get('payload',{}).get('headers',[]))
        return self._cache['hdrs']

    @property
    def subj(self): return self.hdrs().get('subject')
    @property
    def frm(self):  return self.hdrs().get('from')
    @property
    def to(self):   return self.hdrs().get('to')
    @property
    def rfcid(self): return self.hdrs().get('message-id')
    @property
    def refs(self):  return self.hdrs().get('references')

    def _has_body(self):
        p = self.d.get('payload',{})
        return p.get('body') or p.get('parts')

    def text(self):
        "Get plain text body"
        if not self._has_body(): self.get(fmt='full')
        return txt_part(self.d.get('payload'))

    def html(self,
        clean:bool=True # strip reply quotations and signatures?
    ):
        "Get HTML body (optionally cleaned), falls back to text wrapped in pre"
        if not self._has_body(): self.get(fmt='full')
        h = html_part(self.d.get('payload'))
        if not h:
            t = txt_part(self.d.get('payload'))
            h = f'<pre>{html.escape(t)}</pre>' if t else None
        if not h or not clean: return h
        soup = BeautifulSoup(h, 'html.parser')
        for sig in soup.select('.gmail_signature, .gmail_signature_prefix'): sig.decompose()
        for q in soup.select('.gmail_quote'):
            prev = q.find_previous_sibling()
            if prev and prev.get_text(strip=True): q.decompose()
        return str(soup)

    def body(self,
        clean:bool=True # strip reply quotations and signatures?
    ):
        "Get (optionally cleaned) text body"
        soup = BeautifulSoup(self.html(clean=clean) or '', 'html.parser')
        for br in soup.find_all('br'): br.replace_with('\n')
        for tag in soup.find_all(['p', 'div']): tag.append('\n')
        return re.sub(r'\n{3,}', '\n\n', soup.get_text().strip())

    def _headings(self):
        h = self.hdrs()
        for name in ('From','Date','To','Cc','Bcc','Subject'):
            value = h.get(name.lower(), '')
            if value or name not in ('Cc','Bcc'): yield name, value
        if parts := self.att_parts(): yield 'Attachments', ', '.join(p['filename'] for p in parts)

    def _repr_html_(self):
        body = self.html(True) or ''
        hdr = '<br>'.join(f"<b>{'📎 ' if k=='Attachments' else ''}{k}:</b> {html.escape(v)}" for k,v in self._headings())
        return f"{hdr}<hr>{body}"

    def _view(self, clean, as_text, as_json):
        body = self.body(clean) if as_text else self.html(clean)
        if not as_json:
            hdr = '\n'.join(f'{k}: {v}' for k,v in self._headings())
            return f'{hdr}\n\n{body or ""}'
        h = self.hdrs()
        atts = [dict(filename=p['filename'], mime=p.get('mimeType')) for p in self.att_parts()]
        return dict(id=self.id, thread_id=self.thread_id, frm=self.frm, to=self.to, cc=h.get('cc'),
                    date=h.get('date'), subject=self.subj, atts=atts, body=body)

    def raw(self,
        refresh:bool=False  # Refresh from API?
    ):
        "Get base64url raw RFC 2822 email"
        if refresh or 'raw' not in self._cache:
            d = self.d
            if refresh or 'raw' not in d: d = self.gmail._exec(self._api.get(userId=self.gmail.user_id, id=self.id, format='raw'))
            self._cache['raw'] = d.get('raw')
            self._cache.pop('email', None)
        return self._cache['raw']

    def email(self,
        refresh:bool=False  # Refresh from API?
    ):
        "Get parsed EmailMessage object"
        if refresh or 'email' not in self._cache: self._cache['email'] = parse_raw(self.raw(refresh=refresh))
        return self._cache['email']

    def mark_read(self):        return self.rm_labels('UNREAD')
    def mark_unread(self):      return self.add_labels('UNREAD')
    def star(self):             return self.add_labels('STARRED')
    def unstar(self):           return self.rm_labels('STARRED')
    def archive(self):          return self.rm_labels('INBOX')
    def inbox(self):            return self.add_labels('INBOX')

    def att_parts(self):
        "Return attachment parts for this email"
        if not self._has_body(): self.get(fmt='full')
        return att_parts(self.d.get('payload'))

    def att(self, part):
        "Download attachment"
        part = part if isinstance(part,dict) else self.att_parts()[part]
        aid = part['body']['attachmentId']
        res = self.gmail._exec(self._api.attachments().get(userId=self.gmail.user_id,messageId=self.id,id=aid))
        return b64d(res.get('data',''))

    def unsubscribe(self):
        "Unsubscribe using List-Unsubscribe header (mailto or HTTP POST)"
        h = self.hdrs()
        unsub = h.get('list-unsubscribe')
        if not unsub: return None
        post_body = h.get('list-unsubscribe-post', 'List-Unsubscribe=One-Click')
        urls = re.findall(r'<([^>]+)>', unsub)
        for url in urls:
            parts = urlsplit(url)
            if parts.scheme=='mailto':
                subj = parse_qs(parts.query).get('subject', ['unsubscribe'])[0]
                return self.gmail._send(mk_email(to=unquote(parts.path), subj=subj, body='unsubscribe'))
            if parts.scheme in ('http','https'):
                return httpx.post(url, content=post_body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
        return None

class Thread(_Labeled):
    "Gmail conversation thread containing an ordered list of `Email` objects."
    _key = 'threads'

    def __repr__(self):
        n = len(self.d.get('messages', []))
        if not n: return f'Thread({self.id})'
        m = self.last()
        if not m.d.get('snippet'): m.get(fmt='metadata')
        lbls = ','.join(m.label_ids) if m.label_ids else ''
        return f'Thread({self.id}: {n} emails, [{lbls}] {m.frm} -> {m.to} | {m.subj}\n{m.snip})'

    def __getitem__(self, i): return self.emails()[i]

    @property
    def hist_id(self): return self.d.get('historyId')

    def emails(self,refresh=False,fmt='metadata'):
        "Return emails in this thread"
        if refresh or 'emails' not in self._cache:
            if refresh or not self.d.get('messages'): self.get(fmt=fmt)
            self._cache['emails'] = L(self.d.get('messages',[])).map(lambda o: Email(self.gmail,d=o))
        return self._cache['emails']

    def last(self): return self.emails()[-1]


class Draft(_Resource):
    "Gmail draft wrapping a draft resource and its underlying `Email`."
    _key = 'drafts'

    def __repr__(self):
        if not (m := self.email): return f'Draft({self.id})'
        if not m.d.get('payload'): m.get(fmt='metadata')
        return f'Draft({self.id}: {m.to} | {m.subj}\n{m.snip})'
    @property
    def email(self):
        m = self.d.get('message',{})
        return Email(self.gmail,d=m) if m else None
    @property
    def thread_id(self): return (self.d.get('message') or {}).get('threadId')

    def get(self,fmt='full'):
        "Fetch draft, loading the underlying email with `fmt`"
        return self._replace(self._api.get(userId=self.gmail.user_id, id=self.id, format=fmt))

    @delegates(mk_email)
    def update(self,email=None,thread_id=None,**kwargs):
        "Update this draft with `email` (EmailMessage) or build from kwargs"
        msg = _raw_message(email, ifnone(thread_id, self.thread_id), **kwargs)
        return self._replace(self._api.update(userId=self.gmail.user_id, id=self.id, body=dict(message=msg)))

    @delegates(mk_email)
    def send(self,email=None,thread_id=None,**kwargs):
        "Send this draft (optionally updating email from `email` or kwargs)"
        sys.audit('solvemail.senddraft', self.id)
        body = dict(id=self.id)
        if email is not None or kwargs: body['message'] = _raw_message(email, ifnone(thread_id, self.thread_id), **kwargs)
        res = self.gmail._exec(self._api.send(userId=self.gmail.user_id,body=body))
        return Email(self.gmail,d=res)

class Label:
    "Gmail user or system label with `refresh`, `patch`, `rename`, and `delete` operations."
    def __init__(self, gmail, d: dict): store_attr('gmail,d')
    def __repr__(self): return f'Label({self.id}:{self.name})'
    @property
    def id(self): return self.d.get('id')
    @property
    def name(self): return self.d.get('name')
    @property
    def is_sys(self): return self.d.get('type')=='system' or self.id in _sys_lbls

    def refresh(self):
        "Reload this label"
        self.d = self.gmail._exec(self.gmail._u.labels().get(userId=self.gmail.user_id,id=self.id))
        self.gmail._lbls = None
        return self

    def delete(self):
        "Delete this label"
        res = self.gmail._exec(self.gmail._u.labels().delete(userId=self.gmail.user_id,id=self.id))
        self.gmail._lbls = None
        return res

    def patch(self,**kwargs):
        "Patch this label using `kwargs`"
        self.d = self.gmail._exec(self.gmail._u.labels().patch(userId=self.gmail.user_id,id=self.id,body=kwargs))
        self.gmail._lbls = None
        return self

    def rename(self,name):
        "Rename this label to `name`"
        return self.patch(name=name)
