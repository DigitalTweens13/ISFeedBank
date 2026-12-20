"""Prepare a local W02 file from public, rated GPB posts. No publisher profiles or replies."""
from datetime import datetime
import html
import json
from pathlib import Path
import re
import time
import inspect
from functools import lru_cache
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from prepare_sravni import scrub

URL = 'https://www.banki.ru/services/responses/bank/gazprombank/'
MOSCOW = ZoneInfo('Europe/Moscow')


def extract(page_text, number):
    # The public list contains both the author's post and the bank's reply.
    _, marker, raw = html.unescape(page_text).partition('"responses":')
    if not marker:
        raise ValueError('На странице нет списка отзывов')
    page, _ = json.JSONDecoder().raw_decode(raw.lstrip())
    if page['page'] != number or not page['data']:
        raise ValueError('Неверная или пустая страница')
    for post in page['data']:
        if post['company']['code'] != 'gazprombank':
            raise ValueError('Несовпадение банка')
        if post['isCountable'] is not True or type(post['grade']) is not int or not 1 <= post['grade'] <= 5:
            continue
        if type(post['id']) is not int:
            raise ValueError('Неверный ID отзыва')
        published = datetime.fromisoformat(post['dateCreate'])
        if published.tzinfo is None:
            published = published.replace(tzinfo=MOSCOW)
        text = re.sub(r'</?p\b[^>]*>|<br\s*/?>', ' ', post['text'], flags=re.I)
        yield dict(source='banki_ru', external_id='banki-gpb-'+str(post['id']),
                   text=' '.join(html.unescape(text).split()), rating=post['grade'],
                   published_at=published.astimezone(MOSCOW).isoformat())


def batch(pages, people):
    rows = {}
    for number, page in enumerate(pages, 1):
        for row in extract(page, number):
            key = row['external_id']
            row['text'] = scrub(row['text'], people)
            if not 5 <= len(row['text']) <= 20000:
                raise ValueError('Длина отзыва не соответствует контракту W02')
            if key in rows and row != rows[key]:
                raise ValueError('Содержание отзыва изменилось между страницами')
            rows[key] = row
    if not rows:
        raise ValueError('Нет подходящих отзывов')
    return {'reviews': list(rows.values())}


def public_pages(count):
    for number in range(1, count+1):
        if number > 1:
            time.sleep(1)
        with urlopen(URL if number == 1 else f'{URL}?page={number}', timeout=25) as response:
            yield response.read().decode('utf-8')


def person_detector():
    from natasha import Doc, Segmenter, NewsEmbedding, NewsNERTagger
    segmenter, tagger = Segmenter(), NewsNERTagger(NewsEmbedding())

    # Supplement the entity recogniser with high-confidence Russian personal names.
    from pymorphy2 import MorphAnalyzer
    import pymorphy2_dicts_ru
    if not hasattr(inspect, 'getargspec'):
        inspect.getargspec = lambda fn: inspect.getfullargspec(fn)[:4]
    morph = MorphAnalyzer(path=pymorphy2_dicts_ru.get_path())

    @lru_cache(maxsize=4096)
    def personal(word):
        return any(form.is_known and {'Name', 'Surn', 'Patr'} & form.tag.grammemes
                   and form.score >= .05 for form in morph.parse(word))

    def people(text):
        doc = Doc(text)
        doc.segment(segmenter)
        doc.tag_ner(tagger)
        spans = [(s.start, s.stop) for s in doc.spans if s.type == 'PER']
        spans.extend(m.span() for m in re.finditer(r'\b[А-ЯЁ][а-яё]{2,}\b', text) if personal(m[0]))
        return spans

    return people


def save(pages, target):
    result = batch(pages, person_detector())
    with target.open('x', encoding='utf-8') as out:
        json.dump(result, out, ensure_ascii=False)
    print('Проверено отзывов', len(result['reviews']))


if __name__ == '__main__':
    import os
    os.umask(0o077)
    save(public_pages(12), Path('.run') / datetime.now().strftime('banki-%Y%m%d-%H%M%S.json'))

