"""Access policy for a task record. No worker, analysis or network dependencies."""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path


GUEST = re.compile(r'g_[a-f0-9]{32}')
TOKEN_PATTERN = r'(?:[a-f0-9]{32}|[a-f0-9]{8})'
JOB_ID = re.compile(r'vgv_[0-9]{8}_[0-9]{6}_' + TOKEN_PATTERN)
PHYLO_JOB_ID = re.compile(r'phylo_[0-9]{8}_[0-9]{6}_' + TOKEN_PATTERN)


def new_job_id(prefix='vgv'):
    """Create a high-entropy capability token while retaining readable timing."""
    return prefix + '_' + time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex


def approved(row):
    """The legacy published bit alone was set automatically for visitors."""
    stamp = (row or {}).get('publication_approved_at')
    return bool(row and row.get('published') == 1 and row.get('state') == 'done'
                and type(stamp) in (int, float) and stamp > 0)


def authorized(row, *, uid='', guest='', administrator=False, read_only=True):
    """Job reads are capability links; writes stay owner/account scoped."""
    if not row:
        return False
    if read_only or administrator:
        return True
    if row.get('user_id'):
        return bool(uid and row['user_id'] == uid)
    return bool(GUEST.fullmatch(guest or '') and guest == row.get('owner'))


def archived_example(root, job_id, runtime_path, result=None):
    """No DB row is not a publication signal. Only a pre-existing, separately
    archived example with its actual runtime link can be read without a row.
    No job contents need to be opened to establish this classification.
    """
    if not JOB_ID.fullmatch(job_id or ''):
        return False
    try:
        archives = (Path(root) / 'src/web/site' / 'tools' / 'evolution' / 'examples').resolve(strict=True)
        example = (archives / job_id).resolve(strict=True)
        if example.parent != archives or example.name != job_id:
            return False
        folder = (example / 'job').resolve(strict=True)
        files = (example / 'results').resolve(strict=True)
        if folder.parent != example or files.parent != example or not folder.is_dir() or not files.is_dir():
            return False
        if Path(runtime_path).resolve(strict=True) != folder:
            return False
        if result is not None:
            actual = Path(result).resolve(strict=True)
            return actual.is_file() and files in actual.parents
        return True
    except (ValueError, OSError, RuntimeError):
        return False


def visible_status(status):
    """Never return browser ownership identifiers in a public or private status."""
    hidden = {'owner', 'user_id', 'user_uid', 'ip', 'email', 'guest', 'guest_id',
              'token', 'cookie', 'payload', 'pvdb_guest', 'pvdb_sso'}

    def scrub(obj):
        if isinstance(obj, dict):
            return {k: scrub(v) for k, v in obj.items() if str(k).lower() not in hidden}
        if isinstance(obj, list):
            return [scrub(v) for v in obj]
        return obj

    return scrub(status)
