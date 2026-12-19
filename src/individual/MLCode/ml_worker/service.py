"""Find supported customer-service outcomes in contiguous source spans (topic 109)."""

import re

from review_annotation import spans

CONTACT = re.compile(r"обращени|обратил|оператор|контактн\w* центр|кол\S* центр|"
                     r"горяч\w* лини|поддержк|сотрудник|\bчат|просьб|спросил|звонил|запрос", re.I)
REFUSAL = re.compile(r"\bпричину\b[^.!?]{0,60}\bназвать\s+отказались\b", re.I)
CALL_QUEST = re.compile(
    r"\bдозвониться\s+до\s+оператора\b[^.!?;\n]{0,60}?\bтот\s+ещ[её]\s+квест\b", re.I
)
STAFF = re.compile(r"\b(?:сотрудник|оператор|консультант)\w*", re.I)
GUIDANCE = re.compile(r"\b(?:инструкци|указани|рекомендаци)\w*", re.I)
CONTRADICTION = re.compile(r"\b(?:противореч\w*|(?:обесценив|опроверг)\w*[^.!?]{0,40}предыдущ\w*)", re.I)
BRANCH = re.compile(r"\b(?:отделени|офис)\w*", re.I)
WASTED_TRIP = re.compile(
    r"\b(?:съезд\w*|поезд\w*|приеха\w*|ходил\w*)\s+(?:впустую|зря)\b|"
    r"\b(?:впустую|зря)\s+(?:съезд\w*|поезд\w*|приеха\w*|ходил\w*)", re.I
)
REPRESENTATIVE_DECEPTION = re.compile(
    r"\bобманул[аи]?\s+(?:(?:меня|нас|их|ваш|ваша|ваши|банка)\s+){0,3}представител\w*\b|"
    r"\bпредставител\w*\s+(?:банка\s+)?обманул[аи]?\s+(?:меня|нас)\b", re.I
)
REPEATED_REFUSAL = re.compile(
    r"\bобращени\w*\b[^.!?\n]{0,80}\b(?:несколько раз|повторно)\b"
    r"[^.!?\n]{0,80}\b(?:каждый раз|снова|опять)\b[^.!?\n]{0,40}"
    r"\b(?:получ\w*\s+отказ\w*|отказал\w*)\b", re.I
)
DISPUTED_REASON = re.compile(r"\bкак я мог\w*\b[^.!?\n]{0,85}\bесли я\b", re.I)
PREMIUM_CARD = re.compile(r"\bоформ\w*[^.!?\n]{0,80}\bкарт\w*[^.!?\n]{0,50}\bпремиум\w*\b", re.I)
DECLINED_PREMIUM = re.compile(r"\bотказал(?:ась|ся)\b[^.!?\n]{0,80}\bпремиум\w*\s+мне\s+не\s+нуж\w*", re.I)
CARD_REISSUE = re.compile(r"\bперевыпус[кт]\w*[^.!?\n]{0,60}\bкарт\w*", re.I)
FAILURE = re.compile(
    r"без ответа|не получ\w* ответ|ответ\w* (?:так и )?не (?:дал|поступ|получ)|"
    r"не (?:смог\w*|могут|удалось) (?:мне )?(?:помочь|решить|объяснить)|"
    r"причин\w*[^.!?]{0,60}(?:назвать|объяснить) отказал|"
    r"(?:вопрос|просьб)\w*[^.!?]{0,60}игнорир|не умеют решать|"
    r"ответ\w* только через \d+ дн|продлил\w* срок устранения", re.I
)


CLOCK = r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)"
WEEKEND_LIMIT = re.compile(
    r"звонки[^.!?\n]{0,60}запрещены в выходные[^.!?\n]{0,50}до (?:наступления )?" + CLOCK, re.I
)
PROMOTIONAL_CALL = re.compile(
    r"(?:суббота|воскресенье),?\s*" + CLOCK + r"\s+поступил звонок с предложением", re.I
)


def early_weekend_calls(text, bounds):
    for i, (start, end) in enumerate(bounds):
        limit = WEEKEND_LIMIT.search(text[start:end])
        if not limit:
            continue
        for a, b in bounds[i + 1:]:
            if a - end > 500:
                break
            call = PROMOTIONAL_CALL.search(text[a:b])
            if call and tuple(map(int, call.groups())) < tuple(map(int, limit.groups())):
                yield dict(start=start, end=b, anchor=(a, b), quote=text[start:b],
                           cue="early_weekend_call", limit=limit.group(1) + ":" + limit.group(2),
                           actual=call.group(1) + ":" + call.group(2))


def proposals(text):
    bounds = spans(text)
    yield from early_weekend_calls(text, bounds)
    for i, (start, end) in enumerate(bounds):
        fragment = text[start:end]
        if (STAFF.search(fragment) and PREMIUM_CARD.search(fragment)
                and DECLINED_PREMIUM.search(fragment)):
            for neighbor in (i, i + 1, i - 1):
                if not 0 <= neighbor < len(bounds):
                    continue
                a, b = bounds[neighbor]
                if CARD_REISSUE.search(text[a:b]):
                    left, right = min(a, start), max(b, end)
                    yield dict(start=left, end=right, anchor=(start, end), quote=text[left:right],
                               cue="unwanted_premium")
                    break
        refusal = REPEATED_REFUSAL.search(fragment)
        if refusal:
            yield dict(start=start, end=end, anchor=(start, end), quote=fragment,
                       cue="repeated_refusal", disputed_reason=bool(DISPUTED_REASON.search(fragment, refusal.end())))
            continue
        if REPRESENTATIVE_DECEPTION.search(fragment):
            yield dict(start=start, end=end, anchor=(start, end), quote=fragment,
                       cue="representative_deception")
            continue
        if BRANCH.search(fragment) and WASTED_TRIP.search(fragment):
            yield dict(start=start, end=end, anchor=(start, end), quote=fragment, cue="wasted_branch_trip")
            continue
        if (STAFF.search(fragment) and GUIDANCE.search(fragment)
                and CONTRADICTION.search(fragment)):
            yield dict(start=start, end=end, anchor=(start, end), quote=fragment, cue="conflicting_guidance")
            continue
        match = CALL_QUEST.search(text[start:end])
        if match:
            yield dict(start=start + match.start(), end=start + match.end(), anchor=(start, end),
                       quote=match.group(), cue="call_quest")
            continue
        if REFUSAL.search(text[start:end]):
            yield dict(start=start, end=end, anchor=(start, end), quote=text[start:end])
            continue
        if not FAILURE.search(text[start:end]):
            continue
        for j in (i, i - 1, i + 1):
            if 0 <= j < len(bounds):
                a, b = bounds[j]
                if CONTACT.search(text[a:b]):
                    left, right = min(a, start), max(b, end)
                    yield dict(start=left, end=right, anchor=(start, end), quote=text[left:right])
                    break


PRAISE = re.compile(
    r"\b(?:поблагодарить|благодарю|спасибо)\b[^.!?\n]{0,80}\bза\s+оперативн\w*\s+помощь\b|"
    r"\bответил\w*\s+(?:достаточно\s+)?быстро\b[^.!?\n]{0,40}\bждать\s+(?:практически\s+)?не пришлось\b",
    re.I,
)
CONFIRMATION = re.compile(
    r"доволен\w*\s+консультаци|консультаци\w*\s+остал\w*\s+(?:полностью\s+)?довол|"
    r"спасибо[^.!?\n]{0,60}(?:решение проблемы|качественную поддержку)", re.I
)


REPAIR_PROMISE = re.compile(
    r"\bобязал\w*\s+(?:устранить|исправить)\s+(?:ошибку|сбой)\s+в кратчайшие сроки\b", re.I
)
LOAN_NOT_CORRECTED = re.compile(
    r"\bкорректировка\s+ссудного\s+сч[её]та\s+не произведена\b", re.I
)


PLATFORM = re.compile(r"оставьте отзыв[, ]|ооо иа", re.I)
SERVICE_FAILURE = re.compile(
    r"не\s+(?:ответил|перезвонил|помог|переключа|дозвони|позвони|могут ответить)\w*|"
    r"никаких?\s+ответ\w*|без\s+объяснени\w*|игнор\w*|хам\w*|грубо|"
    r"не\s+смог\w*\s+(?:помочь|объяснить)|ничем помочь не могут|"
    r"ответ\w*[^.!?]{0,40}(?:через \d+ час|не поступ)|сбросил\w*|"
    r"шаблонн\w*|копипаст\w*|не\s+дозвон\w*|невозможно связаться|"
    r"помощь[^.!?]{0,30}нулев|не захотели вникать|"
    r"(?:очеред|ожидани)\w*[^.!?]{0,50}(?:долго|час|минут)|"
    r"(?:долго|час|минут)[^.!?]{0,50}(?:очеред|ожидани|обслужив)|"
    r"номер отправления скрывают|удалил\w* обращени|"
    r"неуполномочен\w*|не уполномочен\w*|безуспешн\w*|"
    r"ответа не было|не отвечает|не ответили|никто не звонит|сотрудников не было|"
    r"не могу связаться|дозвон\w* тщетн\w*|не переключает|линия не работает|"
    r"звонка не было|звонка не поступ|его не поступало|не дают ответа|"
    r"не могут дождаться ответа|надо подождать|опять ждать|"
    r"\bвместо соединения\b|\bвынужден\w*[^.!?]{0,40}слушать\b|"
    r"не информир\w*|не проинформир\w*|не предупредил\w*", re.I
)


# These constructions carry both an interaction and its outcome. Use them when
# the general cue matcher found no complete evidence.
SERVICE_OUTCOMES = tuple(re.compile(pattern, re.I) for pattern in (
    r"\bна\s+(?:(?:первом|повторном|личном)\s+)?при[её]ме\b.{0,60}\bпроинформирован\w*\s+не\s+был\w*",
    r"\b(?:прошу|спрашиваю|попросил\w*)\b.{0,180}\b(?:отвеча\w*|написали|сказали)\b"
    r".{0,55}\b(?:опять\s+ждать|ждать\s+опять|снова\s+ждать)",
    r"\bна\s+(?:мои\s+)?(?:скрин\w*|доказательств\w*|подтверждени\w*)\b.{0,100}\bигнор\w*",
    r"\bне\s+могут\s+дождат(?:ься|ь)\s+ответа\s+от\s+банка\b.{0,65}\bне\s+(?:дают|отвечают)",
    r"\bнаписал\w*\s+на\s+почту\b.{0,150}\b(?:банк\s+)?(?:мне\s+)?не\s+отвеча\w*",
    r"\bто\s+(?:ему\s+)?нужн\w*\b.{0,150}\bто\s+(?:нужн\w*|требу\w*|реквизит\w*)\b"
    r".{0,180}\b\d+\s+месяц\w*\s+перепис\w*",
))
CHAT_CONTEXT = re.compile(r"\bчат\w*\b[^.!?\n]{0,80}\b(?:пиш\w*|сообщени\w*)\b", re.I)
DELAYED_RESPONSE = re.compile(r"^ответ\s+приходит\s+через\s+\d+\s+час\w*\b", re.I)


# Keep the actor or channel and the failed outcome together. Bounded distances
# prevent an interaction from being attached to a distant episode in the review.
ANAPHORIC_HELP = re.compile(r"^(?:но\s+)?помощь\s+от\s+(?:не[её]|него|них)\b", re.I)
NAMED_HELP_REFUSAL = re.compile(
    r"\bзаинтересованности\s+в\s+помощи\s+от\s+(?:менеджера|сотрудника|руководителя)\b"
    r"[^.!?\n]{0,80}?\bбыло ноль\b", re.I
)
SERVICE_EPISODES = tuple(re.compile(pattern, re.I | re.S) for pattern in (
    r"\b(?:мне\s+)?прид[её]т\s+уведомление\b.{0,100}?\bникакого уведомления не было\b",
    r"\b(?:должен был перезвонить|ждал[аи]? звонка|должны позвонить)\b"
    r".{0,110}?\b(?:никто не звонит, не пишет|его не поступало|звонка не было)\b",
    r"\bнабра\w*\s+на горячую линию\b.{0,280}?\bлиния не работает и перезвоните позже\b",
    r"\bоператоры\b.{0,90}?\bобновить приложение\b.{0,100}?\bтак и не ответили\b[^.!?\n]*",
    r"\b(?:спроси\w*|написа\w*)\s+в чате\b.{0,100}?\b(?:робот|бот)\b.{0,45}?\bответа не было\b",
))


def contextual_quote(text, bounds, left, right, quote):
    if ANAPHORIC_HELP.search(quote):
        explicit = NAMED_HELP_REFUSAL.search(text)
        if explicit and not PLATFORM.search(explicit.group()):
            return explicit.group()
    for pattern in SERVICE_EPISODES:
        for episode in pattern.finditer(text):
            if episode.start() >= right or episode.end() <= left:
                continue
            start = episode.start()
            for a, b in bounds:
                if a <= start < b:
                    start = a
                    break
            context = text[start:episode.end()]
            if not PLATFORM.search(context):
                return context
    for previous, current in zip(bounds, bounds[1:]):
        if not current[0] == left:
            continue
        prior = text[previous[0]:previous[1]]
        if DELAYED_RESPONSE.search(quote) and CHAT_CONTEXT.search(prior):
            return text[previous[0]:right]
        if re.search(r"по адресу[^!?\n]+\bд$", prior, re.I) and re.match(r"\d+[а-я]?,", quote, re.I):
            return text[previous[0]:right]
    return quote


def service_quote(text, candidates):
    """Select a supported non-template quote by cue proximity, with deterministic ties."""
    bounds = spans(text)
    found = []
    fallback = []
    for i, (start, end) in enumerate(bounds):
        if PLATFORM.search(text[start:end]):
            continue
        for size in (1, 2, 3):
            if i + size > len(bounds):
                continue
            right = bounds[i + size - 1][1]
            quote = text[start:right]
            if PLATFORM.search(quote):
                continue
            normalized = " ".join(quote.split())
            if any(pattern.search(normalized) for pattern in SERVICE_OUTCOMES):
                fallback.append((0, start, right, quote))
            failure = len(list(SERVICE_FAILURE.finditer(quote)))
            has_contact = bool(CONTACT.search(quote) or re.search(r"горяч\w* лини|звон|дозвон|очеред|кассир|робот|бот|претензи|ответ|отделени", quote, re.I))
            if failure and has_contact:
                found.append((2 * failure, start, right, quote))
            if REPAIR_PROMISE.search(quote) and LOAN_NOT_CORRECTED.search(quote):
                found.append((2, start, right, quote))
    found.extend((3, w["start"], w["end"], w["quote"]) for w in candidates if not PLATFORM.search(w["quote"]))
    if not (found or fallback):
        return None
    _, left, right, quote = min(found or fallback, key=lambda w: (-w[0], w[2] - w[1], w[1]))
    return contextual_quote(text, bounds, left, right, quote)


def service_rules(text, pairs, polarity):
    candidates = list(proposals(text))
    pair = pairs.get(109)
    if not pair or pair["sentiment"] != "negative":
        for window in candidates:
            label = polarity.get(window["anchor"])
            disputed = window.get("disputed_reason") or window.get("cue") in ("call_quest", "unwanted_premium")
            if label == "negative" or (label == "neutral" and disputed):
                pairs.pop(100, None)
                pairs[109] = dict(topic_id=109, sentiment="negative", quote=window["quote"])
                return
        return
    if PLATFORM.search(pair["quote"]):
        quote = service_quote(text, candidates)
        if quote is None:
            del pairs[109]
            return
        pair["quote"] = quote
    if not candidates:
        if PRAISE.search(pair["quote"]) and CONFIRMATION.search(text):
            pair["sentiment"] = "positive"
        elif REPAIR_PROMISE.search(pair["quote"]) and LOAN_NOT_CORRECTED.search(pair["quote"]):
            del pairs[109]
