"""Cheap first pass: could this email be a newsletter? Also the eval baseline."""
from . import config


def is_candidate(email) -> bool:
    subject = email["subject"].lower()
    if any(k in subject for k in config.TRANSACTIONAL_KEYWORDS):
        return False
    if email["list_unsubscribe"]:
        return True
    body = email["body"].lower()
    return any(k in body for k in config.UNSUBSCRIBE_KEYWORDS)
