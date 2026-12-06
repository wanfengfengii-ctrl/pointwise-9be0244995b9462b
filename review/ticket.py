import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ReviewTicket:
    attempt_id: str
    learner_id: str
    edition_id: str
    desk_id: str
    answers: list[str]


def ticket_document(ticket):
    return asdict(ticket)


def _nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def parse_ticket(packet, desk_id):
    """装载件不含正确答案、判分或提示正文，且只交指定练习台。"""
    if not isinstance(packet, dict):
        raise ValueError('invalid_ticket')
    fields = {'attempt_id', 'learner_id', 'edition_id', 'desk_id', 'answers'}
    if set(packet) != fields:
        raise ValueError('invalid_ticket_fields')
    try:
        ticket = ReviewTicket(**packet)
    except TypeError as exc:
        raise ValueError('invalid_ticket_fields') from exc
    identity = (ticket.attempt_id, ticket.learner_id, ticket.edition_id, ticket.desk_id)
    if not all(map(_nonempty_text, identity)):
        raise ValueError('invalid_ticket_identity')
    if ticket.desk_id != desk_id:
        raise FileExistsError('ticket_for_another_desk')
    if (not isinstance(ticket.answers, list) or len(ticket.answers) < 1
            or not all(map(_nonempty_text, ticket.answers))
            or len(set(ticket.answers)) != len(ticket.answers)):
        raise ValueError('invalid_ticket_answers')
    return ticket


def encode_ticket(ticket):
    return json.dumps(ticket_document(ticket), ensure_ascii=False)
