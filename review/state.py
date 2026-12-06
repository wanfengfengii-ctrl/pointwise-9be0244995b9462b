class PendingReview(Exception):
    """对端状态暂不可判明，调用方以 HTTP 202 待核应答。"""

    def __init__(self, error='review_pending'):
        super().__init__(error)
        self.document = {'status': 'pending', 'error': error}


def _has_table(db, name):
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                     (name,)).fetchone()
    return row is not None


def is_review_attempt(db, attempt_id):
    if not _has_table(db, 'review_sessions'):
        return False
    row = db.execute('SELECT 1 FROM review_sessions WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    return row is not None
