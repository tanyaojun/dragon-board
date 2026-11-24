# -*- coding: utf-8 -*-
"""stock_name_refresh 拼音派生字段（pinyinInitials/pinyinFull）。

- 派生单一源=名称本身（汉字→拼音，ST/*ST/数字等原样保留小写）；
- refresh 对存量 pinyin 空缺行自愈回填（unchanged 分支），名称变更行随 $set 同步。
"""
from __future__ import annotations

from backend.data.cache.stock_name_refresh import (
    _pinyin_fields,
    _new_stock_document,
    refresh_stock_names,
)


class _FakeColl:
    def __init__(self, rows):
        self.rows = {r['code']: dict(r) for r in rows}
        self.written = []

    def find(self, q):
        codes = q['code']['$in']
        return [dict(self.rows[c]) for c in codes if c in self.rows]

    def bulk_write(self, ops, ordered=False):
        from pymongo import UpdateOne
        for op in ops:
            assert isinstance(op, UpdateOne)
            code = op._filter['code']
            doc = op._doc.get('$set') or op._doc.get('$setOnInsert') or {}
            self.written.append((code, doc))
            self.rows.setdefault(code, {'code': code}).update(doc)


class _FakeDb:
    def __init__(self, rows):
        self.coll = _FakeColl(rows)

    def __getitem__(self, name):
        assert name == 'stock_names'
        return self.coll


def _dir():
    return [{'market': 'SZ', 'code': '002384', 'name': '东山精密'},
            {'market': 'SH', 'code': '600519', 'name': '贵州茅台'}]


def test_pinyin_fields_values():
    assert _pinyin_fields('东山精密') == ('dsjm', 'dongshanjingmi')
    assert _pinyin_fields('*ST华幸') == ('sthx', 'sthuaxing')   # 非汉字原样保留
    assert _pinyin_fields('贵州茅台') == ('gzmt', 'guizhoumaotai')


def test_new_stock_document_carries_pinyin():
    doc = _new_stock_document({'code': '002384', 'name': '东山精密', 'market': 'SZ'})
    assert doc['pinyinInitials'] == 'dsjm'
    assert doc['pinyinFull'] == 'dongshanjingmi'


def test_refresh_backfills_missing_pinyin():
    # 存量行 pinyin 空缺（旧 schema）：同名 unchanged 分支自愈回填
    db = _FakeDb([{'code': '002384', 'name': '东山精密', 'market': 'SZ',
                   'nameNormalized': '东山精密', 'pinyinInitials': '', 'pinyinFull': ''}])
    r = refresh_stock_names(db, fetch_directory=_dir)
    assert r['ok'] is True and r['pinyinBackfilled'] == 1
    assert db.coll.rows['002384']['pinyinInitials'] == 'dsjm'
    # 已一致：不重复写
    r2 = refresh_stock_names(db, fetch_directory=_dir)
    assert r2['pinyinBackfilled'] == 0


def test_refresh_updates_pinyin_on_rename():
    db = _FakeDb([{'code': '002384', 'name': '旧名称', 'market': 'SZ',
                   'nameNormalized': '旧名称', 'pinyinInitials': 'jmc', 'pinyinFull': 'jiumingcheng'}])
    r = refresh_stock_names(db, fetch_directory=_dir)
    assert r['renamed'] == 1
    assert db.coll.rows['002384']['pinyinInitials'] == 'dsjm'
    assert db.coll.rows['002384']['name'] == '东山精密'
