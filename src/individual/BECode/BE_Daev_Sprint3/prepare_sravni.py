"""Make a local W02 file from the published GPB export. Input and output never go in web/public."""
import csv
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from review_api.privacy import mask_contacts

SOURCE_SHA256 = "0edb2f268305988056f458bee30af9255a7fb3896db3617bf0572b5da491d0d3"
# Mask references, partial phone/card numbers, handles, and street addresses before ML.
EXTRA = re.compile(
    r"\b(?:Ал[её]н[аыуе]|[а-яё]+(?:овна|евна|ович|евич)|Хачатуряна|Монастырской|Циолковского)\b"
    r"|(?:\d[ \t\u00a0()\-]*){6,}\d"
    r"|https?://\S+|www\.\S+|@[\w.-]+|(?:№|\bномер(?:ом)?\s+)[ \t]*[\w/.-]*\d[\w/.-]*"
    r"|(?<!\d)(?:\d[ \t-]?){5,}\d|(?:[*хx•]{2,}|\bкарта\s+)[ ]*\d{3,4}"
    r"|\b(?:ул(?:ица|ице|ицы|\.)|проспект[ае]?|пр-т|переул(?:ке|ок)|шоссе|набережн(?:ая|ой)|адрес[у]?:)\s+[^\n;!?]{1,65}"
    r"|\b[А-ЯЁ][а-яё-]+\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.", re.IGNORECASE)
URL = re.compile(r'https://www\.sravni\.ru/bank/gazprombank/otzyvy/(\d+)/?')

def scrub(text, people):
    # Detect spans on original offsets before rewriting anything.
    chars=list(text)
    for begin,end in people(text):
        chars[begin:end]=['█']*(end-begin)
    value=EXTRA.sub('███',mask_contacts(''.join(chars)))
    return re.sub('█+', '███', value).strip()

def prepare(rows,people):
    ids=set()
    for item in rows:
        url=URL.fullmatch(item['url'])
        if not url or item['source']!='sravni_ru' or item['bank_name']!='Газпромбанк':
            raise ValueError('Неожиданный источник')
        if item['review_status']!='rateApproved' or item['rating'] not in '1 2 3 4 5'.split():
            continue
        key='sravni-gpb-'+url.group(1)
        if key in ids:
            raise ValueError('Повтор идентификатора')
        ids.add(key)
        day=date.fromisoformat(item['date_review'])
        # Source has date precision only. W02 requires a timestamp with offset.
        yield dict(external_id=key,source='sravni_ru',rating=int(item['rating']),
                   text=scrub(item['review_text'],people),published_at=f'{day}T00:00:00+03:00')

def main():
    from natasha import Doc, Segmenter, NewsEmbedding, NewsNERTagger
    segmenter,tagger=Segmenter(),NewsNERTagger(NewsEmbedding())
    def people(text):
        d=Doc(text)
        d.segment(segmenter)
        d.tag_ner(tagger)
        return [(s.start,s.stop) for s in d.spans if s.type=='PER']
    source=Path('.run/sravni-source.csv')
    if hashlib.sha256(source.read_bytes()).hexdigest()!=SOURCE_SHA256:
        raise ValueError('Изменилась версия выгрузки')
    with source.open(encoding='utf-8-sig',newline='') as stream:
        rows=list(prepare(csv.DictReader(stream),people))
    if len(rows)!=281 or len({r['text'] for r in rows})!=281:
        raise ValueError('Проверьте количество отзывов и дубли')
    Path('.run/sravni.json').write_text(json.dumps({'reviews':rows},ensure_ascii=False),encoding='utf-8')
    print(len(rows),'reviews, masked:',sum('█' in r['text'] for r in rows))

if __name__=='__main__':
    main()
