# -*- coding: utf-8 -*-
"""概念标签表：四只样例股必须能对上概念"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import concepts
import quantdb as qdb

db = qdb.get_conn()


def test_examples():
    assert '存储' in concepts.labels_of(db, '001309')          # 德明利
    assert '算力租赁' in concepts.labels_of(db, '603629')      # 利通电子（代码 key）
    assert 'CPO' in concepts.labels_of(db, '002281')           # 光迅科技
    assert '半导体设备材料' in concepts.labels_of(db, '002409')  # 雅克科技
    assert '机器人' in concepts.labels_of(db, '603667')        # 五洲新春


def test_unknown_code_empty():
    assert concepts.labels_of(db, '999999') == []


def test_file_parses():
    data = concepts.load()
    assert len(data.get('concepts') or {}) >= 20


if __name__ == '__main__':
    for fn in [test_examples, test_unknown_code_empty, test_file_parses]:
        fn()
        print('ok', fn.__name__)
    print('3 cases passed')
    db.close()
