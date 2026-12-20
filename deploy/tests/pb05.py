"""Replay the exact fixed labels in chapter 6, without writing to the live database."""
from fastapi.testclient import TestClient

from app.site import panel
from tests.test_api import session_headers
from e2e import browser, isolated_site


def seed(c,key,day,second):
    first='Перевод прошёл быстро.'
    parts=[(first,'101','positive')]
    if second:
        parts.append((second[0],second[1],'negative'))
    review=dict(review_id=key, text=' '.join(x[0] for x in parts),published_at=f'2026-12-{day:02d}')
    c.post('/api/v1/reviews',json=review).raise_for_status()
    path='/api/v1/jobs/'+key
    frags,links=[],[]
    for i,(text,topic,tone) in enumerate(parts):
        start=review['text'].index(text)
        fid=f'{key}-{i}'
        frags.append(dict(fragment_id=fid,review_id=key,text=text,start=start,end=start+len(text),sentiment=tone))
        links.append(dict(fragment_id=fid,topic_id=topic,complaint_id=None))
    c.put(path+'/fragments',json=frags).raise_for_status()
    c.put(path+'/assignments',json=links).raise_for_status()


with isolated_site() as (store, _, _):
    with TestClient(panel(store)) as c:
        c.headers.update(session_headers(c, "cx_analyst"))
        seed(c,'a1',9,None)
        seed(c,'a2',10,('Банкомат не выдал наличные.','104'))
        seed(c,'b1',11,None)
        seed(c,'b2',12,('Комиссию за перевод списали дважды.','101'))
    browser("pb05")
