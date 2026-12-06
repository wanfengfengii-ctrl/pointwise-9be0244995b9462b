"""两台共用的校对草答存储：本端当前修订与原号首执。

调用方需先取得 `BEGIN IMMEDIATE` 事务，再调用本模块的函数，
以便把「确认/封存保护」与「原号复领、修订递增」放在同一把库锁内。
"""


def init_review_drafts(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS review_drafts (
            attempt_id TEXT PRIMARY KEY,
            rev INTEGER NOT NULL CHECK(rev >= 0),
            answer_id TEXT
        );
        CREATE TABLE IF NOT EXISTS review_draft_requests (
            attempt_id TEXT NOT NULL, request_id TEXT NOT NULL,
            rev INTEGER NOT NULL, answer_id TEXT,
            PRIMARY KEY (attempt_id, request_id)
        );
    ''')


def get_review_draft(db, attempt_id):
    row = db.execute('SELECT rev, answer_id FROM review_drafts WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row is None:
        return {'rev': 0, 'answer_id': None}
    return {'rev': row[0], 'answer_id': row[1]}


def _saved(attempt_id, request_id, rev, answer_id):
    return {'status': 'saved', 'attempt_id': attempt_id, 'request_id': request_id,
            'rev': rev, 'answer_id': answer_id}


def validate_base_rev(base_rev):
    if not isinstance(base_rev, int) or isinstance(base_rev, bool) or base_rev < 0:
        raise ValueError('invalid_base_rev')


def replay_draft(db, attempt_id, request_id, base_rev, answer_id):
    """原号已成功时复领原首执；同参返回收据，异参抛 409，未办过返回 None。"""
    row = db.execute('''SELECT rev, answer_id FROM review_draft_requests
        WHERE attempt_id = ? AND request_id = ?''',
                     (attempt_id, request_id)).fetchone()
    if row is None:
        return None
    saved_rev, saved_answer = row
    if answer_id != saved_answer or base_rev != saved_rev - 1:
        raise FileExistsError('review_request_arguments_changed')
    return _saved(attempt_id, request_id, saved_rev, saved_answer)


def save_draft_locked(db, attempt_id, request_id, base_rev, answer_id):
    current = get_review_draft(db, attempt_id)
    if base_rev != current['rev']:
        raise FileExistsError('review_revision_stale')
    new_rev = current['rev'] + 1
    db.execute('''INSERT INTO review_drafts VALUES (?, ?, ?)
        ON CONFLICT(attempt_id) DO UPDATE SET rev = excluded.rev, answer_id = excluded.answer_id''',
               (attempt_id, new_rev, answer_id))
    db.execute('INSERT INTO review_draft_requests VALUES (?, ?, ?, ?)',
               (attempt_id, request_id, new_rev, answer_id))
    return _saved(attempt_id, request_id, new_rev, answer_id)
