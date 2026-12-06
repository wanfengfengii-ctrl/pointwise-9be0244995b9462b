import json

from review.drafts import (get_review_draft, init_review_drafts, replay_draft,
                           save_draft_locked, validate_base_rev)
from review.ticket import ReviewTicket, encode_ticket, parse_ticket


def init_review_loads(db):
    init_review_drafts(db)
    db.executescript('''
        CREATE TABLE IF NOT EXISTS review_loads (
            attempt_id TEXT PRIMARY KEY, ticket TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS review_finalizations (
            attempt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL, practice_rev INTEGER NOT NULL
        );
    ''')


def _loaded(db, attempt_id):
    row = db.execute('SELECT ticket FROM review_loads WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row is None:
        raise KeyError('review_not_loaded')
    return ReviewTicket(**json.loads(row[0]))


def load_review(db, desk_id, ticket):
    review = parse_ticket(ticket, desk_id)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT ticket FROM review_loads WHERE attempt_id = ?',
                         (review.attempt_id,)).fetchone()
        if row is None:
            db.execute('INSERT INTO review_loads VALUES (?, ?)',
                       (review.attempt_id, encode_ticket(review)))
        elif ReviewTicket(**json.loads(row[0])) != review:
            raise FileExistsError('review_ticket_changed')
    return {'status': 'loaded', 'attempt_id': review.attempt_id}


def review_state(db, attempt_id):
    """教师台汇读用内部咨询；未装载抛 404，由教师端转 202 待核。"""
    review = _loaded(db, attempt_id)
    return get_review_draft(db, review.attempt_id)


def _finalization(db, attempt_id):
    row = db.execute('''SELECT request_id, practice_rev FROM review_finalizations
        WHERE attempt_id = ?''', (attempt_id,)).fetchone()
    return row


def finalize_review(db, attempt_id, request_id, practice_rev):
    with db:
        db.execute('BEGIN IMMEDIATE')
        review = _loaded(db, attempt_id)
        if not isinstance(practice_rev, int) or isinstance(practice_rev, bool) or practice_rev <= 0:
            raise ValueError('invalid_revision:practice_rev')
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError('invalid_request_id')
        existing = _finalization(db, attempt_id)
        current = get_review_draft(db, attempt_id)
        if existing is not None:
            existing_request, existing_rev = existing
            if existing_request == request_id:
                if existing_rev != practice_rev:
                    raise FileExistsError('review_request_arguments_changed')
                return current
            if current['rev'] != practice_rev:
                raise FileExistsError('practice_revision_stale')
        elif current['rev'] != practice_rev:
            raise FileExistsError('practice_revision_stale')
        if current['answer_id'] is None:
            raise FileExistsError('review_draft_empty')
        db.execute('''INSERT INTO review_finalizations VALUES (?, ?, ?)
            ON CONFLICT(attempt_id) DO UPDATE SET request_id = excluded.request_id,
                practice_rev = excluded.practice_rev''',
                   (attempt_id, request_id, practice_rev))
        return current


def practice_save_draft(db, attempt_id, request_id, base_rev, answer_id):
    if not isinstance(answer_id, str) or not answer_id.strip():
        raise ValueError('invalid_answer_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        review = _loaded(db, attempt_id)
        validate_base_rev(base_rev)
        replay = replay_draft(db, attempt_id, request_id, base_rev, answer_id)
        if replay is not None:
            return replay
        if _finalization(db, attempt_id) is not None:
            raise FileExistsError('review_already_confirmed')
        if answer_id not in review.answers:
            raise ValueError('answer_outside_edition')
        return save_draft_locked(db, attempt_id, request_id, base_rev, answer_id)
