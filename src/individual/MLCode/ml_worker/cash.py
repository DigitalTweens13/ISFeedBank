"""Use local evidence of failed withdrawals, including branch-only refusals."""

import re

CASH_DESK = re.compile(r'\bкасс(?:[аеуы]|ах|ир\w*)\b', re.I)
BRANCH = re.compile(r'\b(?:отделени\w*|филиал\w*|офис\w*|в\s+банк)\b', re.I)
CASH = re.compile(r'\bналич(?:н\w*|ие)\b', re.I)
MONEY = re.compile(r'\b(?:деньг\w*|денежн\w*\s+средств\w*)\b', re.I)
WITHDRAW = re.compile(r'\b(?:снять|снимать|сняти\w*|выда(?:ть|ли|ч[аеуы])|получ(?:ить|ил[аи]?))\b', re.I)
DIRECT_REFUSAL = re.compile(r'\b(?:отказ(?:ано|али|ался|алась)|не\s+выда(?:ли|ют|дут)|нет\s+кассир\w*)\b', re.I)
UNAVAILABLE = re.compile(
    r'\b(?:не\s+(?:могу|могла|смогу|могут|удалось|получилось)|нет\s+возможности)\b',
    re.I,
)
CONTEXT_BOUNDARY = re.compile(r'оставьте отзыв[, ]|ооо иа', re.I)

def find_candidates(text, windows):
    matches = []
    for i, first in enumerate(windows):
        for last in windows[i:i+3]:
            start, end = first['start'], last['end']
            quote = text[start:end]
            if len(quote) > 430 or CONTEXT_BOUNDARY.search(quote):
                continue
            desk = CASH_DESK.search(quote)
            cash_or_money = CASH.search(quote) or MONEY.search(quote)
            action = WITHDRAW.search(quote)
            refusal = DIRECT_REFUSAL.search(quote)
            unavailable = UNAVAILABLE.search(quote)
            # In a branch, require an explicit withdrawal rather than a generic
            # request to receive money. At a cash desk, the cash noun plus
            # an explicit withdrawal or receipt suffices.
            branch_withdrawal = BRANCH.search(quote) and MONEY.search(quote) and re.search(
                r'\b(?:снять|снимать|сняти\w*)\b', quote, re.I
            )
            if action and (branch_withdrawal or (desk and cash_or_money)) and (refusal or unavailable):
                matches.append(dict(start=start, end=end, quote=quote,
                                    direct_refusal=bool(refusal), cash_desk=bool(desk)))
    # For cash-desk evidence prefer the shortest self-contained refusal.
    # For a branch-only mention prefer an explicit denial of the withdrawal.
    return sorted(matches, key=lambda w: (
        not w['cash_desk'], not (w['cash_desk'] or w['direct_refusal']),
        w['end']-w['start'], w['start']
    ))
