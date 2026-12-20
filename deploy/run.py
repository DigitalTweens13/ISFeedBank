"""One loopback-only MVP, with one dispatcher and one consumer per queue."""
import logging
import fcntl
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Thread

import pika
import uvicorn

from app.site import panel
from app.pipeline import pipeline
from app.workflow import monitor
from case_processing.memory import RecordingNotifyPort
from review_api.store import default_store

logging.getLogger("pika").setLevel(logging.WARNING)


def start():
    logging.basicConfig()
    lock=Path('.run/instance.lock').open('a')
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        print('Уже запущено. Откройте http://127.0.0.1:4180/panel/')
        return
    # Uvicorn re-raises SIGTERM after shutdown. Allow cleanup to run.
    def terminate(signum,frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,terminate)
    stop = Event()
    children = []
    def launch(args, name):
        with Path('.run',name+'.log').open('a') as log:
            child = subprocess.Popen(args, start_new_session=True, stdout=log, stderr=subprocess.STDOUT)
        children.append(child)
        return child
    try:
        if '--existing-broker' not in sys.argv:
            # A surviving broker may own queues for a different database.
            with socket.socket() as probe:
                probe.settimeout(1)
                if probe.connect_ex(('127.0.0.1',5693)) == 0:
                    raise RuntimeError('Порт 5693 занят. Завершите предыдущий запуск RabbitMQ.')
            launch(['sh','broker.sh'],'rabbit')
        for _ in range(60):
            if children and children[0].poll() is not None:
                raise RuntimeError('Не запустился RabbitMQ. См. .run/rabbit.log')
            try:
                connection = pika.BlockingConnection(pika.ConnectionParameters('127.0.0.1',5693))
                connection.close()
                break
            except pika.exceptions.AMQPConnectionError:
                time.sleep(1)
        else:
            raise TimeoutError('RabbitMQ не отвечает')
        store = default_store()
        server = uvicorn.Server(uvicorn.Config(panel(store), host='127.0.0.1',port=4180,access_log=False))
        def background():
            while not server.started:
                if stop.wait(.1):
                    return
            worker = launch([sys.executable,'-m','ml_worker'],'worker')
            loop = Thread(target=pipeline,args=(store,stop),daemon=True)
            loop.start()
            while not stop.wait(1):
                try:
                    monitor(store, RecordingNotifyPort())
                except Exception as exc:
                    logging.error("Ошибка проверки срока реакции (%s)", type(exc).__name__)
                if worker.poll() is not None or not loop.is_alive() or children[0].poll() is not None:
                    logging.error('Фоновый процесс остановлен. Проверьте .run/*.log')
                    server.should_exit = True
                    break
            stop.set()
            loop.join(4)
        supervisor=Thread(target=background,daemon=True)
        supervisor.start()
        try:
            server.run()
        finally:
            stop.set()
            supervisor.join(6)
    finally:
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        for child in reversed(children):
            if child.poll() is None:
                os.killpg(child.pid,signal.SIGTERM)
                try:
                    child.wait(12)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL)


if __name__ == '__main__':
    start()
