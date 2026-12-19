"""Resolve account and deposit outcomes using nearby evidence (topic 106)."""

import re

from review_annotation import spans

ACCOUNT = r"\b(?:сч[её]т\w*|вклад\w*|ставк\w*|процент\w*|остат[ок]\w*)\b"
SYMPTOM = r"(?:заблокир\w*|замороз\w*|удерж\w*|заниз\w*|сниз\w*|не\s+(?:начисл|верну|выплат|закры|закрыт|получ|отда)\w*)"
RULE = {
    106: re.compile(f"(?:{ACCOUNT}[^.!?;]{{0,60}}{SYMPTOM}|{SYMPTOM}[^.!?;]{{0,60}}{ACCOUNT})", re.I),
}

SALARY = re.compile(r"\b(?:зарплат\w*|заработн\w*\s+плат\w*|зп)\b", re.I)
DEDUCTION = re.compile(r"удерж\w*|вычет\w*|арест\w*|взыскан\w*|списа\w*|снима\w*|50\s*(?:%|процент)", re.I)
UNAVAILABLE = re.compile(
    r"не\s+(?:вернул\w*|возвраща\w*|отда[её]т|увидишь)|"
    r"(?:сч[её]т|баланс)\s+уходит\s+в\s+минус|"
    r"(?:заблокир\w*|замороз\w*)\s+всю\s+сумму|"
    r"без\s+средств|(?:деньги|остаток|средства)\s+недоступн\w*", re.I
)


def salary_cue(text, window):
    """Require payroll and deduction in local context of a negative outcome."""
    context = text[max(0, window["start"] - 400):window["end"] + 400]
    if SALARY.search(context) and DEDUCTION.search(context):
        return UNAVAILABLE.search(window["quote"])


def adjacent_salary_windows(windows, text):
    """Emit contiguous evidence when the expected remainder precedes a failed adjustment."""
    expected = re.compile(r"должн|положен|обязан", re.I)
    remainder = re.compile(r"оста(?:в|т)|свободн\w* доступ", re.I)
    account = re.compile(r"\b(?:сч[еёë]т|баланс)", re.I)
    adjustment = re.compile(r"\bне(?:т)?\s+(?:был\w*\s+)?(?:с|от)?кор{1,2}ект\w*", re.I)
    ordered = sorted(windows, key=lambda w: w["start"])
    for left, right in zip(ordered, ordered[1:]):
        if re.search(r"\w", text[left["end"]:right["start"]]):
            continue
        a, b = left["quote"], right["quote"]
        if not (expected.search(a) and remainder.search(a) and DEDUCTION.search(a)
                and SALARY.search(text[max(0, left["start"] - 400):left["end"]])
                and account.search(b) and adjustment.search(b) and right["sentiment"] == "negative"):
            continue
        yield {**right, "start": left["start"], "quote": text[left["start"]:right["end"]],
               "windows": [[left["start"], left["end"]], [right["start"], right["end"]]]}


RATE = re.compile(r"\bставк\w*", re.I)
PRODUCT = re.compile(r"\b(?:сч[еёë]т\w*|вклад\w*|депозит\w*)", re.I)
CONTRAST = re.compile(r"\bне\s+(\d+(?:[.,]\d+)?)\s*%,?\s*(?:а|вместо)\s*(\d+(?:[.,]\d+)?)\s*%", re.I)
PROMISE = re.compile(r"обеща|уверя|врал|заявляли", re.I)
CONDITION = re.compile(r"(?:теперь|оказалось|выяснилось).{0,80}(?:надо|нужно|требу).{0,50}(?:положить|внести|пополнить)", re.I)


def proposals(text):
    bounds = [(a, b) for a, b in spans(text) if any(c.isalnum() for c in text[a:b])]
    for i, (start, _) in enumerate(bounds):
        for size in (2, 3):
            block = bounds[i:i + size]
            if len(block) != size:
                continue
            end = block[-1][1]
            quote = text[start:end]
            if not (RATE.search(quote) and PRODUCT.search(quote)):
                continue
            contrast = CONTRAST.search(quote)
            if contrast and float(contrast[1].replace(",", ".")) != float(contrast[2].replace(",", ".")):
                cue = "different_rates"
                position = start + contrast.start()
            else:
                change = CONDITION.search(quote)
                if not (change and PROMISE.search(quote[:change.start()]) and "%" in quote[:change.start()]):
                    continue
                cue = "new_deposit_condition"
                position = start + change.start()
            anchor = next((a,b) for a,b in block if a <= position < b)
            yield dict(start=start, end=end, quote=quote, windows=block, anchor=anchor, cue=cue)


CANCELLATION = re.compile(
    r"(?:постановлен|решени|документ)\w*\s+(?:об?\s+)?(?:отмене|снятии)\s+(?:ограничени|арест)\w*", re.I
)
STILL_BLOCKED = re.compile(
    r"\bарест\w*\s+(?:действует\s+до\s+сих\s+пор|вс[её]\s+ещ[её]\s+действует|"
    r"так\s+и\s+не\s+снят|остал\w*)", re.I
)


def arrest_proposals(text):
    bounds = [(a, b) for a, b in spans(text) if any(c.isalnum() for c in text[a:b])]
    for i, (start, end) in enumerate(bounds):
        if not STILL_BLOCKED.search(text[start:end]):
            continue
        for distance in (1, 2):
            neighbors = (i - distance, i + distance)
            for j in neighbors:
                if not 0 <= j < len(bounds):
                    continue
                a, b = bounds[j]
                if CANCELLATION.search(text[a:b]):
                    block = bounds[min(i, j):max(i, j) + 1]
                    left, right = block[0][0], block[-1][1]
                    yield dict(start=left, end=right, quote=text[left:right], windows=block,
                               anchor=(start, end), cue="arrest_persists_after_cancellation")
                    break
            else:
                continue
            break


SAVINGS_OPENING = re.compile(
    r"\bоткр(?:ы|о)\w*[^.!?;]{0,60}накопительн\w*\s+сч[еёë]т\w*", re.I
)
REQUIRED_SERVICE = re.compile(
    r"\b(?:нужно|необходимо|пришлось|обязательно)\s+(?:было\s+)?"
    r"(?:выбрать|подключить|оформить)\b", re.I
)
PROTECTION = re.compile(r"\b(?:защит\w*|страхов\w*)", re.I)
PRICE = re.compile(r"\bплатн\w*|\d+\s*(?:руб|₽)", re.I)


def protection_proposals(text):
    bounds = [(a, b) for a, b in spans(text) if any(c.isalnum() for c in text[a:b])]
    for i, (start, end) in enumerate(bounds):
        if not SAVINGS_OPENING.search(text[start:end]):
            continue
        for j in range(i + 1, min(i + 4, len(bounds))):
            a, b = bounds[j]
            service = text[a:b]
            if REQUIRED_SERVICE.search(service) and PROTECTION.search(service) and PRICE.search(service):
                yield dict(start=start, end=b, quote=text[start:b], windows=bounds[i:j + 1],
                           anchor=(a, b), cue="paid_protection_required_to_open_savings_account")
                break


ADVERSE = re.compile(
    r"не\s+(?:вернул|возвращ|отда|начисл|выплат|поступ|получил|закрыва|скорректир)\w*|"
    r"заблокир|замороз|арест|навяз|обман|врали|списали|необоснован|"
    r"лишил\w*\s+ставки|не\s+\d+[.,]?\d*\s*%|нужно было выбрать услугу|"
    r"невозможно|так и не", re.I
)
EARLY_CLOSE = re.compile(r"закрыл\w*\s+сч[еёë]т\s+(?:досрочно|раньше срока)", re.I)
COMPLETED = re.compile(r"сч[еёë]т\s+(?:был\s+)?открыт\b", re.I)
RATE_QUERY = re.compile(r"(?:уточни\w*|узна\w*)[^.!?]{0,80}ставк\w*[^.!?]{0,60}вклад", re.I)
THANKS = re.compile(r"благодар|спасибо", re.I)
BETTER = re.compile(r"выгоднее|более выгодн|гораздо выгодн", re.I)
MOVED = re.compile(r"перен[её]с\w*[^.!?]{0,35}деньги|переложил\w*[^.!?]{0,35}деньги", re.I)


def outcome(text, quote):
    if ADVERSE.search(text):
        return None
    if EARLY_CLOSE.search(quote) and THANKS.search(text):
        return "positive", "early_closure"
    if THANKS.search(quote) and BETTER.search(text) and MOVED.search(text):
        return "positive", "better_terms_accepted"
    if COMPLETED.search(quote):
        return "neutral", "completed_opening"
    if RATE_QUERY.search(quote):
        return "neutral", "rate_inquiry"
    return None


ACCOUNT_FAILURE = re.compile(
    r"(?:не уда[её]тся|невозможно|не могу|отказались)\s+(?:открыть|закрыть|пополнить)\s+(?:вклад|сч[еёë]т)|"
    r"(?:заблокир|замороз)\w*\s+(?:всю сумму|сч[еёë]т|вклад)|"
    r"(?:ставк|процент)\w*[^.!?]{0,60}(?:не начисл|заниз)|арест\w*\s+действует", re.I
)


def transferred_sentiment(text, quote):
    if ACCOUNT_FAILURE.search(text):
        return None
    if (re.search(r"(?:буду|собираюсь) закрывать сч[еёë]т", quote, re.I)
            and re.search(r"предполага|вероятно|возможно", quote, re.I)
            and re.search(r"перевести|перевод", text, re.I)
            and re.search(r"заблокир\w* (?:эту )?(?:операцию|перевод)", text, re.I)):
        return "neutral", "blocked_transfer_future_closure"
    if (re.search(r"названива|часто звон|постоянно звон", quote, re.I)
            and re.search(r"перед закрытием вклада", quote, re.I)
            and re.search(r"открыть новый вклад", quote, re.I)):
        return "absent", "sales_calls_before_maturity"
    if (re.search(r"продуктами.{0,80}(?:вклад|счет|счёт)", quote, re.I)
            and re.search(r"(?:уменьш|сниз)\w* (?:кредитный )?лимит карты", quote, re.I)):
        return "absent", "product_list_card_limit"
    return None


CASH_DESK = re.compile(r"кассир|касс[аеуы]", re.I)
BALANCE_CONTRAST = re.compile(
    r"\b(?:денег нет|не могу (?:снять|потратить|получить) деньги)"
    r"[^.!?\n]{0,150}?\b(?:но|хотя)\s+на (?:мо[её]м\s+)?сч[её]т[еу]\b"
    r"[^.!?\n]{0,60}?\b(?:лежат|есть|остались)\s+(?:мои\s+)?(?:деньги|средства)\b", re.I
)


def set_pair(pairs, topic, quote):
    pairs.pop(100, None)
    pairs[topic] = dict(topic_id=topic, sentiment="negative", quote=quote)


def account_rules(text, pairs, windows, polarity):
    if pairs.get(106, {}).get("sentiment") != "negative":
        negative = [w for w in windows if w["sentiment"] == "negative"]
        for accepts in (lambda w: RULE[106].search(w["quote"]), lambda w: salary_cue(text, w)):
            window = next((w for w in negative if accepts(w)), None)
            if window:
                set_pair(pairs, 106, window["quote"])
                break
        else:
            window = next(adjacent_salary_windows(windows, text), None)
            if window:
                set_pair(pairs, 106, window["quote"])
    for retrieve in (proposals, arrest_proposals, protection_proposals):
        if pairs.get(106, {}).get("sentiment") == "negative":
            break
        for window in retrieve(text):
            if polarity.get(window["anchor"]) == "negative":
                set_pair(pairs, 106, window["quote"])
                break

    pair = pairs.get(106)
    if pair and pair["sentiment"] == "negative":
        verdict = outcome(text, pair["quote"]) or transferred_sentiment(text, pair["quote"])
        if verdict:
            label, _ = verdict
            if label == "absent":
                del pairs[106]
            else:
                pair["sentiment"] = label
        elif CASH_DESK.search(pair["quote"]):
            match = BALANCE_CONTRAST.search(text)
            if match and not BALANCE_CONTRAST.search(pair["quote"]):
                pair["quote"] = match.group()
