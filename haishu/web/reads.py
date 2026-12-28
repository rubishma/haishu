"""Small read-only HTTP pool for one local app process. Never cache identities."""
from contextlib import contextmanager
from queue import Empty, LifoQueue
from threading import BoundedSemaphore

import psycopg
from psycopg.pq import TransactionStatus

from .db import connect

LIMIT=4
_slots=BoundedSemaphore(LIMIT)
_idle=LifoQueue(LIMIT)


def close():
    while True:
        try:
            _idle.get_nowait().close()
        except Empty:
            return


@contextmanager
def reader():
    if not _slots.acquire(timeout=5):
        raise psycopg.OperationalError('read capacity exhausted')
    try:
        try:
            conn=_idle.get_nowait()
        except Empty:
            conn=None
        for attempt in range(2):
            reused=conn is not None
            if not reused:
                conn=connect()
                conn.prepare_threshold=None
            started=False
            try:
                with conn.transaction():
                    conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                    started=True
                    yield conn
                return
            except psycopg.OperationalError:
                # A restarted database can invalidate idle sockets. Only
                # replace one before handing the transaction to the route.
                conn.close()
                if started or not reused or attempt:
                    raise
            finally:
                if not conn.closed and conn.info.transaction_status==TransactionStatus.IDLE:
                    _idle.put_nowait(conn)
                else:
                    conn.close()
                conn=None
    finally:
        _slots.release()
