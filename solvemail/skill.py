"""Search and read Gmail, download attachments, organize mail with labels and prepare drafts.

### Connect
- `from solvemail.skill import *`; await network operations
- `creds = await oauth_creds(account='me@example.com')`; `gmail = Gmail(creds)`; check the account with `(await gmail.profile()).email`
- Gclientid stores tokens under `~/.config/gclientid/`. Omit `scopes`. The Gmail preset grants full mail access; the skill allows a subset
- Missing or invalid token: Gclientid follows its configured `reauth` setting. The browser flow waits for consent. On `ValueError` naming a `gclientid-auth` command, show it to the user and ask them to run it. `reauth=False` skips browser authorization

### Find and read
- `emails = await gmail.search_emails('from:stripe has:attachment newer_than:30d')`; `search_threads` for conversations, `search_drafts` for drafts
- Gmail syntax: `subject:`, `to:me`, `is:unread`, `is:starred`, `in:inbox`, `label:Receipts`, `after:2026/01/01`. Empty results don't prove absence; try another sender domain, username, filename or phrase
- Search batches metadata: `e.frm`, `e.to`, `e.subj`, `e.date` (string), `e.labelIds`, `e.snippet`. Many bodies: request `fmt='full'` up front
- `t.emails`: conversation in order; `t.last`: most recent email; `d.email`: message in draft `d`
- `await e.body()`: readable text; `await e.html()`: HTML or escaped plain text. Both strip Gmail signatures and quotes; `clean=False` keeps them. `await e.text`: plain-text part
- `await e.attachments` for one email or `await t.attachments` for a thread. Inspect `att.filename`, `att.mimeType`, `att.size` before downloading. `await att.fetch()` returns bytes; `save=` writes to a directory or file

### Organize and draft
- `await gmail.labels()`, `await gmail.label('Receipts')` by name or ID, `await gmail.find_labels('rec')` by substring; `lbl = await gmail.create_label('Receipts')`, `await lbl.rename('Invoices')`
- For labels without a named action: `await e.modify(add='Receipts')`, `await e.modify(rm='Receipts')` on an email, collection of emails or thread; `await gmail.batch_modify(ids, add='Receipts')` for message IDs
- Pass a label or a list of labels, not an iterator    /the skill checks the same arguments after lookup
- Use named actions for `UNREAD` (`mark_read`, `mark_unread`), `STARRED` (`star`, `unstar`) and `INBOX` (`archive`, `inbox`)
- `d = await gmail.create_draft(to=addr, subj='Invoice', body='See attached.', att=['invoice.pdf'])`. `await d.update(...)` replaces the message. Include the full body and any attachments you want to keep
- `await e.reply_draft(body=...)` replies to that email; `await t.reply_draft(body=...)` to the latest in the thread. `reply_all=True` copies other recipients. Neither sends

### Not enabled by default
- Ask the user to enable operations outside the allow list before using them: sending (`gmail.send`, `d.send`, `reply`, `forward`), `trash`, `untrash`, permanent deletion and `unsubscribe` (sends email or posts to a URL)
- After losing a send response, check Sent before trying again
"""

from collections.abc import Collection
from fastcore.utils import L
from fastgws.auth import oauth_creds
from pyskills.core import allow
from .core import Gmail, Email, Emails, Thread, Threads, Draft, Drafts, Label, EmailAttachment

__all__ = ['Gmail', 'Email', 'Emails', 'Thread', 'Threads', 'Draft', 'Drafts', 'Label', 'EmailAttachment', 'oauth_creds']


def _labels(obj, args, kwargs, data):
    if isinstance(obj, Gmail): args = args[1:]  # batch_modify starts with message IDs
    for group in (*args, kwargs.get('add'), kwargs.get('rm')):
        if group is not None and not isinstance(group, (Label, Collection)): raise PermissionError('Pass labels as a list, not an iterator')
        for label in L(group):
            name = (label.id if isinstance(label, Label) else label).upper()
            if name in ('TRASH','UNREAD','STARRED','INBOX'): raise PermissionError(f'Use the named action for {name}')


_actions = ['refresh', ('modify', _labels), 'mark_read', 'mark_unread', 'star', 'unstar', 'archive', 'inbox']
allow({
    Gmail: ['__init__', 'profile', 'search_emails', 'search_threads', 'search_drafts', 'create_draft',
            'labels', 'label', 'find_labels', 'create_label', 'lbl_ids', ('batch_modify', _labels)],
    Email: [*_actions, 'html', 'body', 'reply_draft'],
    Emails: _actions,
    Thread: [*_actions, 'reply_draft'],
    Draft: ['refresh', 'update'],
    Label: ['refresh', 'rename'],
    EmailAttachment: ['fetch'],
})
