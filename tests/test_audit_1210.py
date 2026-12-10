# -*- coding: utf-8 -*-
"""12-10 审计修复回归测试（分支 fix/audit-bugs-1210）

覆盖：
1. _sim_cash 现金口径（买费单扣 + 卖费现算，旧版 sold 行双扣买费/漏扣卖费）
2. _live_px_overwrite 买区弱势封顶轻仓（D2：缓存页弱势满仓残留）
3. auction_verdict 量能阈值语义（thr_vol=倍数 1.0，旧版残留 /100 → 0.01 形同虚设）
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import quantdb as qdb


def _tmp_db():
    fd, path = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    return qdb.get_conn(path), path


def test_sim_cash_sold_fees():
    """已 sold 行：现金 = init − 成本 − 买费 + 卖出额 − 卖费（卖费=卖佣万一不免5+印花0.05%）"""
    import app
    db, path = _tmp_db()
    try:
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('sim_init_cash','110000')")
        # 卖出：10元×1000股=11000元卖出额；买费5元（最低佣金）；卖费=max(1.1,5)+5.5=10.5
        db.execute("INSERT INTO sim_pos(code,name,buy_date,buy_price,shares,cost,status,fee,"
                   "sell_date,sell_price,pnl) VALUES('600000','测试','2026-12-01',10.0,1000,"
                   "10000.0,'sold',5.0,'2026-12-05',11.0,900)")
        # 持仓：成本与买费只扣一次
        db.execute("INSERT INTO sim_pos(code,name,buy_date,buy_price,shares,cost,status,fee) "
                   "VALUES('600036','测试2','2026-12-08',20.0,500,10000.0,'holding',5.0)")
        db.commit()
        init, cash = app._sim_cash(db)
        assert init == 110000
        # 110000 − 10000 − 5 + 11000 − 10.5 − 10000 − 5 = 100979.5
        assert abs(cash - 100979.5) < 0.01, cash
    finally:
        db.close()
        os.unlink(path)


def test_live_px_overwrite_weak_zone_caps_light():
    """买区内弱势（下半部/下跌）→ 封顶轻仓；上半部上涨 → 不动"""
    import urllib.request
    import app

    orig = urllib.request.urlopen
    holder = {'cur': '10.30', 'prev': '10.00'}

    def fake_urlopen(req, timeout=None):
        class R:
            def read(self_):
                return ('v_sh600000="1~测试~600000~%s~%s~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0'
                        '~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0"'
                        % (holder['cur'], holder['prev'])).encode('gbk')
        return R()

    urllib.request.urlopen = fake_urlopen
    try:
        out = dict(rows=[dict(code='600000', px=10.30, pct=3.0, level='满仓猛干',
                              buy_lo=10.20, buy_hi=10.60, sl=9.50, detail='')])
        app._live_px_overwrite(out)
        r = out['rows'][0]
        assert r['level'] == '轻仓尝试', r
        assert '封顶轻仓' in r['detail'], r
        # 上半部上涨不降档
        holder['cur'] = '10.55'
        out2 = dict(rows=[dict(code='600000', px=10.55, pct=5.5, level='满仓猛干',
                               buy_lo=10.20, buy_hi=10.60, sl=9.50, detail='')])
        app._live_px_overwrite(out2)
        assert out2['rows'][0]['level'] == '满仓猛干'
    finally:
        urllib.request.urlopen = orig


def test_auction_verdict_volume_threshold_semantics():
    """量能阈值是倍数语义：vr≥1.0（与前日竞价额持平）=达标；<1.0=缩量谨慎"""
    import auction
    THR_LO, THR_HI, THR_VOL = 2.0, 7.0, 1.0
    v, tag = auction.auction_verdict(0.5, True, False, 1.2, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('出手', 'in_zone')
    v, tag = auction.auction_verdict(0.5, True, False, 0.5, THR_LO, THR_HI, THR_VOL)
    assert v == '谨慎出手' and tag == 'in_zone'
    v, tag = auction.auction_verdict(3.0, False, True, 1.5, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('谨慎出手', 'over_buy_vol')
    v, tag = auction.auction_verdict(3.0, False, True, 0.8, THR_LO, THR_HI, THR_VOL)
    assert (v, tag) == ('观望', 'over_buy_novol')


def test_settings_page_fields_all_saved():
    """设置页展示的字段必须全部在 saveSettings 键列表里（旧版漏 6 键 → 改动静默丢弃）"""
    import re
    html = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             'static', 'index.html'), encoding='utf-8').read()
    fm = re.search(r'const fields = \[(.*?)\];', html, re.S)
    assert fm, '找不到 fields 数组'
    field_keys = set(re.findall(r"\['([a-z_]+)',", fm.group(1)))
    km = re.search(r'const keys=\[(.*?)\];', html)
    assert km, '找不到 saveSettings keys'
    save_keys = set(re.findall(r"'([a-z_]+)'", km.group(1)))
    missing = field_keys - save_keys
    assert not missing, f'设置页字段未进保存列表: {missing}'


def test_load_rows_prefers_ledger_snapshot():
    """IC 样本优先用台账 score_raw 快照（v4 设计：结论改写不污染台账样本）"""
    import analysis
    db, path = _tmp_db()
    try:
        db.execute("INSERT INTO conclusions(code,date,session,level,score_raw,features) "
                   "VALUES('600000','2026-12-01','postmarket','满仓猛干',80.0,'{}')")
        db.execute("INSERT INTO ledger(code,sig_date,chk_date,horizon,level,ret_pct,"
                   "entry_px,fee_pct,lookahead,score_raw) "
                   "VALUES('600000','2026-12-01','2026-12-02','T1','满仓猛干',1.5,10.0,0.0,0,70.0)")
        db.commit()
        rows = analysis.load_rows(db)
        assert len(rows) == 1, rows
        assert rows[0]['score_raw'] == 70.0, rows[0]['score_raw']
    finally:
        db.close()
        os.unlink(path)


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('PASS', name)
    print(f'\n{n} 个用例全部通过')