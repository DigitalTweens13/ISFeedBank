from prepare_sravni import prepare
import pytest


def test_import_excludes_rejected_scores_and_personal_fields():
    base=dict(url='https://www.sravni.ru/bank/gazprombank/otzyvy/123/',source='sravni_ru',
              bank_name='Газпромбанк',user_name='username',user_city='city',
              review_status='rateApproved',rating='4',date_review='2024-02-29',
              review_text='Иван помог с картой, почта test@example.org, номер 1234567.')
    rows=list(prepare([base,dict(base,review_status='rateRejected',rating='0')],lambda _: [(0,4)]))
    assert len(rows)==1
    assert rows[0]['published_at']=='2024-02-29T00:00:00+03:00'
    assert set(rows[0])=={'source','rating','text','published_at','external_id'}
    assert rows[0]['rating']==4
    for private in ('Иван','test@example.org','1234567'):
        assert private not in rows[0]['text']
    with pytest.raises(ValueError,match='Повтор'):
        list(prepare([base,base],lambda _: []))
    with pytest.raises(ValueError,match='источник'):
        list(prepare([dict(base,bank_name='другой')],lambda _: []))
