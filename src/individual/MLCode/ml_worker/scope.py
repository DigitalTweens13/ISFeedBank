"""Disambiguate a product failure from a channel, destination or prerequisite."""

import re

from review_topics.taxonomy import ADMIN

from .polarity import FAILURE

# Keep the negative decision when another passage describes a problem with
# this product. A channel can itself fail during an unrelated transaction.
CARD_ISSUE = re.compile(
    r"(?:карт\w*|лимит\w*)[^.!?]{0,40}(?:заблок|не работа|не актив|не достав|не выдал|"
    r"не приш|не готов|не оформ|не закр|не получ|просроч|отклони|недоступ|комисси)|"
    r"(?:заблокир|перевыпус|доставк|не (?:оформ|выда|получ|привез|закр)|снизил|обнулил)"
    r"[^.!?]{0,35}(?:карт|лимит)|комисси\w* за обслуживан|льготн\w* период", re.I)
CARD_CONTEXT = re.compile(
    r"\b(?:на (?:\w+ ){0,2}карт[уе]|с (?:\w+ ){0,2}карты|номер\w* карты|реквизит\w* карт\w*|"
    r"сим[- ]карт\w*|карт\w* (?:была )?(?:другого|иного) (?:филиала|банка))\b", re.I)
REWARD_CONTEXT = re.compile(
    r"(?:после получени\w* карт|оформ\w* карт\w*[^.!?]{0,60}(?:ссылк|акци|партн[её]р))", re.I)
TRANSFER_CONTEXT = re.compile(
    r"\b(?:перев[её]л\w* зарплат\w*|перевод\w* заработной платы|"
    r"без перевода на сч[её]т|нажать\s*[«\"“]?перевести)\b", re.I)
TRANSFER_ISSUE = re.compile(
    r"(?:перевод\w*|деньги)[^.!?]{0,45}(?:не дош|не приш|не поступ|не проход|завис|задерж|отклон)|"
    r"(?:комисси|заблокир|не (?:смог|могу|удалось))[^.!?]{0,40}перев", re.I)
PAYMENT_CONTEXT = re.compile(
    r"(?:оплат\w*[^.!?]{0,40}(?:долг|задолженност|кредит|ипотек)|"
    r"(?:ежемесячно|регулярно)[^.!?]{0,35}вношу оплату|"
    r"(?:хотел\w*|планировал\w*|собирал\w*)[^.!?]{0,50}оплатить|"
    r"при попытке оплат\w*[^.!?]{0,80}карт\w* заблокир|"
    r"оплату (?:сделал|произв[её]л)\w*[^.!?]{0,55}ничего не получил)", re.I)
PAYMENT_ISSUE = re.compile(
    r"(?:оплат\w*|плат[её]ж\w*)[^.!?]{0,40}(?:не (?:проход|прош|удал|получ)|отклон|"
    r"дважды|два раза|завис|ошибк)|(?:не (?:проход|прош|могу|удал)|отклон)\w*[^.!?]{0,30}оплат", re.I)
APP_ISSUE = re.compile(
    r"(?:вход\w* в |войти в |обнови|переустанов|авторизац|подвиса|зависа|сбой|ошибк|"
    r"не (?:отобража|работа|открыва|запуска|загружа|приход|приш|удал|смог|могу)|недоступ|"
    r"не все можно|не уда[её]тся|вылета|нет доступа)", re.I)
APP_CHANNEL = re.compile(
    r"(?:через чат|в чат\w* (?:мобильного )?приложения|заявк\w* на сайте|"
    r"(?:заглян|заш[её]л|зашла|подписыва)\w* в (?:приложени|личн)|"
    r"без уведомления (?:клиент|меня)|в личном кабинете заявлени)", re.I)
APP_INSTRUCTIONS = re.compile(
    r"(?:можно|нужно|надо|следует) (?:в (?:мобильном )?приложении|в личном кабинете)|"
    r"в приложении (?:можно|надо|нужно|следует)", re.I)
PAYMENT_DECLINED = re.compile(r"\b(?:оплат|плат[её]ж)\w*[^.!?]{0,35}не (?:проход|прош)\w*", re.I)
TOO_DIFFICULT = re.compile(r"оформлени\w* карт\w*\s+(?:очень |слишком )?(?:сложн|неудобн)", re.I)
CARD_FACT = re.compile(r"(?:^закрыл[аи]? карту(?: и сч[её]т)?(?:$|,)|(?:нажать|выбрать) на карт\w*[^.!?]{0,40}реквизит)", re.I)
CASH_OPERATION = re.compile(r"сня[тл]|снима|касс|выда[тлч]|наличн|банкомат|купюр|терминал|внес", re.I)
LOAN_CONTEXT = re.compile(r"ипотечн\w* сч[её]т|кредитом вне льготного периода", re.I)
LOAN_ISSUE = re.compile(r"погаш|просроч|отказ|не одобр|ставк\w* по (?:кредит|ипотек)", re.I)
APP_PRAISE = re.compile(r"(?<!не )\bудобн\w* (?:образом|интерфейс|функци)", re.I)


def decision(topic, quote, windows, topics):
    """Reconsider negative evidence, never discarding the only subject."""
    def supported(issue):
        return issue.search(quote) or any(
            topic in w["explicit"] and issue.search(w["quote"]) for w in windows
        )

    if FAILURE.search(quote):
        return "negative"
    if topic == 108:
        if supported(APP_ISSUE):
            return "negative"
        if APP_PRAISE.search(quote):
            return "positive"
        if APP_INSTRUCTIONS.search(quote):
            return "neutral"
    if topic == 102 and CARD_FACT.search(quote) and not supported(CARD_ISSUE):
        return "neutral"
    if len(topics) < 2:
        return "negative"

    # No evidence of a fault with this topic beyond its incidental mention.
    if topic == 102:
        incidental = CARD_CONTEXT.search(quote) or (107 in topics and REWARD_CONTEXT.search(quote))
        if (incidental or ADMIN.search(quote)) and not supported(CARD_ISSUE):
            return None
    if topic == 101 and TRANSFER_CONTEXT.search(quote) and not supported(TRANSFER_ISSUE):
        return None
    if topic == 103 and PAYMENT_CONTEXT.search(quote) and not supported(PAYMENT_ISSUE):
        return None
    if topic == 104 and not any(104 in w["explicit"] for w in windows) and not CASH_OPERATION.search(quote):
        return None
    if topic == 105 and LOAN_CONTEXT.search(quote) and not supported(LOAN_ISSUE):
        return None
    if topic == 108 and APP_CHANNEL.search(quote):
        return None
    return "negative"


def refine(pairs, windows):
    """Resolve each topic against the original set, independently of ID order."""
    result = {}
    for topic, pair in pairs.items():
        quote = pair["quote"]
        label = pair["sentiment"]
        if label == "negative":
            label = decision(topic, quote, windows, pairs)
        elif ((topic == 103 and PAYMENT_DECLINED.search(quote))
              or (topic == 102 and TOO_DIFFICULT.search(quote))):
            label = "negative"
        if label is not None:
            result[topic] = dict(pair, sentiment=label)
    # If all proposed subjects look incidental the target is ambiguous.
    # Preserve the predictions rather than suppressing the entire review.
    return result or pairs
