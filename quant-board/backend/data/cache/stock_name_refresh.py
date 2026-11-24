from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from pymongo import UpdateOne


STOCK_NAME_SOURCE = 'mootdx_7709'
_TEMPORARY_NAME_PREFIXES = ('XD', 'XR', 'DR')
_A_SHARE_PREFIXES = {
    'SZ': ('000', '001', '002', '003', '300', '301'),
    'SH': ('600', '601', '603', '605', '688', '689'),
}


def refresh_stock_names(
    database: Any,
    *,
    fetch_directory: Callable[[], Iterable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    try:
        directory = list((fetch_directory or fetch_mootdx_stock_directory)())
    except Exception as error:
        return _result(ok=False, error=str(error))

    stocks = _eligible_stocks(directory)
    collection = database['stock_names']
    existing = {
        str(row.get('code') or ''): row
        for row in collection.find({'code': {'$in': [stock['code'] for stock in stocks]}})
    }
    operations: list[UpdateOne] = []
    inserted = renamed = unchanged = skipped_temporary_names = 0
    pinyin_backfilled = 0

    for stock in stocks:
        if _is_temporary_name(stock['name']):
            skipped_temporary_names += 1
            continue

        current = existing.get(stock['code'])
        if current is None:
            operations.append(
                UpdateOne(
                    {'code': stock['code']},
                    {
                        '$setOnInsert': _new_stock_document(stock),
                    },
                    upsert=True,
                )
            )
            inserted += 1
            continue

        if _names_match(current.get('name'), stock['name']):
            ini, full = _pinyin_fields(stock['name'])
            if (str(current.get('pinyinInitials') or '') != ini
                    or str(current.get('pinyinFull') or '') != full):
                operations.append(
                    UpdateOne(
                        {'code': stock['code']},
                        {'$set': {'pinyinInitials': ini, 'pinyinFull': full}},
                    )
                )
                pinyin_backfilled += 1
            unchanged += 1
            continue

        operations.append(
            UpdateOne(
                {'code': stock['code']},
                {
                    '$set': {
                        'name': stock['name'],
                        'nameNormalized': _normalized_name(stock['name']),
                        'pinyinInitials': _pinyin_fields(stock['name'])[0],
                        'pinyinFull': _pinyin_fields(stock['name'])[1],
                        'searchText': _search_text(stock),
                        'source': STOCK_NAME_SOURCE,
                    }
                },
            )
        )
        renamed += 1

    if operations:
        collection.bulk_write(operations, ordered=False)

    return _result(
        ok=True,
        fetched=len(directory),
        eligible=len(stocks),
        inserted=inserted,
        renamed=renamed,
        unchanged=unchanged,
        pinyin_backfilled=pinyin_backfilled,
        skipped_temporary_names=skipped_temporary_names,
    )


def fetch_mootdx_stock_directory() -> list[dict[str, str]]:
    from mootdx.consts import HQ_HOSTS
    from mootdx.quotes import Quotes

    _, host, port = HQ_HOSTS[0]
    client = Quotes.factory(
        market='std',
        server=(host, port),
        bestip=False,
        heartbeat=False,
        auto_retry=False,
        timeout=10,
    )
    try:
        rows: list[dict[str, str]] = []
        for market, mootdx_market in (('SZ', 0), ('SH', 1)):
            frame = client.stocks(mootdx_market)
            records = frame.to_dict('records') if frame is not None else []
            rows.extend(
                {
                    'market': market,
                    'code': str(row.get('code') or ''),
                    'name': str(row.get('name') or ''),
                }
                for row in records
            )
        return rows
    finally:
        client.close()


def _eligible_stocks(rows: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    stocks: dict[str, dict[str, str]] = {}
    for row in rows:
        market = str(row.get('market') or '').upper()
        code = str(row.get('code') or '').strip()
        name = str(row.get('name') or '').replace('\x00', '').strip()
        if not name or not code.startswith(_A_SHARE_PREFIXES.get(market, ())):
            continue
        stocks[code] = {'market': market, 'code': code, 'name': name}
    return list(stocks.values())


def _pinyin_fields(name: str) -> tuple[str, str]:
    """股票名 → （拼音首字母串，全拼串）；非汉字字符（ST/*ST/数字）按原样保留
    （仅保留字母数字小写）。搜索用派生字段，单一源=名称本身。"""
    from pypinyin import lazy_pinyin, Style

    def _pass(chars: str) -> list[str]:
        return [c.lower() for c in chars if c.isalnum()]

    initials = ''.join(lazy_pinyin(name, style=Style.FIRST_LETTER, errors=_pass))
    full = ''.join(lazy_pinyin(name, style=Style.NORMAL, errors=_pass))
    return initials, full


def _new_stock_document(stock: dict[str, str]) -> dict[str, Any]:
    initials, full = _pinyin_fields(stock['name'])
    return {
        'code': stock['code'],
        'name': stock['name'],
        'market': stock['market'],
        'type': 'stock',
        'active': True,
        'nameNormalized': _normalized_name(stock['name']),
        'pinyinInitials': initials,
        'pinyinFull': full,
        'searchText': _search_text(stock),
        'source': STOCK_NAME_SOURCE,
    }


def _search_text(stock: dict[str, str]) -> str:
    return ' '.join((stock['code'], _normalized_name(stock['name']), stock['market'], 'stock'))


def _normalized_name(name: Any) -> str:
    return ''.join(str(name or '').split())


def _names_match(left: Any, right: str) -> bool:
    return _normalized_name(left) == _normalized_name(right)


def _is_temporary_name(name: str) -> bool:
    return name.upper().startswith(_TEMPORARY_NAME_PREFIXES)


def _result(
    *,
    ok: bool,
    fetched: int = 0,
    eligible: int = 0,
    inserted: int = 0,
    renamed: int = 0,
    unchanged: int = 0,
    pinyin_backfilled: int = 0,
    skipped_temporary_names: int = 0,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        'ok': ok,
        'source': STOCK_NAME_SOURCE,
        'fetched': fetched,
        'eligible': eligible,
        'inserted': inserted,
        'renamed': renamed,
        'unchanged': unchanged,
        'pinyinBackfilled': pinyin_backfilled,
        'skippedTemporaryNames': skipped_temporary_names,
        'error': error,
    }
