"""Run browser changes against a disposable API, storage and AMQP node."""
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, ExitStack
from pathlib import Path

import uvicorn

from app.site import panel
from app.pipeline import pipeline
from review_api.store import Store


@contextmanager
def process(args, log, env):
    with log.open('w') as stream:
        child = subprocess.Popen(args, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            yield child
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(12)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def isolated_site(store=None):
    out = Path(tempfile.mkdtemp(prefix='e2e-',dir='.run')).resolve()
    print('Результаты',out,flush=True)
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        origin = f'http://127.0.0.1:{sock.getsockname()[1]}'
        assert sock.getsockname()[1] != 4180
        nonce = secrets.token_hex(16)
        os.environ.update(ISFEED_TEST_ORIGIN=origin,ISFEED_TEST_NONCE=nonce,
                          ISFEED_TEST_RESULTS=str(out),ISFEED_API=origin+'/api/v1',
                          ISFEED_DB=str(Path(tmp)/'demo.sqlite'))
        if store is None:
            store = Store(os.environ['ISFEED_DB'])
        app=panel(store)

        @app.get('/__test_instance', include_in_schema=False)
        def identity():
            return nonce

        server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            if not server.started:
                raise RuntimeError('Тестовый API не запустился')
            yield store,out,Path(tmp)
        finally:
            server.should_exit=True
            thread.join(5)


def browser(script):
    subprocess.run(['node',f'tests/{script}.cjs'], check=True, timeout=220)


@contextmanager
def real_worker(store,out,tmp):
    with ExitStack() as stack:
        if os.getenv("ISFEED_TEST_DOCKER") == "1":
            name = "isfeed-e2e-" + secrets.token_hex(8)
            user, password = "test", secrets.token_hex(18)
            os.environ.update(RABBITMQ_HOST="127.0.0.1", RABBITMQ_USER=user,
                              RABBITMQ_PASSWORD=password, RABBITMQ_VHOST=name)
            subprocess.run(["docker", "run", "--rm", "-d", "--name", name,
                            "-p", "127.0.0.1::5672", "-e", "RABBITMQ_DEFAULT_USER=" + user,
                            "-e", "RABBITMQ_DEFAULT_PASS=" + password,
                            "-e", "RABBITMQ_DEFAULT_VHOST=" + name, "rabbitmq:4-alpine"], check=True)
            stack.callback(subprocess.run, ["docker", "stop", name], check=True)
            port_line = subprocess.check_output(["docker", "port", name, "5672/tcp"], text=True)
            os.environ["RABBITMQ_PORT"] = port_line.strip().split(":")[-1]
            for _ in range(60):
                if "Server startup complete" in subprocess.check_output(["docker", "logs", name], text=True):
                    break
                time.sleep(1)
            else:
                raise TimeoutError("Тестовый контейнер RabbitMQ не запустился")
        else:
            local_broker(stack, out, tmp)
        worker=stack.enter_context(process([sys.executable,'-m','ml_worker'],out/'worker.log',os.environ))
        stop=threading.Event()
        dispatch=threading.Thread(target=pipeline,args=(store,stop),daemon=True)
        dispatch.start()
        try:
            yield
            assert worker.poll() is None and dispatch.is_alive()
        finally:
            stop.set()
            dispatch.join(8)


def local_broker(stack, out, tmp):
    # Unique node name, data, port, cookie and vhost credentials for this process.
    state=tmp/'rabbit'
    state.mkdir()
    amqp,dist=port(),port()
    while dist==amqp:
        dist=port()
    user='test'
    password=secrets.token_hex(18)
    os.environ.update(RABBITMQ_HOST='127.0.0.1',RABBITMQ_PORT=str(amqp),
                      RABBITMQ_USER=user,RABBITMQ_PASSWORD=password,RABBITMQ_VHOST='/')
    conf=state/'rabbitmq.conf'
    conf.write_text(f'listeners.tcp.1 = 127.0.0.1:{amqp}\ndistribution.listener.interface = 127.0.0.1\n'
                    f'default_user = {user}\ndefault_pass = {password}\n')
    env=dict(os.environ, HOME=str(state),ERL_EPMD_ADDRESS='127.0.0.1',ERL_EPMD_PORT='14369',
             RABBITMQ_NODENAME=f'isit_test_{os.getpid()}@localhost',
             RABBITMQ_BASE=str(state),RABBITMQ_MNESIA_BASE=str(state/'data'),
             RABBITMQ_LOG_BASE=str(state/'log'),RABBITMQ_PID_FILE=str(state/'node.pid'),
             RABBITMQ_NODE_IP_ADDRESS='127.0.0.1',RABBITMQ_NODE_PORT=str(amqp),
             RABBITMQ_DIST_PORT=str(dist),RABBITMQ_CONFIG_FILE=str(conf),
             RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS='+S 2:2 -kernel inet_dist_use_interface {127,0,0,1}')
    broker=stack.enter_context(process(['.runtime/rabbit/sbin/rabbitmq-server'],out/'broker.log',env))
    for _ in range(120):
        if broker.poll() is not None:
            raise RuntimeError('RabbitMQ завершился. Проверьте broker.log')
        if 'Server startup complete' in ''.join(f.read_text(errors='replace') for f in (state/'log').glob('*.log')):
            break
        time.sleep(.5)
    else:
        raise TimeoutError('Тестовый RabbitMQ не запустился')



def main():
    with isolated_site() as (store,out,tmp):
        with real_worker(store,out,tmp):
            browser('import')
            browser('lifecycle')
            browser('continuity')
            browser('periods')
            browser('offline')
            browser('regression')
        with store.transaction() as db:
            stats=dict(db.execute("SELECT status,count(*) FROM feedback_case GROUP BY status"))
        (out/'final.json').write_text(json.dumps(stats))
        print('OK · проверка закончена, основная БД и checks не использованы')


if __name__=='__main__':
    main()
