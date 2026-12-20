import html
import json
import pytest
from prepare_banki import batch


def page(n, **overrides):
    record = dict(company={'code':'gazprombank'}, id=101, grade=4, isCountable=True,
                  dateCreate='2026-12-03 14:25:00',
                  text='<p>Выдали карту</p><p>Почта user@example.org</p>',
                  agentAnswerText='Bank answer', author='Private name')
    return html.escape(json.dumps({'responses':{'page':n, 'data':[dict(record, **overrides)]}}))


def test_import_matches_page_deduplicates_and_excludes_reply_and_contacts():
    data = batch([page(1),page(2),page(3,id=202,grade=0),page(4,id=303,isCountable=False)],lambda _:[])
    assert data == {'reviews':[dict(source='banki_ru',external_id='banki-gpb-101',rating=4,
                                    published_at='2026-12-03T14:25:00+03:00',
                                    text='Выдали карту Почта ███')]}


def test_wrong_bank_repeated_page_or_different_text_is_not_accepted():
    for pages in ([page(1,company={'code':'other'})],[page(1),page(1)],[page(1),page(2,text='Другой текст')]):
        with pytest.raises(ValueError):
            batch(pages,lambda _:[])
