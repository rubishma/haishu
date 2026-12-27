"""Bounded synthetic USD fixture. No service, database or application imports."""
import argparse
import hashlib
import json
import random
from contextlib import ExitStack
from pathlib import Path

HEADERS = {
    'orders': 'shop,order_id,item,sku,qty,cancelled,due_at',
    'parcels': 'warehouse,parcel,carrier,track,shipped_at,remote,proof,service',
    'items': 'shop,order_id,item,warehouse,parcel,units,kind',
    'invoice': 'account,invoice,line,parcel,track,fee,amount,currency,bill_date',
    'controls': 'account,invoice,rows,sum,currency,coverage,issued',
    'rates': 'carrier,service,version,start,stop,currency,base,remote,clause',
}


def _digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(262144), b''):
            h.update(block)
    return h.hexdigest()


def generate(folder: Path, n: int, seed: int) -> dict:
    """Fill an existing empty directory with one complete invoice of n rows.

    One remote fee per four parcels. One random +/- pair per full 100 parcels.
    All second parcels follow the first pass through the orders, crossing chunks.
    No manifest in this directory: callers can upload exactly these six files.
    """
    if type(n) is not int or not 1 <= n <= 1_000_000:
        raise ValueError('invoice row count must be in 1..1000000')
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise ValueError('seed must be a nonnegative signed 64-bit integer')
    if any(folder.iterdir()):
        raise FileExistsError('fixture requires an empty directory')
    remote = n // 5
    parcels = n - remote
    orders = parcels - remote
    pairs = parcels // 100
    cents = 600 * parcels + 200 * remote
    inv = f'SC{n}-{seed}'
    rng = random.Random(seed)
    with ExitStack() as stack:
        out = {}
        for key, header in HEADERS.items():
            stream = stack.enter_context((folder / (key + '.csv')).open(
                'x', encoding='ascii', newline='', buffering=262144))
            out[key] = stream.write
            stream.write(header + '\n')
        out['rates']('C1,STD,V1,2026-11-01,2026-12-01,USD,6.00,2.00,CT1\n')
        out['controls'](f'AC1,{inv},{n},{cents // 100}.00,USD,COMPLETE,2026-11-26\n')
        for i in range(orders):
            qty = 2 if i < remote else 1
            out['orders'](f'S1,O{i+1:07},L,SKU{i%50},{qty},0,2026-11-25T21:00:00-08:00\n')
        line = 0
        for j in range(parcels):
            if j % 100 == 0:
                plus, minus = rng.sample(range(j, j+100), 2) if j+100 <= parcels else (-1, -1)
            if j % 4 == 0:
                zone = j + rng.randrange(4) if j < remote * 4 else -1
            p, t = f'P{j+1:07}', f'T{j+1:07}'
            order = f'O{j%orders+1:07}'
            out['items'](f'S1,{order},L,W1,{p},1,SALE\n')
            out['parcels'](f'W1,{p},C1,{t},2026-11-{10+j%12}T11:00:00-08:00,'
                           f'{int(j==zone)},Z{j+1},STD\n')
            price = 7 if j == plus else 5 if j == minus else 6
            line += 1
            out['invoice'](f'AC1,{inv},L{line:07},{p},{t},BASE,{price}.00,USD,2026-11-26\n')
            if j == zone:
                line += 1
                out['invoice'](f'AC1,{inv},L{line:07},{p},{t},REMOTE,2.00,USD,2026-11-26\n')
    if line != n:
        raise RuntimeError('fixture row count')
    paths = [folder / (k + '.csv') for k in HEADERS]
    return dict(n=n, seed=seed, invoice=inv, as_of='2026-12-18', shop='S1', account='AC1',
                counts=dict(orders=orders, parcels=parcels, items=parcels, invoice=n,
                            controls=1, rates=1),
                files={p.name: _digest(p) for p in paths}, bytes=sum(p.stat().st_size for p in paths),
                raw_cents=cents, due_cents=cents, excess_cents=pairs*100, short_cents=pairs*100,
                excess=pairs, short=pairs, tickets=pairs*2, split=remote, remote=remote, normal=n-pairs*2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='existing empty directory')
    parser.add_argument('n', type=int)
    parser.add_argument('seed', type=int)
    args = parser.parse_args()
    print(json.dumps(generate(args.folder, args.n, args.seed)))
