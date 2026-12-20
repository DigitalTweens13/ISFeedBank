"""One-way local transfer. Read a frozen, completed SQLite dataset and emit data only."""
import gzip
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from uuid import UUID

from review_api.privacy import mask_contacts
from review_api import routing


FORMAT = 'isfeedbank-private-1'
# Fixed projection. Never read credentials, raw pages, failed jobs, or request logs.
TABLES = {
    'reviews': '''SELECT r.review_id,r.published_date,r.payload,l.payload
                  FROM reviews r JOIN labeling_outbox l USING(review_id)''',
    'fragments': 'SELECT fragment_id,review_id,sentiment,payload FROM fragments',
    'links': 'SELECT fragment_id,topic_id,complaint_id FROM fragment_topic',
    'pairs': 'SELECT review_id,topic_id,sentiment,routing_reason FROM review_topic',
    'cases': '''SELECT case_id,review_id,topic_id,direction,status,created_at,target_owner_id,
                   reaction_hours,owner_id,due_at,first_reaction_at,escalated_at,closed_at,version FROM feedback_case''',
    'history': 'SELECT case_id,version,at,from_status,to_status,author_id,reason FROM case_history',
}
COPY = {
    'reviews': 'incoming',
    'fragments': 'panel.fragments(fragment_id,review_id,sentiment,payload)',
    'links': 'panel.fragment_topic(fragment_id,topic_id,complaint_id)',
    'pairs': 'public.review_topic(review_id,topic_id,sentiment,routing_reason)',
    'cases': '''public.feedback_case(case_id,review_id,topic_id,direction_id,status,created_at,target_owner_id,
                   reaction_hours,owner_id,due_at,first_reaction_at,escalated_at,closed_at,version,assigned_at)''',
    'history': 'public.case_status_history(case_id,version,at,from_status,to_status,author_id,reason)',
}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def export(source, output):
    if output.exists():
        raise FileExistsError(output)
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        counts = {k:db.execute('SELECT count(*) FROM ('+q+')').fetchone()[0] for k,q in TABLES.items()}
        if (not counts['reviews'] or counts['reviews'] != db.execute('SELECT count(*) FROM reviews').fetchone()[0]
            or db.execute("SELECT 1 FROM reviews WHERE status!='completed' OR annotated!=1 LIMIT 1").fetchone()
            or db.execute("SELECT 1 FROM labeling_outbox WHERE sent=0 LIMIT 1").fetchone()
            or db.execute("SELECT 1 FROM case_outbox WHERE sent=0 OR suppressed=1 LIMIT 1").fetchone()
            or db.execute("SELECT 1 FROM feedback_case WHERE owner_id IS NULL LIMIT 1").fetchone()):
            raise ValueError('Нужен завершённый архив с назначенными обращениями')
        if dict(db.execute('SELECT topic_id,direction FROM topic WHERE auto_create_case=1')) != routing.DEFAULTS:
            raise ValueError('Ожидались исходные направления учебного стенда')
        actors={'demo-'+d for d in routing.DEFAULTS.values()} | {'Система'}
        if any(o not in actors for (o,) in db.execute('SELECT owner_id FROM product_owner')):
            raise ValueError('Экспорт поддерживает только учебные профили')
        with output.open('xb') as raw:
            os.fchmod(raw.fileno(),0o600)
            with gzip.open(raw,'wt',encoding='utf-8',compresslevel=3) as out:
                print(encode([FORMAT,counts]),file=out)
                for table, query in TABLES.items():
                    for row in db.execute(query):
                        if table=='reviews':
                            key,day,raw_review,raw_event=row
                            UUID(key)
                            event=json.loads(raw_event)
                            review=json.loads(raw_review)
                            text=mask_contacts(review['text'])
                            if event['text']!=review['text'] or event['review_id']!=key:
                                raise ValueError('Содержимое задания отличается от отзыва')
                            event={k:event[k] for k in ('review_id','published_at','rating','source')}
                            event['text']=text
                            review={k:event[k] for k in ('review_id','published_at','rating','text')}
                            row=(key,day,encode(review),json.dumps(event,ensure_ascii=False,sort_keys=True))
                        elif table=='fragments':
                            # Retain exact Unicode offsets. Recreate quotes from the transferred review.
                            f=json.loads(row[-1])
                            row=(*row[:3],f['start'],f['end'])
                        elif table=='history':
                            if row[5] not in actors:
                                raise ValueError('Обнаружена неучебная учётная запись')
                            row=(*row[:3],row[3] or row[4],row[4],row[5],
                                 row[6] if row[5]=='Система' else None)
                        print(encode(row),file=out)
        print(counts)


def restore(stream):
    from review_api.postgres import PostgresStore
    if os.environ.get('SHARED_DEMO') == '1':
        raise ValueError('Нельзя загружать архив на общий учебный стенд')
    with gzip.open(stream,'rt',encoding='utf-8') as inp:
        version,counts=json.loads(next(inp))
        if version!=FORMAT or set(counts)!=set(TABLES) or not counts['reviews']:
            raise ValueError('Неверный формат архива')
        store=PostgresStore(os.environ['DATABASE_URL'])
        load_archive(store,inp,counts)


def load_archive(store,inp,counts):
    with store.transaction(write=True) as db:
        if db.execute("SELECT 1 FROM dataset WHERE purpose='demo'").fetchone():
            raise ValueError('Запрещено переносить архив на учебный стенд')
        if db.execute('SELECT 1 FROM public.review LIMIT 1').fetchone():
            raise ValueError('База уже содержит отзывы. Для переноса используйте новый том.')
        db.execute("INSERT INTO dataset(purpose) VALUES ('archive')")
        db.execute('CREATE TEMP TABLE incoming(id text,day text,payload text,event text) ON COMMIT DROP')
        texts={}
        for name,target in COPY.items():
            with db.conn.cursor().copy('COPY '+target+' FROM STDIN') as cp:
                for _ in range(counts[name]):
                    row=json.loads(next(inp))
                    if name=='reviews':
                        texts[row[0]]=json.loads(row[2])['text']
                    elif name=='fragments':
                        fid,rid,tone,start,end=row
                        if not 0<=start<end<=len(texts[rid]):
                            raise ValueError('Фрагмент за пределами отзыва')
                        row=(fid,rid,tone,encode(dict(fragment_id=fid,review_id=rid,sentiment=tone,
                            start=start,end=end,text=texts[rid][start:end])))
                    elif name=='cases':
                        row.append(row[5])
                    cp.write_row(row)
            if name=='reviews':
                db.execute("""INSERT INTO public.review(review_id,source,external_id,text,rating,published_at,received_at)
                    SELECT id::uuid,e->>'source',id,e->>'text',(e->>'rating')::int,
                    (e->>'published_at')::timestamptz,now() FROM (SELECT id,event::jsonb AS e FROM incoming) src""")
                db.execute("""INSERT INTO panel.reviews(review_id,uid,published_date,payload,status,annotated)
                    SELECT id,id::uuid,day,payload,'completed',1 FROM incoming""")
                db.execute("INSERT INTO panel.labeling_outbox SELECT id,event,1 FROM incoming")
        if inp.read(1):
            raise ValueError('Лишние данные в архиве')
        db.execute("""INSERT INTO panel.case_outbox(case_id,review_id,topic_id,occurred_at,sent)
                      SELECT case_id,review_id,topic_id,created_at,1 FROM panel.feedback_case""")
        db.execute("""UPDATE public.feedback_case c SET assigned_at=h.at FROM public.case_status_history h
                      WHERE h.case_id=c.case_id AND h.version=2""")
        if db.execute("""SELECT 1 FROM panel.review_topic t LEFT JOIN panel.feedback_case c USING(review_id,topic_id)
                       WHERE (t.routing_reason='registered') IS DISTINCT FROM (c.case_id IS NOT NULL)
                       AND t.sentiment='negative' LIMIT 1""").fetchone():
            raise ValueError('Расхождение обращений с маршрутами')
        for name,table in [('reviews','review'),('pairs','review_topic'),('cases','feedback_case'),
                           ('history','case_status_history'),('links','panel.fragment_topic'),('fragments','panel.fragments')]:
            if db.execute('SELECT count(*) FROM '+table).fetchone()[0]!=counts[name]:
                raise ValueError('Расхождение числа строк '+name)
    print(counts)


if __name__=='__main__':
    if sys.argv[1:]==['restore']:
        restore(sys.stdin.buffer)
    elif len(sys.argv)==4 and sys.argv[1]=='export':
        export(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        sys.exit('export SOURCE.sqlite FILE.jsonl.gz | restore < FILE.jsonl.gz')
