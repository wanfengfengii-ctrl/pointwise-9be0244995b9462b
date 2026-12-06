import json
from dataclasses import asdict

from learners.answers import AnswerReceipt, get_answer
from learners.attempts import get_attempt
from lessons.catalog import get_edition
from review.drafts import (get_review_draft, replay_draft, save_draft_locked,
                           validate_base_rev)
from review.state import PendingReview
from review.ticket import ReviewTicket, encode_ticket, ticket_document


def init_review_sessions(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS review_sessions (
            attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
            desk_id TEXT NOT NULL, ticket TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS review_confirmations (
            attempt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL, receipt TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS review_confirm_requests (
            attempt_id TEXT NOT NULL, request_id TEXT PRIMARY KEY,
            teacher_rev INTEGER NOT NULL, practice_rev INTEGER NOT NULL,
            selected_side TEXT NOT NULL
        );
    ''')


def _session(db, attempt_id):
    row = db.execute('SELECT desk_id, ticket FROM review_sessions WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row is None:
        raise KeyError('review_not_found')
    return row


def open_review(db, attempt_id, desk_id, registered_desk):
    with db:
        db.execute('BEGIN IMMEDIATE')
        attempt = get_attempt(db, attempt_id)
        if not isinstance(desk_id, str) or not desk_id.strip():
            raise ValueError('invalid_desk_id')
        if desk_id != registered_desk:
            raise FileExistsError('unregistered_desk')
        if get_answer(db, attempt_id) is not None:
            raise FileExistsError('attempt_answered')
        row = db.execute('SELECT desk_id, ticket FROM review_sessions WHERE attempt_id = ?',
                         (attempt_id,)).fetchone()
        if row is not None:
            existing_desk, ticket_text = row
            if existing_desk != desk_id:
                raise FileExistsError('review_arguments_changed')
            return {'status': 'opened', 'ticket': json.loads(ticket_text)}
        edition = get_edition(db, attempt.edition_id)
        ticket = ReviewTicket(attempt_id, attempt.learner_id, edition.edition_id,
                              desk_id, list(edition.answers))
        db.execute('INSERT INTO review_sessions VALUES (?, ?, ?)',
                   (attempt_id, desk_id, encode_ticket(ticket)))
        return {'status': 'opened', 'ticket': ticket_document(ticket)}


def read_review(db, attempt_id, consult_state):
    _session(db, attempt_id)
    teacher = get_review_draft(db, attempt_id)
    practice = consult_state(attempt_id)
    if practice is None:
        raise PendingReview('practice_draft_unavailable')
    return {'status': 'ready', 'teacher': teacher, 'practice': practice}


def _positive_rev(value, name):
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f'invalid_revision:{name}')


def _validate_confirm_args(teacher_rev, practice_rev, selected_side):
    _positive_rev(teacher_rev, 'teacher_rev')
    _positive_rev(practice_rev, 'practice_rev')
    if selected_side not in ('teacher', 'practice'):
        raise ValueError('invalid_selected_side')


def _confirmation(db, attempt_id):
    row = db.execute('SELECT receipt FROM review_confirmations WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    return json.loads(row[0]) if row else None


def get_confirmation_receipt(db, attempt_id):
    return _confirmation(db, attempt_id)


def _store_receipt(db, attempt_id, request_id, receipt):
    db.execute('INSERT INTO review_confirmations VALUES (?, ?, ?)',
               (attempt_id, request_id, json.dumps(receipt, ensure_ascii=False)))


def confirm_review(db, attempt_id, request_id, teacher_rev, practice_rev, selected_side,
                   finalize_practice):
    _session(db, attempt_id)
    _validate_confirm_args(teacher_rev, practice_rev, selected_side)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _confirmation(db, attempt_id)
        if existing is not None:
            _check_replay(existing, attempt_id, request_id, teacher_rev, practice_rev, selected_side)
            return {'status': 'confirmed', 'receipt': existing}
        recorded = _pending_request(db, attempt_id, request_id)
        if recorded is not None and recorded != (teacher_rev, practice_rev, selected_side):
            raise FileExistsError('review_request_arguments_changed')
    try:
        practice_state = finalize_practice(attempt_id, request_id, practice_rev)
    except PendingReview:
        with db:
            db.execute('BEGIN IMMEDIATE')
            _session(db, attempt_id)
            _record_pending(db, attempt_id, request_id, teacher_rev, practice_rev, selected_side)
        raise
    with db:
        db.execute('BEGIN IMMEDIATE')
        attempt = get_attempt(db, attempt_id)
        edition = get_edition(db, attempt.edition_id)
        existing = _confirmation(db, attempt_id)
        if existing is not None:
            _check_replay(existing, attempt_id, request_id, teacher_rev, practice_rev, selected_side)
            return {'status': 'confirmed', 'receipt': existing}
        _record_pending(db, attempt_id, request_id, teacher_rev, practice_rev, selected_side)
        current_teacher = get_review_draft(db, attempt_id)
        if current_teacher['rev'] != teacher_rev:
            raise FileExistsError('teacher_revision_stale')
        if practice_state['rev'] != practice_rev:
            raise FileExistsError('practice_revision_stale')
        side = current_teacher if selected_side == 'teacher' else practice_state
        answer_id = side['answer_id']
        if answer_id is None:
            raise FileExistsError('review_draft_empty')
        correct = answer_id == edition.correct
        answer = asdict(AnswerReceipt(attempt_id, edition.edition_id, answer_id, correct))
        receipt = {'attempt_id': attempt_id, 'request_id': request_id,
                   'teacher_rev': teacher_rev, 'practice_rev': practice_rev,
                   'selected_side': selected_side, 'answer': answer}
        db.execute('INSERT INTO answers VALUES (?, ?, ?, ?)',
                   (attempt_id, edition.edition_id, answer_id, int(correct)))
        _store_receipt(db, attempt_id, request_id, receipt)
        return {'status': 'confirmed', 'receipt': receipt}


def _pending_request(db, attempt_id, request_id):
    row = db.execute('''SELECT teacher_rev, practice_rev, selected_side
        FROM review_confirm_requests WHERE attempt_id = ? AND request_id = ?''',
                     (attempt_id, request_id)).fetchone()
    return row


def _record_pending(db, attempt_id, request_id, teacher_rev, practice_rev, selected_side):
    row = db.execute('''SELECT teacher_rev, practice_rev, selected_side
        FROM review_confirm_requests WHERE attempt_id = ? AND request_id = ?''',
                     (attempt_id, request_id)).fetchone()
    if row is not None:
        if row != (teacher_rev, practice_rev, selected_side):
            raise FileExistsError('review_request_arguments_changed')
        return
    db.execute('INSERT INTO review_confirm_requests VALUES (?, ?, ?, ?, ?)',
               (attempt_id, request_id, teacher_rev, practice_rev, selected_side))


def _check_replay(existing, attempt_id, request_id, teacher_rev, practice_rev, selected_side):
    expected = (request_id, teacher_rev, practice_rev, selected_side)
    actual = (existing['request_id'], existing['teacher_rev'], existing['practice_rev'],
              existing['selected_side'])
    if actual != expected:
        raise FileExistsError('review_already_confirmed')


def teacher_save_draft(db, attempt_id, request_id, base_rev, answer_id):
    if not isinstance(answer_id, str) or not answer_id.strip():
        raise ValueError('invalid_answer_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        _session(db, attempt_id)
        validate_base_rev(base_rev)
        replay = replay_draft(db, attempt_id, request_id, base_rev, answer_id)
        if replay is not None:
            return replay
        if _confirmation(db, attempt_id) is not None:
            raise FileExistsError('review_already_confirmed')
        attempt = get_attempt(db, attempt_id)
        edition = get_edition(db, attempt.edition_id)
        if answer_id not in edition.answers:
            raise ValueError('answer_outside_edition')
        return save_draft_locked(db, attempt_id, request_id, base_rev, answer_id)
