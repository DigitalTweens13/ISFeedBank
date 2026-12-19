"""Reconcile evidence-level and contextual sentiment predictions."""

import re

from review_topics.taxonomy import ADMIN

COMPLAINT = re.compile(
    r"\b(?:не\s+(?:выда\w*|выдал\w*|оформи\w*|получ\w*|вернул\w*|"
    r"выплат\w*|работа\w*|поступ\w*|прош[её]л\w*|проход\w*|начисл\w*|"
    r"мож\w*|переда\w*|приш[её]л\w*|активир\w*|закрыл\w*)|"
    r"недоступн\w*|отклон\w*|отказал\w*|ухудш\w*|задержал\w*|"
    r"обман\w*|некомпетент\w*|навяз\w*|не\s*возможн\w*|"
    r"без\s+(?:каких-либо\s+)?предупреждени\w*|"
    r"долж\w*\s+(?:был\w*\s+)?(?:уже\s+)?прийти)\b", re.I
)
NO_PRESSURE = re.compile(r"\bне\s+навяз\w*\b", re.I)
RELIEF = re.compile(r"\bбез\s+(?:задержек|проблем|сбоев|нареканий)\b", re.I)

NO_WAIT = re.compile(r"\b(?:не пришлось (?:долго )?ждать|ждать (?:долго )?не пришлось)\b", re.I)
FAILURE = re.compile(r"\b(?:не\s+(?:дош[её]л|работа(?:ет|ют))|(?<!не )пришлось ждать|"
                     r"списал\w*\s+(?:дважды|два раза)|верните (?:деньги|средства))\b", re.I)
THANKS = re.compile(r"\b(?:спасибо за|благодарю за|удобн(?:ый|ое|ая)|выгодн(?:ый|ое|ая))\b", re.I)


def reconcile(quote, contextual, local):
    if ADMIN.search(quote):
        return contextual
    complaint = COMPLAINT.search(NO_PRESSURE.sub("", quote))
    if FAILURE.search(quote) or (complaint and local == "negative"):
        return "negative"
    if not complaint and NO_WAIT.search(quote):
        return "positive"
    if not complaint and local == "positive" and (RELIEF.search(quote) or THANKS.search(quote)):
        return "positive"
    return contextual
