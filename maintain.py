# -*- coding: utf-8 -*-
"""QuantDesk 维护工具 v2

用法（在 C:\\QuantDesk 下）：
  python maintain.py check                  # 数据体检（只读）
  python maintain.py fix-etf                # 重拉 ETF 全历史并做拆分归一化（修 588710 这类份额折算跳变）
  python maintain.py rebuild-ledger         # 清空干净台账并按 T+1/T+5 重算（保留前视样本留档）
  python maintain.py vacuum                 # 收缩数据库（154MB → 视历史窗口而定）
  python maintain.py prune-kline [年数]     # 只保留最近 N 年 K 线（默认 5 年，节省空间）
  python maintain.py backup                 # 备份 quant.db 到 data/backup/
"""
import argparse
import datetime
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import datalayer
import engine
import ledger as ledger_mod
import quantdb as qdb


def cmd_check(db):
    items, score = None, None
    print('[数据体检]')
    lt = qdb.latest_trade_date(db)
    print(f'  最新交易日: {lt}   当前时间: {datetime.datetime.now():%Y-%m-%d %H:%M}')
    print(f'  kline: {db.execute("SELECT COUNT(*) FROM kline").fetchone()[0]:,} 行 / '
          f'{db.execute("SELECT COUNT(DISTINCT code) FROM kline").fetchone()[0]} 只')
    spots = db.execute('SELECT COUNT(*) FROM spot').fetchone()[0]
    print(f'  spot: {spots} 行  最新: {db.execute("SELECT MAX(ts) FROM spot").fetchone()[0]}')
    rows = db.execute('SELECT status, COUNT(*) n FROM conclusions GROUP BY status').fetchall() \
        if False else None
    print(f'  结论: {db.execute("SELECT COUNT(*) FROM conclusions").fetchone()[0]} 条 '
          f'(前视 {db.execute("SELECT COUNT(*) FROM conclusions WHERE lookahead=1").fetchone()[0]})')
    print(f'  台账: {db.execute("SELECT COUNT(*) FROM ledger").fetchone()[0]} 行 '
          f'(干净 {db.execute("SELECT COUNT(*) FROM ledger WHERE lookahead=0").fetchone()[0]})')
    bad = datalayer.check_split_anomalies(db)
    print(f'  未复权跳变: {len(bad)} 处' + (f' → {bad[:5]}' if bad else ''))
    syn = db.execute('SELECT COUNT(*) FROM kline WHERE is_synthetic=1').fetchone()[0]
    print(f'  合成 bar: {syn} 根（跑批时由快照补写，次日会被真实 bar 覆盖）')
    print(f'  DB 大小: {os.path.getsize(qdb.DB_PATH) / 1024 / 1024:.1f} MB')


def cmd_fix_etf(db):
    """重拉 ETF 全历史 → 拆分归一化 → 全量覆盖写回"""
    codes = [r['code'] for r in db.execute(
        "SELECT code FROM codes WHERE category='etf'")]
    codes += [r['code'] for r in db.execute(
        "SELECT DISTINCT code FROM kline") if r['code'].startswith(datalayer.ETF_PREFIX)]
    codes = sorted(set(codes))
    print(f'[ETF 复权修复] 待处理 {len(codes)} 只: {codes}')
    for code in codes:
        try:
            rows = datalayer.fetch_kline_sina(code, 'etf', timeout=40)
            if not rows:
                print(f'  {code}: 无数据，跳过')
                continue
            fixed = datalayer.normalize_splits(rows)
            changed = sum(1 for a, b in zip(rows, fixed) if abs(a['close'] - b['close']) > 1e-6)
            qdb.save_kline(db, code, fixed, synthetic=0)
            print(f'  {code}: {len(fixed)} 根，修正 {changed} 根（拆分跳变已前向缩放）')
        except Exception as e:
            print(f'  {code}: 失败 {str(e)[:80]}')


def cmd_rebuild_ledger(db):
    n_clean = db.execute('SELECT COUNT(*) FROM ledger WHERE lookahead=0').fetchone()[0]
    db.execute('DELETE FROM ledger WHERE lookahead=0')
    db.commit()
    print(f'[台账重建] 清掉 {n_clean} 行干净样本，按 T+1/T+5 重算...')
    n = ledger_mod.check_day(db)
    print(f'  新增 {n} 行')
    st = ledger_mod.stats(db)
    print(f'  T+1: {st["t1"]}')
    print(f'  T+5: {st["t5"]}')


def cmd_vacuum(db):
    before = os.path.getsize(qdb.DB_PATH) / 1024 / 1024
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    db.execute('VACUUM')
    after = os.path.getsize(qdb.DB_PATH) / 1024 / 1024
    print(f'[VACUUM] {before:.1f} MB → {after:.1f} MB')


def cmd_prune_kline(db, years=5):
    before = os.path.getsize(qdb.DB_PATH) / 1024 / 1024
    cutoff = (datetime.date.today() - datetime.timedelta(days=365 * years)).isoformat()
    n = db.execute('SELECT COUNT(*) FROM kline WHERE date<?', (cutoff,)).fetchone()[0]
    if n == 0:
        print(f'[K线裁剪] {cutoff} 之前没有数据，无需裁剪')
        return
    db.execute('DELETE FROM kline WHERE date<?', (cutoff,))
    db.commit()
    # 删除只释放页、不缩小文件，必须 VACUUM 才能真正瘦身
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    db.execute('VACUUM')
    after = os.path.getsize(qdb.DB_PATH) / 1024 / 1024
    print(f'[K线裁剪] 删除 {cutoff} 之前 {n:,} 行（指标最长只需 250 个交易日）')
    print(f'  数据库 {before:.1f} MB → {after:.1f} MB')


def cmd_expand_rs(db, workers=6, keep=400):
    """把全市场标的日K补齐（只留最近 keep 根），供 RS 全市场百分位使用"""
    import time
    from concurrent.futures import ThreadPoolExecutor
    codes = [r['code'] for r in db.execute(
        'SELECT code FROM spot WHERE price>0 ORDER BY amount DESC')]
    have = {r['code'] for r in db.execute(
        'SELECT code FROM kline GROUP BY code HAVING COUNT(*)>=125')}
    todo = [c for c in codes if c not in have]
    print(f'[RS 扩展] 全市场 {len(codes)} 只，已够 {len(have)} 只，待补 {len(todo)} 只')
    if not todo:
        return

    def work(code):
        cat = 'etf' if code.startswith(datalayer.ETF_PREFIX) else 'stock'
        for attempt in (1, 2):
            try:
                rows = datalayer.fetch_kline_fast(code, cat, count=keep, timeout=15)
                if not rows:
                    return 0
                d = qdb.get_conn()
                try:
                    qdb.save_kline(d, code, rows[-keep:])
                finally:
                    d.close()
                return 1
            except Exception:
                if attempt == 1:
                    time.sleep(0.8)
        return 0

    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, ok in enumerate(ex.map(work, todo), 1):
            done += ok
            if i % 200 == 0:
                print(f'  进度 {i}/{len(todo)} 成功 {done} {time.time() - t0:.0f}s', flush=True)
    n = db.execute('SELECT COUNT(DISTINCT code) FROM kline').fetchone()[0]
    print(f'  完成 {done}/{len(todo)}，kline 覆盖 {n} 只')


def cmd_backup(db):
    d = os.path.join(BASE, 'data', 'backup')
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, f'quant_{datetime.date.today():%Y%m%d}.db')
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    db.close()
    shutil.copy2(qdb.DB_PATH, dst)
    print(f'[备份] → {dst} ({os.path.getsize(dst) / 1024 / 1024:.1f} MB)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['check', 'fix-etf', 'rebuild-ledger', 'vacuum',
                                    'prune-kline', 'backup', 'expand-rs',
                                    'export', 'week', 'month'])
    ap.add_argument('arg', nargs='?', default=None)
    a = ap.parse_args()
    db = qdb.get_conn()
    try:
        if a.cmd == 'check':
            cmd_check(db)
        elif a.cmd == 'fix-etf':
            cmd_fix_etf(db)
        elif a.cmd == 'rebuild-ledger':
            cmd_rebuild_ledger(db)
        elif a.cmd == 'vacuum':
            cmd_vacuum(db)
        elif a.cmd == 'prune-kline':
            cmd_prune_kline(db, int(a.arg or 5))
        elif a.cmd == 'backup':
            cmd_backup(db)
        elif a.cmd in ('export', 'week', 'month'):
            import ledger as _lg
            per = 'month' if a.cmd == 'month' else 'week'
            r = _lg.export_report(db, period=per)
            print(f'[导出] {r["range"]} · {r["rows"]} 条信号（完整 {r["complete"]}）')
            print('  MD :', r['md'])
            print('  CSV:', r['csv'])
        elif a.cmd == 'expand-rs':
            cmd_expand_rs(db)
    finally:
        try:
            db.close()
        except Exception:
            pass


if __name__ == '__main__':
    main()
