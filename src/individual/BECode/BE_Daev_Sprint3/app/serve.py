"""One local API process. The ML consumer is a separate Compose service."""
import hashlib
import json
import logging
import os
from app.assets import WEB_DIST
from threading import Event, Thread
from uuid import UUID

import uvicorn
from review_api.store import default_store
from review_api.outbox import LabelingInput, enqueue
from app.pipeline import pipeline
from app.site import panel
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort


def seed_example(store):
    # Use exactly the IDs produced by web/src/batch.ts on a manual upload.
    example = WEB_DIST / 'example.json'
    for entry in json.loads(example.read_text())['reviews']:
        data = ['ISFeedBank', entry['source'], entry.pop('external_id')]
        raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        key = bytearray(hashlib.sha256(raw).digest()[:16])
        key[6] = key[6] & 15 | 128
        key[8] = key[8] & 63 | 128
        enqueue(store, LabelingInput(review_id=UUID(bytes=bytes(key)), **entry))


def prepare_dataset(store, initial, shared):
    if shared and initial != 'example':
        raise RuntimeError('Для общего показа разрешены только учебные данные')
    if initial != 'example':
        return
    with store.transaction(write=True) as db:
        tag = db.execute('SELECT purpose FROM dataset').fetchone()
        if tag is None and not db.execute('SELECT 1 FROM public.review LIMIT 1').fetchone():
            db.execute("INSERT INTO dataset(purpose) VALUES ('demo')")
        elif not tag or tag[0] != 'demo':
            if shared:
                raise RuntimeError('Нельзя показать частную или неизвестную базу')
            return
    # Stable IDs make a partial first load resumable, without overwriting case history.
    seed_example(store)


def main():
    logging.basicConfig()
    store = default_store()
    initial = os.environ.get('INITIAL_DATA', 'empty')
    if initial not in ('example', 'empty'):
        raise ValueError('INITIAL_DATA must be example or empty')
    prepare_dataset(store, initial, os.environ.get('SHARED_DEMO')=='1')

    api = panel(store)
    stop = Event()
    def deadlines():
        while not stop.is_set():
            try:
                monitor(store, RecordingNotifyPort())
            except Exception as exc:
                logging.error('Ошибка проверки сроков (%s)', type(exc).__name__)
            stop.wait(5)
    tasks = [Thread(target=pipeline,args=(store,stop),daemon=True),
             Thread(target=deadlines,daemon=True)]

    @api.get('/health', include_in_schema=False)
    def health():
        from fastapi import HTTPException
        if not all(task.is_alive() for task in tasks):
            raise HTTPException(503)
        with store.transaction() as db:
            db.execute('SELECT 1')
        return {'status': 'ok'}

    for task in tasks:
        task.start()
    try:
        uvicorn.run(api,host='0.0.0.0',port=4180,access_log=False)
    finally:
        stop.set()
        for task in tasks:
            task.join(6)


if __name__ == '__main__':
    main()
