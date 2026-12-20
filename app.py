# -*- coding: utf-8 -*-
"""QuantDesk 主服务：FastAPI 手动触发跑批 + 数据质量门禁 + 模拟盘"""
import datetime
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
import copy
import traceback

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from fastapi import FastAPI, Body
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager

import quantdb as qdb
import datalayer
import engine
import basalt_brain
import screener
import ledger as ledger_mod
import auction as auction_mod
import reassess as reassess_mod
import signals
import divergence as divergence_mod

# ---------------- 日志 ----------------
os.makedirs(os.path.join(BASE, 'data'), exist_ok=True)
_logger = logging.getLogger('quantdesk')
if not _logger.handlers:
    _logger.setLevel(logging.INFO)
    _h = logging.handlers.RotatingFileHandler(
        os.path.join(BASE, 'data', 'quantdesk.log'), maxBytes=2 * 1024 * 1024,
        backupCount=5, encoding='utf-8')
    _h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    _logger.addHandler(_h)

STATE = dict(running=False, log=[], last_run=None, started_at=None, last_error=None)


def _sell_fee(db, amt):
    """卖出费用：卖佣（万一不免5）+ 印花 0.05%。多处调用统一走这里，调用方自行 round。"""
    return qdb.comm_fee(db, amt) + amt * 0.0005


def _vr_clamp(raw):
    """VR 阈值钳制到 [0.6, 2.5]。多处调用统一走这里。"""
    return max(0.6, min(2.5, raw))


def _build_detail(p, flags_vol=False):
    """榜单行 detail 拼装：反转四维分数 + 技术面旗标；flags_vol=True 额外追加量能/低位旗标。两处调用统一走这里。
    v4.2：四维语义 超跌/超卖/放量/低位（score_detail 键名不变），急跌收阳口径。"""
    sd = p.get('score_detail') or {}
    detail = (f"超跌{sd.get('trend', 0):g}/25 超卖{sd.get('momentum', 0):g}/25 "
              f"放量{sd.get('volume', 0):g}/25 低位{sd.get('position', 0):g}/25")
    flags = []
    if (p.get('rsi6') or 50) <= 35:
        flags.append(f"RSI6={p['rsi6']:.1f}超卖")
    if (p.get('pos_in_60d') or 1) <= 0.30:
        flags.append(f"60日位置{(p.get('pos_in_60d') or 0) * 100:.0f}%低位")
    if flags_vol:
        _vr = p.get('vol_ratio')
        if _vr is not None and _vr >= 2.5:
            flags.append(f"量比{_vr:.1f}爆量")
        elif _vr is not None and _vr >= 1.2:
            flags.append(f"量比{_vr:.1f}放量")
    if flags:
        detail += ' · ' + '、'.join(flags)
    return detail


def _log(msg):
    t = datetime.datetime.now().strftime('%H:%M:%S')
    line = f'[{t}] {msg}'
    STATE['log'].append(line)
    STATE['log'] = STATE['log'][-300:]
    _logger.info(msg)
    try:
        print(line, flush=True)
    except Exception:
        pass


DEFAULT_WATCH = [
    ('603893', '瑞芯微', 'stock'), ('603236', '移远通信', 'stock'),
    ('603667', '五洲新春', 'stock'), ('603019', '中科曙光', 'stock'),
    ('600036', '招商银行', 'stock'), ('000938', '紫光股份', 'stock'),
    ('000977', '浪潮信息', 'stock'), ('588710', '科创半导体设备ETF', 'etf'),
]


# ---------------- 因子服务（实现见 factors.py，v2 抽出来供 app/screener 共用） ----------------
import factors as factor_mod

factor_mod.set_logger(_log)
sync_bench = factor_mod.sync_bench
rs_rating = factor_mod.rs_rating
compute_factors = factor_mod.compute_factors


def _holdings_set(db):
    """真实持仓集合 = 设置里的 holdings + 模拟盘在手持仓（v1 只有手写字符串，sim 永远不出止损）"""
    s = set(x for x in (qdb.get_setting(db, 'holdings') or '').split(',') if x.strip())
    try:
        s |= {r['code'] for r in qdb.sim_holding(db)}
    except Exception:
        pass
    return s


def score_and_level(db, code, name, category='stock', view=None, session='postmarket',
                    source='watchlist', do_sync=True, with_llm=True, reuse_llm=False,
                    intraday=False):
    """统一分析链路：同步K线 → 特征 → LLM定性 → 因子 → 四色 + 操作建议。返回 dict 或 None

    rescreen（盘中重筛）与盘后批共用这一套口径，避免 v1 里两份重复逻辑漂移。
    """
    if do_sync:
        datalayer.sync_code(db, code, category, timeout=20)
    kl = qdb.get_kline(db, code, 400)
    f = engine.compute_features(kl)
    if not f:
        _log(f'{code}: K线不足 {engine.MIN_BARS} 根，跳过')
        return None
    # 盘中口径：当日 bar 未走完，vol_ratio 系统性偏低 → 按时间进度归一后重算分
    # （与 screener/再评估同源；非交易时段/开盘15分钟内 normalize_intraday 原样返回）
    if intraday:
        try:
            engine.normalize_intraday(f)
        except Exception:
            pass
    # v4.1：regime 前置注入（必须在 basalt_brain.analyze / 公式兜底之前；v4.0 误放在 LLM 之后）。
    # 同时把 settings 里的 regime_* 阈值注入 f，engine 的 is_overheat/allowed_bands/final_level 都按它算。
    try:
        import market_temp as _mt0
        _mtv0 = _mt0.compute(db)
        _t0 = _mtv0.get('score')
        _zbr0 = _mtv0.get('zbr')
    except Exception:
        _mtv0, _t0, _zbr0 = {}, None, None
    _tmin = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
    _zmin = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
    f['regime_temp_min'] = _tmin
    f['regime_zbr_min'] = _zmin
    if _t0 is not None:
        f['market_temp'] = _t0
    if _zbr0 is not None:
        f['zbr'] = _zbr0
    bj = None
    if with_llm and reuse_llm:
        # 盘中重筛：LLM 定性盘中不会变，复用当天已有结论的观点（省 10×新闻+LLM 的 60s+）
        try:
            prev = db.execute(
                'SELECT basalt_view, confidence, risk, rationale FROM conclusions '
                'WHERE code=? AND date=? AND COALESCE(engine_version,?) = ? '
                'AND basalt_view IS NOT NULL ORDER BY updated_at DESC, id DESC LIMIT 1',
                (code, f['date'], engine.VERSION, engine.VERSION)).fetchone()
            if prev and prev['basalt_view']:
                bj = dict(view=prev['basalt_view'], confidence=prev['confidence'] or 50,
                          risk=prev['risk'] or 0.6, rationale=prev['rationale'] or '',
                          note=prev['note'] or '', reused=True)
                f['llm_reused'] = 1
        except Exception:
            bj = None
    if with_llm and bj is None:
        try:
            bj = basalt_brain.analyze(code, name or code, f, kl)
        except Exception as e:
            _log(f'{code}: basalt 失败({str(e)[:60]})，用量化兜底')
            bj = basalt_brain.fallback_result(f, reason='basalt异常')
    if bj is None:
        # v4.0：无 LLM 口径同样走公式定性（与 allowed_bands 同源），不再用固定「中性 55」
        if view:
            bj = dict(view=view, confidence=55, risk=0.6, fallback=1,
                      rationale='调用方给定观点', note='')
        else:
            try:
                bj = basalt_brain.fallback_result(f, reason='仅量化+因子')
            except Exception:
                bj = dict(view='中性', confidence=55, risk=0.6, fallback=1,
                          rationale='仅量化+因子（无当日观点可复用）', note='')
    # v2.2：把 LLM 决策时刻的档位偏离标记写进特征，复盘/看板以它为准
    if bj.get('conf_offband') is not None:
        f['conf_offband'] = int(bj.get('conf_offband') or 0)
        f['conf_bands'] = bj.get('conf_bands')
    fac = compute_factors(db, code, mode='intraday' if intraday else 'postmarket')
    f['score_raw'] = f['score']
    # v4.0：移除旧版「EPS>0 加 1 分」软加分（与 screener 同步移除）。反转四维分严格 0~100，
    # 四维之和即 score_raw，看板/复盘可对账；eps_bonus 字段保留为 0，避免前端取值为 None 报错。
    f['eps_bonus'] = 0.0
    # 综合分基于 score_raw，与 screener 同口径。
    f['score_adj'] = round(min(100.0, max(0.0, f['score_raw'] + fac['score_adj'])), 1)
    f['factors'] = fac
    f['resonance'] = engine.resonance(f)          # 反转共振三条 + 风险/环境项（机器可算）
    f['pos_detail'] = engine.position_breakdown(f)  # 位置维逐项拆解（只展示）
    f['conf_band'] = engine.confidence_band(f)    # 提示词档位
    z = f['zones']
    holdings = _holdings_set(db)
    # 持仓的止损对比「最新落库结论的止损线 + 实时价」。
    below_sl = False
    if code in holdings:
        try:
            prev = db.execute(
                'SELECT sl FROM conclusions WHERE code=? AND COALESCE(sl,0)>0 '
                'ORDER BY date DESC, id DESC LIMIT 1', (code,)).fetchone()
            ref_sl = float(prev['sl']) if prev else 0.0
            live_px = float(f['close'])
            if session == 'intraday':
                try:
                    sq = db.execute('SELECT price FROM spot WHERE code=?', (code,)).fetchone()
                    if sq and sq['price']:
                        live_px = float(sq['price'])
                except Exception:
                    pass
            below_sl = bool(ref_sl and live_px < ref_sl)
            if below_sl:
                _log(f'{code}: 持仓跌破最新止损线 {ref_sl:.2f}（实时价 {live_px:.2f}）')
        except Exception:
            below_sl = False
    thr_full_score = qdb.get_number(db, 'thr_full_score')
    thr_full_conf = qdb.get_number(db, 'thr_full_conf')
    thr_light_score = qdb.get_number(db, 'thr_light_score')
    thr_full_rr = qdb.get_number(db, 'thr_full_rr')
    thr_light_rr = qdb.get_number(db, 'thr_light_rr')
    band = f.get('conf_band') or (0, 100, '')
    # v3：价位取整到真实最小报价单位（股票 0.01 元，ETF 0.001 元），否则无法直接挂单
    if category != 'etf':
        for _k in ('buy_lo', 'buy_hi', 'tp1', 'tp2', 'sl'):
            if z.get(_k):
                z[_k] = round(z[_k], 2)
        try:
            _z = f['zones']
            for _k in ('buy_lo', 'buy_hi', 'tp1', 'tp2', 'sl'):
                if _z.get(_k):
                    _z[_k] = round(_z[_k], 2)
        except Exception:
            pass
    _overheat, _oh_reasons = engine.is_overheat(f)
    _soft_risks = engine.soft_risks(f)
    # 盘中重筛（激进放行）：昨日 regime（温度/炸板率）收盘才更新，盘中一律不看它——
    # 直接把 regime 闸的 temp/zbr 用"通过口径"代入，让 final_level 完全按个股自身条件定档。
    # 注意：只放开「昨日环境闸」，满仓的 8 道质量闸（band_hi>=85、分数、乐观、信心、
    # 风险<=0.55、赔率、mkt>-6、未过热）以及过热降档闸全部保留，不放水。
    _t_use, _z_use = _t0, _zbr0
    if intraday:
        _t_use = (_tmin or 55) + 5
        _z_use = (_zmin or 23.9) + 2
    level = engine.final_level(
        f['score_raw'], bj.get('view'), bj.get('confidence'), bj.get('risk'), below_sl,
        thr_full_score=thr_full_score, thr_full_conf=thr_full_conf,
        thr_light_score=thr_light_score, rr_now=z['rr_now'], rr_zone=z['rr_zone'],
        mkt_adj=fac['mkt'], thr_full_rr=thr_full_rr, thr_light_rr=thr_light_rr,
        band_hi=band[1], temp=_t_use, zbr=_z_use, overheat=_overheat,
        regime_temp_min=_tmin, regime_zbr_min=_zmin)
    band_veto = ''
    if level != '满仓猛干' and band[1] is not None and band[1] < 85 \
            and bj.get('view') == '乐观' and float(bj.get('confidence') or 0) >= thr_full_conf:
        band_veto = (f'机器档位{band[0]}~{band[1]}({band[2]})未达满仓线85，'
                     f'信心不代表共振（需超卖+低位+放量三条全中）')
    if level == '满仓猛干' and not fac.get('mkt_ok', True):
        level = '轻仓尝试'
        _log(f'{code}: 大盘数据缺失(罗盘无数据)，满仓降级轻仓')
    # 观点覆盖（v2.2：悲观持仓票不再越权判"立即止损"，止损只由价格决定）
    level, _view_note = engine.apply_view_override(level, bj.get('view'), below_sl,
                                                   code in holdings)
    if _view_note:
        _log(f'{code}: {_view_note}')
    # 风险/环境降档（v4.0，与 exp37 回测口径一致）：
    #   · 风险/环境项 1 条：满仓→轻仓（回测 A→C 降档的等价实现）
    #   · 风险/环境项 ≥2 条 或 regime 不通过：final_level 已给观望，此处兜底
    overheat = bool(_overheat)
    overheat_note = ''
    if overheat and level == '满仓猛干':
        level = '轻仓尝试'
        overheat_note = f'风险降档({"/".join(_oh_reasons)})'
    elif overheat and level == '轻仓尝试':
        level = '观望'
        overheat_note = f'风险降观望({"/".join(_oh_reasons)})'
    # v4：ATR>6% 的满仓票降为轻仓——回测 B vs A：总收益 +122.6%→+109.1%，回撤 -12.5%→-10.3%，
    # 胜率/每笔期望不变（82.2%/+4.17%），用少量收益换回撤（生产保留此闸）。
    if level == '满仓猛干' and (f.get('atr_pct') or 0) > 6.0:
        level = '轻仓尝试'
        _atr_note = f'高波动降档(ATR20={f["atr_pct"]:.1f}%>6%)'
    else:
        _atr_note = ''
    # 操作建议：价格几何（zones.action）与评级合并成人话，避免出现"观望 + 现价可买"这种自相矛盾的展示
    # v4 regime 闸（市场温度 + 炸板率）已在 final_level 内生效，这里只补注记文案。
    _temp_note = ''
    if getattr(engine, 'REGIME_GATE', False) and (
            _t0 is None or _zbr0 is None or _t0 < _tmin or _zbr0 < _zmin):
        _temp_note = (f'市场温度{_t0:.0f}（{_mtv0.get("level", "")}）/炸板率'
                      f'{_zbr0 if _zbr0 is not None else 0:.1f}：regime不通过，不开新仓')
    action = z['action']
    if level == '立即止损':
        action = '止损离场'
    elif level == '观望':
        action = '观察（暂不参与）'
    rationale = (bj.get('rationale') or '')[:180]
    if fac['why']:
        rationale = (rationale + ' [' + '; '.join(fac['why']) + ']')[:330]
    if (f.get('ytd_ratio') or 0) >= 2:
        rationale = (rationale + f' [年内已{f["ytd_ratio"]:.1f}倍，主升末段注意]')[:400]
    if band_veto:
        rationale = (rationale + ' [' + band_veto + ']')[:420]
    if _view_note:
        rationale = (rationale + ' [' + _view_note + ']')[:440]
    if _atr_note:
        rationale = (rationale + ' [' + _atr_note + ']')[:460]
    if _soft_risks:
        rationale = (rationale + ' [提示(不拦):' + '/'.join(_soft_risks) + ']')[:480]
    if overheat_note:
        rationale = (rationale + ' [' + overheat_note + ']')[:470]
    if _temp_note:
        rationale = (rationale + ' [' + _temp_note + ']')[:500]
    if action not in ('现价可买', '观察（暂不参与）'):
        rationale = (rationale + f' [赔率:现价{z["rr_now"]:.2f}/回踩{z["rr_zone"]:.2f} {action}]')[:490]
    lt = qdb.latest_trade_date(db)
    data_stale = 1 if (lt and f['date'] < lt) else 0
    lookahead = qdb.is_lookahead(f['date'], datetime.datetime.now().isoformat(timespec='seconds'))
    # 当日 bar 是否为合成 bar（快照补写）→ 该结论不计入回测样本
    try:
        row = db.execute('SELECT is_synthetic FROM kline WHERE code=? AND date=?',
                         (code, f['date'])).fetchone()
        if row and int(row['is_synthetic'] or 0):
            f['is_synthetic_bar'] = 1
            lookahead = 1
    except Exception:
        pass
    return dict(code=code, name=name or code, category=category, features=f, basalt=bj,
                factors=fac, level=level, action=action, zones=z,
                rationale=rationale, data_stale=data_stale, lookahead=lookahead,
                overheat=bool(overheat))


def save_analysis(db, a, session='postmarket', source='watchlist'):
    f, bj, z = a['features'], a['basalt'], a['zones']
    fac = a['factors']
    qdb.save_conclusion(
        db, code=a['code'], name=(a.get('name') or '').strip(), date=f['date'], session=session, source=source,
        level=a['level'], quant_score=f['score_adj'], basalt_view=bj.get('view', '中性'),
        confidence=float(bj.get('confidence') or 50), risk=float(bj.get('risk') or 0.6),
        buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], tp1=z['tp1'], tp2=z['tp2'], sl=z['sl'],
        close_px=f['close'], rationale=a.get('rationale') or '',
        features=json.dumps(a['features'], ensure_ascii=False, default=str),
        rr_now=z['rr_now'], rr_zone=z['rr_zone'], action=a['action'],
        score_raw=f['score_raw'], score_adj=f['score_adj'],
        mkt_adj=fac['mkt'], ind_adj=fac['ind'], rs_adj=fac['rs'],
        engine_version=engine.VERSION, data_date=f['date'],
        is_synthetic=int(f.get('is_synthetic_bar') or 0), lookahead=a.get('lookahead') or 0,
        model=str(bj.get('model') or ''), prompt_version=str(bj.get('prompt_version') or ''),
        fallback=int(1 if bj.get('fallback') else 0),
        parse_error=int(bj.get('parse_error') or 0),
        risk_llm=(float(bj['risk_llm']) if bj.get('risk_llm') is not None else None))
    if source == 'watchlist':
        qdb.add_code(db, a['code'], a['name'], a['category'])
    # 注：筛选/模拟盘标的不入 codes（codes=自选池，入池会污染）；
    # 名字由各页自解析：看板 nameOf2(选股走 picks)、竞价/再评估走 codes→spot 兑底链


# ---------------- 数据质量门禁 ----------------
def _prev_trading_day(d):
    """d 之前（不含 d）最近一个交易日；用 qdb.is_trading_day（周末+节假日表）"""
    if isinstance(d, str):
        d = datetime.date.fromisoformat(str(d)[:10])
    d = d - datetime.timedelta(days=1)
    for _ in range(30):
        if qdb.is_trading_day(d):
            return d
        d -= datetime.timedelta(days=1)
    return d


def _trade_days_late(late_d, target_d):
    """target_d 比 late_d 落后几个交易日（同一天为 0）"""
    d = datetime.date.fromisoformat(str(late_d)[:10])
    t = datetime.date.fromisoformat(str(target_d)[:10])
    n = 0
    while d < t:
        d += datetime.timedelta(days=1)
        if qdb.is_trading_day(d):
            n += 1
    return n


def data_quality_check(db):
    """跑批前后都可调用的数据体检；返回 (items, score) 并落库 data_quality"""
    items = []
    lt = qdb.latest_trade_date(db)
    today = datetime.date.today().isoformat()
    # 1) 自选池当日 bar
    wl = [c['code'] for c in qdb.watchlist(db)]
    miss = [c for c in wl if lt and not db.execute(
        'SELECT 1 FROM kline WHERE code=? AND date=?', (c, lt)).fetchone()]
    if miss:
        items.append(dict(level='error', title='自选池缺当日K线',
                          body=f'{lt} 缺少 {len(miss)} 只：{",".join(miss[:10])}'))
    else:
        items.append(dict(level='ok', title='自选池当日K线完整', body=f'{lt} 全部 {len(wl)} 只已入库'))
    # 2) 需要关注标的的当日 bar 覆盖率（v2：分母不再用全市场快照——本系统只缓存自选/筛选/持仓）
    if lt:
        watch = {r['code'] for r in db.execute('SELECT code FROM codes')}
        watch |= {r['code'] for r in db.execute(
            "SELECT DISTINCT code FROM conclusions WHERE date>=date(?, '-10 day')", (lt,))}
        watch |= {r['code'] for r in db.execute(
            'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks WHERE date<=(SELECT MAX(date) FROM kline))')}
        if watch:
            miss2 = [c for c in watch if not db.execute(
                'SELECT 1 FROM kline WHERE code=? AND date=?', (c, lt)).fetchone()]
            cov = round((len(watch) - len(miss2)) * 100.0 / len(watch), 1)
            lv = 'ok' if cov >= 95 else ('warn' if cov >= 80 else 'error')
            body = f'{lt}：关注池 {len(watch)} 只中 {len(watch) - len(miss2)} 只已有当日K线 = {cov}%'
            if miss2:
                body += f'；缺失：{",".join(miss2[:8])}'
                # v4 降噪：仅缺 1 只且为 ETF（数据修复中）→ 降为 ok 并注明
                if len(miss2) <= 1 and all(c.startswith(datalayer.ETF_PREFIX) for c in miss2):
                    lv = 'ok'
                    body += '；仅缺 1 只 ETF，数据修复中，视为正常'
            items.append(dict(level=lv, title='关注池当日K线覆盖率', body=body))
    # 3) 快照新鲜度
    ts = db.execute('SELECT MAX(ts) FROM spot').fetchone()[0]
    if not ts:
        items.append(dict(level='error', title='实时快照为空', body='spot 表无数据，筛选/竞价不可用'))
    else:
        fresh_min = (datetime.datetime.now() - datetime.datetime.fromisoformat(ts)).total_seconds() / 60
        lv = 'ok' if fresh_min <= 30 else ('warn' if fresh_min <= 24 * 60 else 'error')
        items.append(dict(level=lv, title='实时快照新鲜度',
                          body=f'最近快照 {ts[:16].replace("T", " ")}（{fresh_min:.0f} 分钟前）'))
    # 4) 合成 bar
    if lt:
        syn = db.execute("SELECT COUNT(*) n FROM kline WHERE is_synthetic=1 AND date=?", (lt,)).fetchone()['n']
        if syn:
            # v4 降噪：盘中快照补写的合成 bar 属预期现象（次日被真实 bar 覆盖），降为 ok
            items.append(dict(level='ok', title='存在合成bar（O=H=L=C）',
                              body=f'{lt} 有 {syn} 只当日 bar 由快照补写，次日会被真实 bar 覆盖；该日结论标记为不可回测'))
    # 5) ETF 拆分跳变
    try:
        bad = datalayer.check_split_anomalies(db)
        if bad:
            items.append(dict(level='error', title='ETF/个股存在未复权跳变',
                              body='；'.join(f'{c} {d} {p:+.1f}%' for c, d, p in bad[:6])))
        else:
            items.append(dict(level='ok', title='复权连续性', body='近 250 日未检测到 >30% 的未复权跳变'))
    except Exception as e:
        items.append(dict(level='warn', title='复权检查失败', body=str(e)[:120]))
    # 6) 过期结论：只看「每只代码最新一条」结论的 data_date 是否早于最新交易日
    try:
        # 排除 superseded：已掉榜被标记的结论不是「活跃结论」，不计入过期统计。
        # 阈值用「上一交易日」：只有早于上一交易日才算过期。
        _ptd = _prev_trading_day(lt).isoformat() if lt else ''
        stale = db.execute(
            """SELECT COUNT(*) n FROM (SELECT code, data_date, superseded,
                  ROW_NUMBER() OVER (PARTITION BY code ORDER BY COALESCE(updated_at,created_at) DESC, id DESC) rn
               FROM conclusions WHERE substr(COALESCE(updated_at,created_at),1,10)=?) c
               WHERE rn=1 AND COALESCE(data_date,'')<? AND COALESCE(data_date,'')<>''
                 AND COALESCE(superseded,0)=0""",
            (today, _ptd)).fetchone()['n']
        if stale:
            items.append(dict(level='warn', title='今日结论使用了过期数据',
                              body=f'{stale} 条今天生成的结论数据日早于 {_ptd}，已标记 lookahead 且不计入回测'))
        elif _ptd:
            _n_ptd = db.execute(
                """SELECT COUNT(*) n FROM conclusions
                   WHERE substr(COALESCE(updated_at,created_at),1,10)=? AND data_date=?""",
                (today, _ptd)).fetchone()['n']
            if _n_ptd:
                items.append(dict(level='ok', title='今日结论数据日核对',
                                  body=f'今日补算上一交易日 {_ptd} 的结论 {_n_ptd} 条，该日数据已定稿，非前视'))
    except Exception:
        pass
    # 7) 因子/基准/快照的数据日门禁（v3：三路因子静默降级时页面必须能看到）
    # v4 降噪：上游 sina 指数日线 / eypai emo 在收盘后 16:00~19:30 陆续发布，
    # 交易日 15:00~19:30 内落后 1 个交易日属正常 → ok；窗口外须落后 ≥2 个交易日才 warn。
    _now = datetime.datetime.now()
    _in_release_window = (qdb.is_trading_day(today)
                          and (15, 0) <= (_now.hour, _now.minute) <= (19, 30))
    for _tbl, _label in (('bench_daily', '沪深300基准'), ('eypai_daily', '大盘情绪'),
                         ('sna_daily', '行业板块'), ('emo_daily', '情绪时序')):
        try:
            _d = db.execute(f'SELECT MAX(date) FROM {_tbl}').fetchone()[0]
            if _d and lt and str(_d)[:10] != lt:
                if _in_release_window:
                    items.append(dict(level='ok', title=f'{_label}数据落后（盘后发布窗口）',
                                      body=f'最新 {_d}，交易日 {lt}；上游 16:00~19:30 陆续发布，稍后重跑盘后批即可'))
                elif _trade_days_late(str(_d)[:10], lt) >= 2:
                    items.append(dict(level='warn', title=f'{_label}数据落后',
                                      body=f'最新 {_d}，交易日 {lt}（落后 {_trade_days_late(str(_d)[:10], lt)} 个交易日）'))
        except Exception:
            pass
    try:   # v3：全库 MAX(date) 与沪深300基准必须同一天，否则「最新交易日」可能被单只脏 bar 带动
        _bd = db.execute('SELECT MAX(date) FROM bench_daily').fetchone()[0]
        if _bd and lt and str(_bd)[:10] != lt:
            if _in_release_window:
                items.append(dict(level='ok', title='交易日基准与基准指数不一致（盘后发布窗口）',
                                  body=f'kline 最新 {lt}，沪深300最新 {_bd}；上游 16:00~19:30 陆续发布，稍后重跑盘后批即可'))
            elif _trade_days_late(str(_bd)[:10], lt) >= 2:
                items.append(dict(level='warn', title='交易日基准与基准指数不一致',
                                  body=f'kline 最新 {lt}，沪深300最新 {_bd}'))
    except Exception:
        pass
    try:   # 快照的「行情数据日」必须等于当前应有交易日
        _tgt = qdb.latest_bar_target()
        _bad_sp = [dict(r) for r in db.execute(
            'SELECT data_date, COUNT(*) n FROM spot GROUP BY 1').fetchall()
            if r['data_date'] and r['data_date'] != _tgt]
        if _bad_sp:
            _n_bad = sum(b['n'] for b in _bad_sp)
            _detail = '、'.join(f"{b['data_date']}({b['n']})" for b in _bad_sp[:3])
            if _n_bad <= 3:
                # v4 降噪：≤3 行视为停牌/退市残留，属正常
                items.append(dict(level='ok', title='快照数据日与应有交易日不一致（残留）',
                                  body=f'应有 {_tgt}；实际 {_detail}；共 {_n_bad} 行，视为停牌/退市残留'))
            else:
                items.append(dict(level='warn', title='快照数据日与应有交易日不一致',
                                  body=f'应有 {_tgt}；实际 {_detail}；共 {_n_bad} 行'))
    except Exception:
        pass
    errors = sum(1 for i in items if i['level'] == 'error')
    warns = sum(1 for i in items if i['level'] == 'warn')
    score = max(0, 100 - 25 * errors - 8 * warns)
    try:
        qdb.save_quality(db, today, items)
    except Exception:
        pass
    return items, score


# ---------------- 跑批 ----------------
def run_pipeline(session='postmarket', do_screen=True):
    db = qdb.get_conn()
    tid = None
    try:
        today = datetime.date.today().isoformat()
        tid = qdb.task_start(db, 'run_pipeline', f'session={session} screen={do_screen}')
        _log(f'=== 流水线启动 session={session} ===')
        try:
            datalayer.spot_snapshot(db, timeout=45)
        except Exception as e:
            _log(f'快照失败(忽略): {str(e)[:80]}')
        try:   # 关注池当日K线回填
            nb = datalayer.backfill_watch(db)
            if nb:
                _log(f'关注池K线回填: {nb} 只')
        except Exception as e:
            _log(f'关注池回填失败(忽略): {str(e)[:80]}')
        try:   # RS 固定清单 K 线补齐（保证 rs_rating 全域完整、跨实例可复现；增量早退）
            nu = datalayer.sync_rs_universe(db)
            if nu:
                _log(f'RS清单K线同步: {nu} 只')
        except Exception as e:
            _log(f'RS清单同步失败(忽略): {str(e)[:80]}')
        try:
            ne = datalayer.sync_eps(db)
            if ne:
                _log(f'EPS同步: {ne} 只')
        except Exception as e:
            _log(f'EPS同步失败(忽略): {str(e)[:80]}')
        sync_bench(db)
        try:
            nx = datalayer.sync_ext(db)
            if nx:
                _log(f'流通市值/换手率同步: {nx} 只')
        except Exception as e:
            _log(f'ext同步失败(忽略): {str(e)[:80]}')
        try:   # 概念成分（同花顺）盘后同步，失败不影响主流程
            _done = db.execute('SELECT COUNT(*) n FROM concept_member').fetchone()['n']
            if not _done:
                import concept_sync
                _nc, _nr = concept_sync.sync(db)
                _log(f'概念成分同步: {_nc} 个概念 / {_nr} 行')
        except Exception as _e:
            _log(f'概念成分同步失败(忽略): {str(_e)[:80]}')
        try:
            import eypai as eypai_mod
            if eypai_mod.sync(db):
                er = eypai_mod.get_latest(db)
                _log(f'鳄鱼罗盘: {er["date"]} 得分率{er["rate"]}% {er["state"]}')
        except Exception as e:
            _log(f'鳄鱼罗盘同步失败(忽略): {str(e)[:100]}')
        try:
            import eypai as eypai_mod
            ne = eypai_mod.sync_emo(db)
            _log(f'情绪时序+基差: {ne} 行')
        except Exception as e:
            _log(f'情绪时序同步失败(忽略): {str(e)[:100]}')
        try:
            import gelhon as gelhon_mod
            ng = gelhon_mod.sync(db)
            if ng:
                _log(f'暗盘魔方: {ng} 篇')
        except Exception as e:
            _log(f'暗盘魔方同步失败(忽略): {str(e)[:100]}')
        try:
            import gelhon as gelhon_mod
            ni = gelhon_mod.sync_industry(db)
            if ni:
                _log(f'A股行业板块: {ni} 个')
        except Exception as e:
            _log(f'A股行业板块同步失败(忽略): {str(e)[:100]}')
        try:
            import gelhon as gelhon_mod
            nm = gelhon_mod.sync_industry_members(db)
            _log(f'行业成分映射: +{nm} 只')
        except Exception as e:
            _log(f'行业成分映射失败(忽略): {str(e)[:100]}')
        datalayer.sync_watchlist(db)
        # v2.1：收盘后用腾讯 OHLC 定稿当日 bar（新浪 17~19 点才更新、东财不稳）
        try:
            nf = datalayer.finalize_today_from_tencent(db)
            if nf:
                _log(f'当日bar定稿: {nf} 只（腾讯OHLC）')
        except Exception as e:
            _log(f'当日bar定稿失败(忽略): {str(e)[:60]}')
        # 补当日 bar：自选 + 当日筛选候选（v1 只补自选，导致 screen 结论日期滞后一天 → 前视）
        patched = datalayer.patch_today_from_spot(db)
        if patched:
            _log(f'快照补当日bar: {patched} 只（标记为合成bar，次日自动覆盖）')
        dq, dq_score = data_quality_check(db)
        _log(f'数据体检: {dq_score}/100（{sum(1 for i in dq if i["level"]!="ok")} 项异常）')
        n_led = ledger_mod.check_day(db, qdb.latest_trade_date(db))
        _log(f'台账核对: 新增 {n_led} 行（T+1/T+5 固定周期）')
        # v2.2 修：picks / superseded 必须挂在「数据日」而不是「日历今天」。
        # 跨零点跑盘后批时（例如 12-10 凌晨分析 12-09 数据），旧代码会把 picks 记到 12-10，
        # 与 conclusions 的 12-09 脱节，且 superseded 标记永远命中 0 行。
        data_date = qdb.latest_trade_date(db) or today
        targets = [(c['code'], c['name'], c['category'], 'watchlist') for c in qdb.watchlist(db)]
        if do_screen:
            _log('全市场筛选...')
            picks = screener.screen(db, progress=_log)
            known = {t[0] for t in targets}
            qdb.clear_picks(db, data_date)
            for p in picks:
                qdb.save_pick(db, data_date, p['code'], p['name'], p['score'],
                              p.get('score_raw'), p.get('action'))
            # v2.2：当日掉出榜单的 screen 结论标记 superseded（不删数据、看板与决策不再引用）
            try:
                ns = qdb.mark_superseded(db, data_date, [p['code'] for p in picks])
                if ns:
                    _log(f'掉榜结论标记 superseded: {ns} 条')
            except Exception as e:
                _log(f'superseded 标记失败(忽略): {str(e)[:60]}')
            targets += [(p['code'], p['name'], 'stock', 'screen')
                        for p in picks if p['code'] not in known]
        # 预备池成员也走完整评估链路（LLM+因子+四色），
        # 入池条件=主榜门槛不过；结论 source='watchpool'，只作观察样本、不入 IC/台账正式统计
        try:
            _wp_codes = {t[0] for t in targets}
            for _m in ('watchpool', 'trendpool'):
                for p in screener.screen(db, mode=_m):
                    if p['code'] not in _wp_codes:
                        _wp_codes.add(p['code'])
                        targets.append((p['code'], p['name'], 'stock', 'watchpool'))
        except Exception as e:
            _log(f'预备池入分析池失败(忽略): {str(e)[:80]}')
        # v3：settings.holdings（真实持仓）必须并入分析池，否则跌破止损也不会重算/提示
        for _hc in _holdings_set(db):
            if _hc not in {t[0] for t in targets}:
                targets.append((_hc, '', 'stock', 'holding'))
        try:
            for r in qdb.sim_holding(db):
                if r['code'] not in {t[0] for t in targets}:
                    targets.append((r['code'], r['name'] or r['code'], 'stock', 'sim'))
        except Exception:
            pass
        # v4.3：当日盘中重筛给出的买入档票，盘后必须用「盘后因子」重算定稿。
        # 这些票可能已掉出盘后筛选top10、也不在自选/预备池，若不并入就会一直挂着盘中结论。
        # 以 source='rescreen_pm' 落一条 postmarket 结论，latest_conclusions 按 session
        # 优先级(postmarket>intraday)自动顶替盘中那份。
        try:
            _pm_codes = {t[0] for t in targets}
            for r in db.execute(
                    "SELECT DISTINCT code,name FROM conclusions WHERE date=? AND session='intraday' "
                    "AND level IN ('满仓猛干','轻仓尝试') AND COALESCE(superseded,0)=0",
                    (data_date,)).fetchall():
                if r['code'] not in _pm_codes:
                    _pm_codes.add(r['code'])
                    targets.append((r['code'], r['name'] or r['code'], 'stock', 'rescreen_pm'))
        except Exception as e:
            _log(f'盘中买入档并入盘后失败(忽略): {str(e)[:60]}')
        _log(f'本轮分析 {len(targets)} 只...')
        ok = 0
        for code, name, cat, src in targets:
            try:
                a = score_and_level(db, code, name, cat, session=session, source=src)
                if not a:
                    continue
                save_analysis(db, a, session, src)
                ok += 1
                z = a['zones']
                _log(f"{name or code}: {a['level']} | {a['action']} | 原始{a['features']['score_raw']} "
                     f"综合{a['features']['score_adj']} {a['basalt'].get('view')}/"
                     f"{int(a['basalt'].get('confidence') or 0)} 买{z['buy_lo']}~{z['buy_hi']} "
                     f"盈{z['tp1']} 损{z['sl']} 赔率{z['rr_now']}")
            except Exception:
                _log(f'{code} 分析异常:\n{traceback.format_exc()[-400:]}')
        dq, dq_score = data_quality_check(db)
        STATE['last_run'] = dict(time=datetime.datetime.now().isoformat(), session=session,
                                 n=ok, dq_score=dq_score)
        _log(f'=== 流水线完成：分析 {ok} 只，数据体检 {dq_score}/100 ===')
        qdb.task_finish(db, tid, 'done', '', f'n={ok}')
    except Exception as e:
        STATE['last_error'] = str(e)[:300]
        _log(f'流水线异常终止: {e}')
        if tid:
            try:
                qdb.task_finish(db, tid, 'error', str(e))
            except Exception:
                pass
    finally:
        try:
            db.close()
        except Exception:
            pass
        STATE['running'] = False
        STATE['started_at'] = None


def _run_bg(session, do_screen):
    STATE['running'] = True
    STATE['started_at'] = datetime.datetime.now().isoformat(timespec='seconds')
    threading.Thread(target=run_pipeline, args=(session, do_screen), daemon=True).start()


# ---------------- 应用 ----------------
@asynccontextmanager
async def lifespan(app):
    db = qdb.get_conn()
    try:
        cnt = db.execute('SELECT COUNT(*) c FROM codes').fetchone()['c']
        if cnt == 0:
            for code, name, cat in DEFAULT_WATCH:
                qdb.add_code(db, code, name, cat)
            _log('首次启动：种入默认自选 8 只')
        _log(f'QuantDesk {engine.VERSION} 就绪：手动跑批（盘前/盘后各点一次，无自动调度）')
    finally:
        db.close()
    yield


app = FastAPI(title='QuantDesk', version=engine.VERSION, lifespan=lifespan)


@app.middleware('http')
async def _api_no_store(request, call_next):
    """API 响应禁止浏览器/代理缓存：数据类 GET 每次必须拿最新，避免旧缓存冒充新口径"""
    resp = await call_next(request)
    p = request.url.path
    if p.startswith('/api/') or p.startswith('/static/') or p in ('/', '/index.html'):
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate'
    return resp
app.mount('/static', StaticFiles(directory=os.path.join(BASE, 'static')), name='static')


@app.get('/')
def index():
    # index.html 用 no-cache：用缓存前必须 revalidate。
    p = os.path.join(BASE, 'static', 'apple', 'index.html')
    html = open(p, encoding='utf-8').read()
    html = html.replace('__V__', _asset_ver())
    return Response(html, media_type='text/html', headers={'Cache-Control': 'no-cache'})


@app.get('/sw.js')
def service_worker():
    # Service Worker 必须托管在根作用域才能控制整站导航/API。
    p = os.path.join(BASE, 'static', 'apple', 'sw.js')
    js = open(p, encoding='utf-8').read()
    return Response(js, media_type='application/javascript',
                    headers={'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/'})


def _asset_ver():
    """静态资源版本号：目录内容指纹，改一次换一次 URL，彻底杜绝磁盘缓存冻结旧代码"""
    import hashlib
    d = os.path.join(BASE, 'static', 'apple')
    h = hashlib.md5()
    for fn in sorted(os.listdir(d)):
        fp = os.path.join(d, fn)
        st = os.stat(fp)
        h.update(f'{fn}:{st.st_mtime_ns}:{st.st_size}'.encode())
    return h.hexdigest()[:10]


def _cache_path(name):
    return os.path.join(BASE, 'data', f'cache_{name}.json')


def _cache_get(name):
    try:
        with open(_cache_path(name), encoding='utf-8') as fp:
            d = json.load(fp)
        if d.get('date') != datetime.date.today().isoformat():
            return None
        # v2.2：口径升级后旧缓存必须失效，否则页面会显示上个版本的阈值/字段
        if d.get('ver') != engine.VERSION:
            return None
        return d
    except Exception:
        return None


def _cache_put(name, data):
    try:
        data['date'] = datetime.date.today().isoformat()
        data['ver'] = engine.VERSION
        with open(_cache_path(name), 'w', encoding='utf-8') as fp:
            json.dump(data, fp, ensure_ascii=False)
    except Exception:
        pass


# 进程内轻量 TTL 缓存：给"每次都要外网请求/重计算但数据短时不变"的接口用。
# 与磁盘 _cache_get/put 的区别：内存、按秒过期、不落盘、不按版本失效（进程重启即清空）。
_MEM_CACHE = {}
_MEM_LOCK = threading.Lock()


def _mem_cache_get(key, ttl):
    with _MEM_LOCK:
        item = _MEM_CACHE.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > ttl:
        return None
    return val


def _mem_cache_put(key, val):
    with _MEM_LOCK:
        _MEM_CACHE[key] = (time.time(), val)


@app.get('/healthz')
def healthz():
    """存活/依赖探测（v1 没有；跑批卡死只能靠人肉发现）"""
    out = dict(ok=True, version=engine.VERSION, running=STATE['running'],
               started_at=STATE['started_at'])
    try:
        with qdb.db_ctx() as db:
            out['db'] = True
            out['latest_bar'] = qdb.latest_trade_date(db)
            out['spot_ts'] = db.execute('SELECT MAX(ts) FROM spot').fetchone()[0]
            r = db.execute("SELECT status, started_at FROM task_runs ORDER BY id DESC LIMIT 1").fetchone()
            out['last_task'] = dict(r) if r else None
    except Exception as e:
        out.update(ok=False, db=False, db_error=str(e)[:200])
    # v4：多通道探活（带缓存）；LLM 不可用不再拖垮 healthz——公式兜底保证服务可用
    try:
        out['basalt'] = basalt_brain.probe_cached()  # healthz 只读缓存，绝不被 LLM 探活阻塞
    except Exception:
        out['basalt'] = False
    if STATE['running'] and STATE['started_at']:
        try:
            mins = (datetime.datetime.now() - datetime.datetime.fromisoformat(STATE['started_at']))\
                .total_seconds() / 60
            out['running_minutes'] = round(mins, 1)
            if mins > 45:
                out['ok'] = False
                out['warning'] = '跑批超过 45 分钟，疑似卡死：可 POST /api/run/reset 复位'
        except Exception:
            pass
    # v2.3 专家团：LLM 通道状态注记（离线时评分仍可用，公式兜底）
    out['llm_note'] = ('LLM通道在线' if out.get('basalt') else
                       'LLM通道离线·公式兜底(评分仍可用)')
    return JSONResponse(out)


@app.get('/api/llm')
def llm_status():
    """LLM 通道状态（脱敏，不回 Key）"""
    return JSONResponse(basalt_brain.describe())


@app.get('/api/llm/config')
def llm_config_get():
    """设置页回填：当前通道地址/模型/是否已填 Key/当前模式(llm|formula)。"""
    return JSONResponse(basalt_brain.config_view())


@app.post('/api/llm/config')
def llm_config_set(body: dict = Body(default={})):
    """保存 LLM 配置并热重载（无需重启服务）。

    url / api_key / model 任意一项留空 = 关闭 LLM，全部结论改由本地公式算法产出。
    """
    url = str(body.get('url') or '').strip()
    model = str(body.get('model') or '').strip()
    key = str(body.get('api_key') or '').strip()
    # 只填了一半（有 url 没 model，或反之）→ 拒绝，避免半配置状态空转
    if bool(url) != bool(model):
        return JSONResponse(dict(ok=False, msg='API 地址与模型名称需同时填写，或同时留空'),
                            status_code=400)
    if url and not url.lower().startswith(('http://', 'https://')):
        return JSONResponse(dict(ok=False, msg='API 地址需以 http:// 或 https:// 开头'),
                            status_code=400)
    ok, msg = basalt_brain.save_config(url=url, api_key=key, model=model,
                                       enabled=bool(url and model))
    if not ok:
        return JSONResponse(dict(ok=False, msg=msg), status_code=500)
    view = basalt_brain.config_view()
    _log(f"LLM 配置已更新: mode={view['mode']} url={url or '(空)'} model={model or '(空)'}")
    return JSONResponse(dict(ok=True, msg='', config=view))


@app.post('/api/llm/test')
def llm_test():
    """真发一次最小请求，确认 Key/模型可用"""
    if not basalt_brain.is_configured():
        return JSONResponse(dict(ok=False, model=None,
                                 error='未配置 LLM：当前为本地公式算法模式（如需大模型请在下方填写地址/密钥/模型）',
                                 reply='', seconds=0))
    t0 = time.time()
    txt, model, err = basalt_brain.chat_text(
        [{'role': 'system', 'content': '只输出 JSON，不要其他文字。'},
         {'role': 'user', 'content': '输出 {"ok":1}'}], max_tokens=64, timeout=30)
    return JSONResponse(dict(ok=bool(txt.strip()), model=model,
                             error=None if txt.strip() else (err or '空回复'),
                             reply=txt[:200], seconds=round(time.time() - t0, 2)))


@app.get('/api/dataquality')
def dataquality_api():
    # 性能：全库质量扫描 ~0.8s，数据按日变化，缓存 300s
    cached = _mem_cache_get('dataquality', 300)
    if cached is not None:
        return JSONResponse(cached)
    with qdb.db_ctx() as db:
        items, score = data_quality_check(db)
    out = dict(items=items, score=score, at=datetime.datetime.now().isoformat(timespec='seconds'))
    _mem_cache_put('dataquality', out)
    return JSONResponse(out)


def _stock_meta(db, codes):
    """按代码批量取行情/特征元数据：现价/涨幅(spot) + 量比/60日位置/买区/止损/止盈/分数/四色(最新结论+features)。缺项=None。"""
    out = {}
    codes = [c for c in codes if c]
    if not codes:
        return out
    ph = ','.join('?' * len(codes))
    sp = {r[0]: (r[1], r[2]) for r in db.execute(f"SELECT code, price, pct FROM spot WHERE code IN ({ph})", codes)}
    cc = {}
    for c in qdb.latest_conclusions(db):
        if c['code'] in set(codes):
            cc[c['code']] = c
    for code in codes:
        s = sp.get(code)
        c = cc.get(code)
        feats = {}
        if c:
            try:
                feats = json.loads(c.get('features') or '{}')
            except Exception:
                pass
        p60 = feats.get('pos_in_60d')
        out[code] = dict(
            px=s[0] if s else None, pct=s[1] if s else None,
            vr=feats.get('vol_ratio'),
            pos60=round(p60 * 100, 1) if p60 is not None else None,
            zone_lo=c.get('buy_lo') if c else None, zone_hi=c.get('buy_hi') if c else None,
            sl=c.get('sl') if c else None, tp1=c.get('tp1') if c else None,
            score=c.get('score_raw') if c else None, level=c.get('level') if c else None)
    return out


def _attach_stock_meta(db, rows):
    """就地给 rows 每个带 code 的 dict 挂 m=<元数据>。"""
    codes = [r.get('code') for r in rows if isinstance(r, dict) and r.get('code')]
    meta = _stock_meta(db, codes)
    for r in rows:
        if isinstance(r, dict):
            r['m'] = meta.get(r.get('code'))
    return rows


@app.get('/api/overview')
def overview():
    # 进程内短缓存（15s）：仪表盘首屏要等 N+1 概念查询 ~0.38s，
    # 短时间内重复进页面直接命中，消除"汇总今日数据"的等待感。
    _cached = _mem_cache_get('overview', 15)
    if _cached is not None:
        return JSONResponse(copy.deepcopy(_cached))
    with qdb.db_ctx() as db:
        # v4.1：结论看板只展示当前引擎版本的最新结论，避免旧 v3/v4.0 的“轻仓/满仓”混进 KPI
        # （旧结论仍保留在库里；交易决策接口本来就只认当前版本）。v4.0 原注释为展示旧版本。
        _all_concls = qdb.latest_conclusions(db)
        concls = [c for c in _all_concls if (c.get('engine_version') or '') == engine.VERSION]
        _codes = [c['code'] for c in concls]
        # name 也一并取：筛选出的票在 conclusions 表里 name 常为空，前端 nameOf 会退回显示代码。
        # 用 spot.name 兜底，避免「买入信号」等卡片名称列全是 6 位代码。
        _sp = {r[0]: (r[1], r[2], r[3]) for r in db.execute(
            "SELECT code, price, pct, name FROM spot WHERE code IN (%s)" % ','.join('?' * len(_codes)), _codes)} if _codes else {}
        # v4.1 名称兜底：v4 把票名改为各页自解析，但 watchpool/holding 来源的结论 name 为空，
        # 前端 nameOf() 只能显示代码。这里用 spot.name 给空名字兜底（spot 覆盖全市场，可靠）。
        _sp_name = {r[0]: r[1] for r in db.execute(
            "SELECT code, name FROM spot WHERE code IN (%s) AND name IS NOT NULL AND name<>''" % ','.join('?' * len(_codes)), _codes)} if _codes else {}
        lt = qdb.latest_trade_date(db)
        dq = qdb.latest_quality(db)
        # v4.0：regime 市场温度/炸板率在结论循环前先算一次——旧结论 features 里没有这两个字段，
        # 现算 allowed_bands / resonance 时必须注入，否则环境项（regime）看不到。
        try:
            import market_temp as _mt2
            _mtv2 = _mt2.compute(db)
        except Exception:
            _mtv2 = None
        # v4.1：盘中温度参考值（今日实时spot现算，仅供展示；regime 判定仍用上面的正式温度）
        try:
            _mti = _mt2.compute_intraday(db)
        except Exception:
            _mti = None
        _tmin2 = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
        _zmin2 = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
        for c in concls:
            try:
                feats = json.loads(c.get('features') or '{}')
            except Exception:
                feats = {}
            # v4.1 名称兜底：空名字用 spot.name 填，避免前端只显示代码
            if not (str(c.get('name') or '').strip()):
                c['name'] = _sp_name.get(c['code']) or c['code']
            fac = feats.get('factors') or {}
            c['factors'] = dict(mkt=c.get('mkt_adj'), ind=c.get('ind_adj'), rs=c.get('rs_adj'),
                                why=fac.get('why') or [])
            c['zones'] = dict(buy_lo=c.get('buy_lo'), buy_hi=c.get('buy_hi'),
                              tp1=c.get('tp1'), tp2=c.get('tp2'), sl=c.get('sl'),
                              rr_now=c.get('rr_now'), rr_zone=c.get('rr_zone'),
                              action=c.get('action'))
            # v3.3：最高容忍买价（买区上沿+1%）与赔率星级；rr_zone 缺失时用 rr_now 兜底
            c['max_chase'] = engine.max_chase_px(c.get('buy_hi'))
            c['rr_stars'] = engine.rr_stars(c.get('rr_zone') if c.get('rr_zone') is not None else c.get('rr_now'))
            _p = _sp.get(c['code'])
            c['px'] = _p[0] if _p else None
            c['pct'] = _p[1] if _p else None
            # 名称兜底：conclusions.name 为空时用 spot.name（去掉显示用的空格，如「盐 田 港」）
            if not (c.get('name') or '').strip() and _p and _p[2]:
                c['name'] = str(_p[2]).replace(' ', '').strip()
            c['vr'] = feats.get('vol_ratio')
            _p60 = feats.get('pos_in_60d')
            c['pos60'] = round(_p60 * 100, 1) if _p60 is not None else None
            c['data_stale'] = 1 if (lt and c.get('date') and c['date'] < lt) else 0
            c['engine_version'] = c.get('engine_version') or feats.get('engine_version') or 'v1'
            c['engine_mismatch'] = 1 if c['engine_version'] != engine.VERSION else 0
            c['lookahead'] = int(c.get('lookahead') or 0)
            # v4.0：把 regime 注入 feats（旧结论的 features 存的是当时值；缺失则用当前值补齐）
            if _mtv2:
                if feats.get('market_temp') is None and _mtv2.get('score') is not None:
                    feats['market_temp'] = _mtv2.get('score')
                if feats.get('zbr') is None and _mtv2.get('zbr') is not None:
                    feats['zbr'] = _mtv2.get('zbr')
            # v4.1：把当前 settings 的 regime 阈值注入，allowed_bands/is_overheat 才与筛选同口径
            feats['regime_temp_min'] = _tmin2
            feats['regime_zbr_min'] = _zmin2
            # v2.2：共振明细与信心档位（旧结论的 features 里没有就按当前特征现算）
            try:
                c['resonance'] = feats.get('resonance') or engine.resonance(feats)
                c['pos_detail'] = feats.get('pos_detail') or engine.position_breakdown(feats)
                ab = engine.allowed_bands(feats)
                c['conf_band'] = [ab['lo'], ab['hi']]
                c['conf_bands'] = ab['bands']
                c['conf_band_reason'] = ab['reason']
                if feats.get('conf_offband') is not None:
                    c['conf_offband'] = int(feats.get('conf_offband') or 0)
                else:
                    c['conf_offband'] = engine.conf_offband(feats, c.get('confidence') or 0)
            except Exception:
                c['resonance'] = None
                c['conf_band'] = None
                c['conf_bands'] = None
                c['conf_offband'] = 0
            try:   # v3：过热标记（统一 engine.is_overheat，供前端「满仓闸门已过但过热降档」文案）
                c['overheat'] = 1 if engine.is_overheat(feats)[0] else 0
            except Exception:
                c['overheat'] = 0
            try:   # 动态回踩线/极限位（价格与MA10收敛点）
                c['pullback_floor'] = feats.get('pullback_floor') or engine.pullback_floor(feats)
                c['buy_lo_dyn'] = engine.dynamic_buy_lo(feats, c.get('close_px') or feats.get('close'))
            except Exception:
                c['pullback_floor'] = None
                c['buy_lo_dyn'] = None
            # v4.0：EPS 软加分已移除（与 screener 同步）；保留键返回 0，前端 216 行按 falsy 不渲染
            c['eps_bonus'] = 0
        picks = qdb.get_picks(db)
        # v4.1 审计补丁：只展示「最新交易日」的 picks；若最新 kline 日尚未跑出 v4.1 榜单
        # （例如 regime 不通过主榜应为空），不得把前一日的 v3/v4.0 旧 picks 当今日榜单展示。
        if picks and picks[0].get('date') != lt:
            picks = []
        # v4.1 名称兜底：picks 空名字同样用 spot.name 填充
        for p in picks:
            if not (str(p.get('name') or '').strip()):
                p['name'] = _sp_name.get(p['code']) or p['code']
        try:   # v3：行业（申万一级近似）随榜单/结论下发，方便按行业挑票
            _imap = qdb.industry_map(db, [c['code'] for c in concls] + [p['code'] for p in picks])
            for c in concls:
                c['industry'] = _imap.get(c['code'])
            for p in picks:
                p['industry'] = _imap.get(p['code'])
            try:
                import concepts as _cp
                for c in concls:
                    c['concepts'] = _cp.labels_of(db, c['code'])
                for p in picks:
                    p['concepts'] = _cp.labels_of(db, p['code'])
            except Exception:
                pass
        except Exception:
            pass
        # v3.2：eypai 市场温度/主线行业/风险标签（纯展示 + 环境闸门）
        # v4.0：_mtv2 已在上方（concls 循环前）计算过，这里直接复用
        try:
            import risk_tags as _rt
            _risk = _rt.build(db)
        except Exception:
            _risk = []
        _mainline = None
        try:
            import eypai as _ey
            _mlraw = _ey.get_ext(db, 'mainline') or {}
            if isinstance(_mlraw, dict) and _mlraw:
                _ss = [x for x in (_mlraw.get('sectors') or [])
                       if str(x.get('tier') or '').upper() in ('S', 'A')][:10]
                _mainline = dict(date=_mlraw.get('date'), market=_mlraw.get('market'),
                                 sectors=[dict(name=x.get('name'), tier=x.get('tier'))
                                          for x in _ss],
                                 concepts=[dict(name=x.get('name'), pct=x.get('change_pct'))
                                           for x in (_mlraw.get('concept_hot') or [])[:5]])
        except Exception:
            _mainline = None
        warn = [i for i in dq if i['level'] in ('error', 'warn')]
        notice = '；'.join(f'{i["title"]}' for i in warn[:3]) if warn else ''
        _payload = dict(
            conclusions=concls, watchlist=qdb.watchlist(db), picks=picks,
            market_temp=_mtv2, market_temp_intraday=_mti, mainline=_mainline, risk_tags=_risk,
            colors=engine.LEVEL_COLORS, running=STATE['running'], started_at=STATE['started_at'],
            last_run=STATE['last_run'], log=STATE['log'][-30:],
            latest_trade_date=lt, data_quality=dq, risk_notice=notice,
            engine_version=engine.VERSION)
        _mem_cache_put('overview', _payload)
        return JSONResponse(_payload)


@app.get('/api/divergence')
def divergence_api(codes: str = ''):
    """价量背离 7 因子只读诊断（不进评分/不改档位/不创设买点）。
    codes: 逗号分隔的 6 位代码；留空则用默认标的集（自选∪筛选榜）。"""
    want = [c.strip() for c in codes.split(',') if c.strip().isdigit() and len(c.strip()) == 6] if codes else []
    try:
        # 性能：compute 需读面板+滚动计算 ~0.6s；结果缓存 120s（当日K线不变）， thereafter 近乎瞬时
        import copy
        full = _mem_cache_get('divergence_full', 120)
        if full is None:
            with qdb.db_ctx() as db:
                # 始终用默认标的集算横截面分位（小样本 rank 会退化成 0），再按需过滤返回
                full = divergence_mod.compute(db, codes=None)
            _mem_cache_put('divergence_full', full)
        res = copy.deepcopy(full)   # 深拷贝：过滤 rows 不污染缓存里的全量
        if want:
            wset = set(want)
            res['rows'] = [r for r in res['rows'] if r['code'] in wset]
            res['filtered'] = True
        return JSONResponse(res)
    except Exception as e:
        return JSONResponse(dict(date='', universe=0, rows=[], err=str(e)[:200], version=divergence_mod.VERSION))


@app.get('/api/kline/{code}')
def kline(code):
    if not (code.isdigit() and len(code) == 6):
        return JSONResponse(dict(kline=[], features=None, error='代码需为 6 位数字'), status_code=400)
    with qdb.db_ctx() as db:
        # v2.2 修：指标（52周位置/年内倍数/hi250）需要 250 根，之前这里只取 200 根，
        # 导致详情弹窗的位置拆解与打分口径不一致（603305 显示 29.7%，实际打分用 19.4%）。
        kl_all = qdb.get_kline(db, code, 400)
        f = engine.compute_features(kl_all) if kl_all else None
        kl = kl_all[-200:]
        if f:
            try:
                f['rs'] = rs_rating(db, code)
            except Exception:
                pass
            try:
                f['industry'] = qdb.industry_of_code(db, code)
            except Exception:
                pass
            try:
                import concepts as _cp
                f['concepts'] = _cp.labels_of(db, code)
            except Exception:
                pass
            try:
                # v4.0：regime（温度/炸板率）先注入，resonance / conf_band 才能识别环境项
                import market_temp as _mt3
                _mtv3 = _mt3.compute(db)
                if _mtv3.get('score') is not None:
                    f['market_temp'] = _mtv3.get('score')
                if _mtv3.get('zbr') is not None:
                    f['zbr'] = _mtv3.get('zbr')
            except Exception:
                pass
            try:
                f['regime_temp_min'] = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
                f['regime_zbr_min'] = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
            except Exception:
                pass
            try:
                f['resonance'] = engine.resonance(f)
                f['pos_detail'] = engine.position_breakdown(f)
                f['conf_band'] = engine.confidence_band(f)
            except Exception:
                pass
            try:
                f['factors'] = compute_factors(db, code)
            except Exception:
                pass
    return JSONResponse(dict(kline=kl, features=f))


@app.get('/api/auction')
def auction_api(refresh: int = 0):
    if not refresh:
        c = _cache_get('auction')
        if c:
            with qdb.db_ctx() as db:
                _attach_stock_meta(db, c.get('rows') or [])
            c['window_ok'] = auction_mod.in_window()
            c['window_msg'] = auction_mod.window_msg()
            return JSONResponse(dict(c, cached=True))
        return JSONResponse(dict(rows=[], now='', window_ok=False, window_msg='今日尚未拉取竞价快照',
                                 sentiment=None, cached=False))
    with qdb.db_ctx() as db:
        try:
            rows, sentiment = auction_mod.check_auction(db)
        except Exception as e:
            rows, sentiment = [dict(code='-', verdict='异常', note=str(e)[:100])], None
        _attach_stock_meta(db, rows)
        out = dict(rows=rows, sentiment=sentiment,
                   window_ok=auction_mod.in_window(), window_msg=auction_mod.window_msg(),
                   now=datetime.datetime.now().strftime('%H:%M'))
    if out.get('rows') and all(r.get('verdict') != '异常' for r in out['rows']):
        # v7：拿到有效数据就缓存。_cache_get 按日期校验，隔夜自动失效，
        # 不会把隔夜结果当盘中依据；但非竞价时段刷新后切走再回来仍能看到当天快照。
        # window_ok / window_msg 在读取缓存时会按当前时刻重算，提示是否竞价时段。
        _cache_put('auction', out)
    return JSONResponse(dict(out, cached=True))


@app.get('/api/reassess')
def reassess_api(refresh: int = 0):
    import reassess as reassess_mod
    if not refresh:
        c = _cache_get('reassess')
        if c:
            with qdb.db_ctx() as db:
                _attach_stock_meta(db, c.get('rows') or [])
                _hold_rows = _build_holding_rows(db)
            c['window_ok'] = reassess_mod.in_window()
            c['window_msg'] = reassess_mod.window_msg()
            return JSONResponse(dict(c, holding_rows=_hold_rows, cached=True))
        # 空响应 vr_thr 用派生阈值（与 reassess 模块同源）。
        with qdb.db_ctx() as _db:
            _vrs = qdb.get_number(_db, 'reassess_vr_thr', 1.0)
        _vr_ok = _vr_clamp(_vrs)
        with qdb.db_ctx() as _dbh:
            _hold_rows0 = _build_holding_rows(_dbh)
        return JSONResponse(dict(rows=[], holding_rows=_hold_rows0, at='', vr_thr=round(_vr_ok, 2), window_ok=False,
                                 window_msg='今日尚未评估', cached=False))
    with qdb.db_ctx() as db:
        try:
            rep = reassess_mod.reassess_all(db)
        except Exception as e:
            with qdb.db_ctx() as _db2:
                _vrs2 = qdb.get_number(_db2, 'reassess_vr_thr', 1.0)
            rep = dict(rows=[], at='', vr_thr=round(_vr_clamp(_vrs2), 2),
                       err=str(e)[:200])
    with qdb.db_ctx() as db:
        _attach_stock_meta(db, rep.get('rows') or [])
    rep['window_ok'] = reassess_mod.in_window()
    rep['window_msg'] = reassess_mod.window_msg()
    with qdb.db_ctx() as _dbh2:
        _hold_rows2 = _build_holding_rows(_dbh2)
    rep['holding_rows'] = _hold_rows2   # 持仓应对实时算；注意下面 _cache_put 会把它写进缓存，读取时会被实时覆盖
    if rep.get('rows') and not rep.get('err'):      # 异常结果不落缓存，避免当天一直显示异常
        # v7：拿到有效评估就缓存。_cache_get 按日期校验，隔夜自动失效；
        # window_ok / window_msg 读取时按当前时刻重算，非时段会提示仅供参考。
        _cache_put('reassess', rep)
    return JSONResponse(dict(rep, cached=True))


def _live_px_overwrite(out):
    """重筛表实时现价覆写（缓存重筛的现价会过期）。
    腾讯批量报价一次 HTTP 拉全部代码的现价+昨收，重算涨幅；失败保留原值。"""
    rows = (out or {}).get('rows') or []
    if not rows:
        return out
    import urllib.request as _ur
    syms = []
    for r in rows:
        c = str(r.get('code') or '')
        if len(c) == 6:
            syms.append(datalayer.market_prefix(c) + c)
    if not syms:
        return out
    try:
        url = 'https://qt.gtimg.cn/q=' + ','.join(syms)
        req = _ur.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        txt = _ur.urlopen(req, timeout=8).read().decode('gbk', 'ignore')
        live = {}
        for s in syms:
            i = txt.find('v_' + s + '="')
            if i < 0:
                continue
            seg = txt[i + len(s) + 4: txt.find('"', i + len(s) + 4)]
            f = seg.split('~')
            if len(f) > 4:
                try:
                    cur, prev = float(f[3]), float(f[4])
                    if cur > 0 and prev > 0:
                        _pxs = f[30] if len(f) > 30 else ''
                        _pxts = (_pxs[8:10] + ':' + _pxs[10:12] + ':' + _pxs[12:14]) if len(_pxs) >= 14 else ''
                        live[s[2:]] = (cur, round((cur / prev - 1) * 100, 2), _pxts)
                except Exception:
                    pass
        for r in rows:
            v = live.get(str(r.get('code') or ''))
            if v:
                # 缓存里的 px 即 action 判定时的价格；覆盖前存为 sig_px，
                # 供前端标注"现价可买"信号对应的判定价，避免拿旧信号在新价位下单。
                if r.get('sig_px') is None and r.get('px'):
                    r['sig_px'] = r['px']
                r['px'], r['pct'] = v[0], v[1]
                if len(v) > 2 and v[2]:
                    r['px_ts'] = v[2]   # 现价时间（腾讯实时报价），供前端标注价格新鲜度
        # v4.0：覆写现价后统一走 signals.price_verdict 重算（gates_ok=False，保守）；
        # 仅在判定给出「止损/越上沿/买区上半部(赔率偏低)」问题时降档并追加说明，
        # 买区下半部(位置<=0.5，赔率占优)不动。
        for r in rows:
            px = r.get('px')
            if not px:
                continue
            _v = signals.price_verdict(r.get('level'), px,
                                       buy_lo=r.get('buy_lo'), buy_hi=r.get('buy_hi'),
                                       sl=r.get('sl'), tp1=r.get('tp1'),
                                       pct=r.get('pct') or 0, gates_ok=False)
            _tag = _v['tag']
            if _tag not in ('stop', 'over_buy', 'zone_weak'):
                continue
            r['level'] = _v['verdict']
            r['action'] = _v['action']
            r['sig_px'] = px   # action 已按实时价重判，判定价同步更新
            det = r.get('detail') or ''
            if _tag == 'stop':
                if '破止损' not in det:
                    r['detail'] = det + f' · ⛔实时现价{px}破止损{r.get("sl")}'
            elif _tag == 'over_buy':
                if '越买区上沿' not in det:
                    r['detail'] = det + f' · ⚠实时现价{px}越买区上沿{r.get("buy_hi")}，反转不追高，降为观望'
            else:
                if '买区上半部' not in det:
                    _zp = signals.zone_pos(px, r.get('buy_lo'), r.get('buy_hi')) * 100
                    _why = f'买区上半部({_zp:.0f}%)，赔率偏低'
                    _tail = ('封顶轻仓（与再评估同口径）' if r.get('level') == '轻仓尝试'
                             else '不构成买入档，转观望（与再评估同口径）')
                    r['detail'] = det + f' · ⚠{_why}，{_tail}'
    except Exception:
        pass
    return out


@app.get('/api/rescreen')
def rescreen_api(refresh: int = 0):
    """盘中重筛：当日重跑筛选 + 深析（与盘后同口径的 score_and_level）"""
    today = datetime.date.today().isoformat()
    if not refresh:
        c = _cache_get('rescreen')
        if c:
            return JSONResponse(dict(_live_px_overwrite(c), cached=True))
        return JSONResponse(dict(rows=[], at='', date=today, bar_date=None, cached=False))
    # v2.4：盘中重筛 TTL 150s——refresh=1 时缓存文件 150s 内写过则直接复用，不重跑
    try:
        _cp = _cache_path('rescreen')
        if os.path.exists(_cp) and (time.time() - os.path.getmtime(_cp)) < 150:
            c = _cache_get('rescreen')
            if c:
                _log('盘中重筛：150s 内缓存复用')
                return JSONResponse(dict(_live_px_overwrite(c), cached=True))
    except Exception:
        pass
    with qdb.db_ctx() as db:
        bar_date = qdb.latest_trade_date(db)
        try:  # 盘中重筛前先刷全市场快照（涨幅/现价必须是当日实时）
            # min_interval=300：5 分钟内不重复拉全市场（同时段同交易日才复用，见 datalayer.spot_snapshot）
            datalayer.spot_snapshot(db, timeout=45, min_interval=300)
            _log('盘中重筛：全市场快照已刷新')
        except Exception as e:
            _log(f'盘中重筛快照刷新失败(用旧快照): {str(e)[:60]}')
        _now = datetime.datetime.now()
        _intraday = _auto_session(_now) == 'intraday'
        if _intraday:
            # 盘中当日 bar 均非 final，backfill_watch 逐只走新浪拉当日K线（实测约234s），
            # 且盘中数据本不完整（收盘后 finalize 会覆盖）→ 纯浪费，跳过；盘后 run_pipeline 仍回填
            _log('盘中重筛：跳过K线回填(收盘后统一回填)')
        else:
            try:   # 关注池当日K线回填，体检覆盖率不再红灯
                nb = datalayer.backfill_watch(db)
                if nb:
                    _log(f'盘中重筛：关注池K线回填 {nb} 只')
            except Exception:
                pass
        try:  # 盘中重筛前先把当日 bar 定稿（修 603486 这类当日 bar 还是 09:55 合成 bar 的过期数据）
            datalayer.finalize_today_from_tencent(db)
        except Exception as e:
            _log(f'盘中重筛：当日bar定稿失败(用旧数据): {str(e)[:60]}')
        try:
            # 盘中重筛：用实时价补当日bar重算因子，让RSI/位置/ATR跟上盘中现价（避免因子停昨天）
            picks = screener.screen(db, live_features=True)
        except Exception as e:
            return JSONResponse(dict(rows=[], at='', date=today, err=str(e)[:200], cached=True))
        latest = db.execute('SELECT MAX(date) d FROM screen_picks').fetchone()
        latest = latest['d'] if latest else None
        dupset = set()
        if latest:
            dupset = {r['code'] for r in db.execute(
                'SELECT code FROM screen_picks WHERE date=?', (latest,))}
        import concurrent.futures as _cf

        # 重筛=盘中口径，量能阈值与盘中重估一致
        try:
            import market_temp as _mt3
            _mtv_r = _mt3.compute(db)
            _temp_v = _mtv_r.get('score')
            _zbr_v = _mtv_r.get('zbr')
        except Exception:
            _temp_v, _zbr_v = None, None
        try:
            import live_market as _lm3x
            _live_idx = (_lm3x.index_now() or {}).get('pct')
        except Exception:
            _live_idx = None
        _vr_set = qdb.get_number(db, 'reassess_vr_thr', 1.0)
        _vr_ok = _vr_clamp(_vr_set)
        _vr_strong = round(_vr_ok * 1.5, 2)

        def _deep(p):
            out = dict(code=p['code'], name=p['name'], score=round(p['score'], 1),
                       px=p.get('price'), pct=round(p['pct'], 2), dup=int(p['code'] in dupset),
                       level='观望', action='', view='', conf=None, risk=None,
                       buy_lo=None, buy_hi=None, sl=None, tp1=None, rr_now=None,
                       score_raw=None, score_adj=None, rationale='', detail='')
            out['detail'] = _build_detail(p, flags_vol=True)
            try:
                d2 = qdb.get_conn()
                _thr_full = qdb.get_number(d2, 'thr_full_score', 25)
                _thr_full_rr = qdb.get_number(d2, 'thr_full_rr', 0.30)
                a = None
                try:
                    a = score_and_level(d2, p['code'], p['name'], 'stock',
                                        session='intraday', source='rescreen',
                                        do_sync=False, with_llm=True, reuse_llm=True,
                                        intraday=True)
                    # v2.2：重筛落库必须在连接 close 之前执行（之前写在 finally 之后，
                    # 触发 Cannot operate on a closed database 被 except 吞掉 → 一直没落库）
                    if a:
                        try:
                            save_analysis(d2, a, 'intraday', 'rescreen')
                        except Exception as e:
                            _log(f'重筛落库失败 {p["code"]}: {str(e)[:60]}')
                finally:
                    d2.close()
                if a:
                    z = a['zones']
                    out.update(level=a['level'], action=a['action'],
                               view=a['basalt'].get('view', ''),
                               conf=round(float(a['basalt'].get('confidence') or 0), 1),
                               risk=round(float(a['basalt'].get('risk') or 0), 2),
                               buy_lo=z['buy_lo'], buy_hi=z['buy_hi'], sl=z['sl'],
                               tp1=z['tp1'], rr_now=z['rr_now'],
                               score_raw=a['features']['score_raw'],
                               score_adj=a['features']['score_adj'],
                               rationale=(a['basalt'].get('rationale') or '')[:220])
                # v5：统一价格判定走 signals.price_verdict（与盘中重估/竞价同口径）；
                # v4.0：gates_ok 由 engine.full_gates 统一判定（分数/三共振档位/大盘/风险项/regime）。
                px_ = out.get('px')
                if a and px_:
                    _feat = a['features']
                    _band = _feat.get('conf_band') or (None, None, '')
                    _band_hi = _band[1] if isinstance(_band, (list, tuple)) and len(_band) > 1 else None
                    _mkt = (_feat.get('factors') or {}).get('mkt')
                    # v4：风险项/过热统一走 engine.is_overheat（含 regime 环境项）
                    # 三模块唯一口径：分数/机器档位/大盘/过热 统一由 engine.full_gates 判定
                    _f2 = dict(_feat)
                    _f2['score_raw'] = _feat.get('score_raw') or 0
                    _f2['mkt_adj'] = (_feat.get('factors') or {}).get('mkt')
                    _gates_ok = engine.full_gates(_f2, _thr_full, temp=_temp_v, zbr=_zbr_v)
                    # 与竞价/重估同口径：用实时价重算现价赔率，不拿信号日收盘的 rr_now 代替
                    _rr_live = (((z.get('tp1') - px_) / (px_ - z['sl']))
                                if (z.get('tp1') and z.get('sl') and px_ and px_ > z['sl']) else z.get('rr_now'))
                    _v = signals.price_verdict(out['level'], px_,
                                               buy_lo=z['buy_lo'], buy_hi=z['buy_hi'],
                                               sl=z['sl'], tp1=z['tp1'],
                                               pct=out.get('pct') or 0,
                                               vr=p.get('vol_ratio'),
                                               vr_ok=_vr_ok, vr_strong=_vr_strong,
                                               gates_ok=_gates_ok,
                                               rr=_rr_live,
                                               thr_full_rr=_thr_full_rr,
                                               cur_level=out['level'],
                                               overheat=engine.is_overheat(_feat)[0],
                                               max_chase_px=engine.max_chase_px(z['buy_hi']))
                    # 盘中档位守卫（风险降档/温度计封顶/机器档位闸）→ notes 进 detail；
                    # 再保留实时大盘修正（intraday_market_cap）
                    out['level'], _notes = engine.intraday_level_guard(_v['verdict'], _feat, _temp_v)
                    if _notes:
                        out['detail'] += ' · ' + '；'.join(_notes)
                    _lv4 = engine.intraday_market_cap(out['level'], _live_idx)
                    if _lv4 != out['level']:
                        out['level'] = _lv4
                        out['detail'] += f' ｜实时大盘{_live_idx:+.1f}%降档'
                    out['action'] = _v['action']
                    if _v.get('reasons'):
                        out['detail'] += ' · ' + '；'.join(_v['reasons'])
            except Exception as e:
                out['detail'] += f'（深析失败 {str(e)[:40]}）'
            return out

        with _cf.ThreadPoolExecutor(max_workers=4) as ex:
            rows = list(ex.map(_deep, picks))
        # v2.3 专家团：深析后按原始分降序重排，避免「82.4分排第6、70.9分排第10」倒挂
        rows.sort(key=lambda r: r.get('score_raw') or 0, reverse=True)
        at = datetime.datetime.now().strftime('%H:%M')
        # 盘中环境因子摘要：供前端标注本次重筛用的是实时因子（而非昨日收盘因子）
        try:
            import eypai as _mf_mod
            _mf_adj, _mf_why = _mf_mod.market_factor(db, mode='intraday')
            _mf_summary = dict(adj=_mf_adj, why=_mf_why[:4], mode='intraday')
        except Exception:
            _mf_summary = dict(adj=0, why=[], mode='intraday')
        out = dict(rows=rows, at=at, date=today, dup_base=latest, bar_date=bar_date,
                   market_factor=_mf_summary)
    _cache_put('rescreen', out)
    # just_recomputed=True 标记本次是真正重算（非150s缓存复用），供前端提示
    return JSONResponse(dict(_live_px_overwrite(out), cached=True, just_recomputed=True))


@app.get('/api/rescreen/live')
def rescreen_live():
    """重筛卡片现价轻量轮询：只读缓存候选代码 → 腾讯批量报价，返回最新 px/pct/ts。
    不重算、不深析、不写库，秒回；前端据此只更新价格文本，不重绘整页。"""
    c = _cache_get('rescreen') or {}
    codes = [str(r.get('code') or '') for r in (c.get('rows') or []) if str(r.get('code') or '').isdigit() and len(str(r.get('code'))) == 6]
    if not codes:
        return JSONResponse(dict(prices={}))
    import urllib.request as _ur
    syms = [datalayer.market_prefix(x) + x for x in codes]
    prices = {}
    try:
        url = 'https://qt.gtimg.cn/q=' + ','.join(syms)
        req = _ur.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        txt = _ur.urlopen(req, timeout=6).read().decode('gbk', 'ignore')
        for s in syms:
            i = txt.find('v_' + s + '="')
            if i < 0:
                continue
            seg = txt[i + len(s) + 4: txt.find('"', i + len(s) + 4)]
            f = seg.split('~')
            if len(f) > 32:
                try:
                    cur, prev = float(f[3]), float(f[4])
                    if cur > 0 and prev > 0:
                        pxs = f[30] if len(f) > 30 else ''
                        pxts = (pxs[8:10] + ':' + pxs[10:12] + ':' + pxs[12:14]) if len(pxs) >= 14 else ''
                        prices[s[2:]] = dict(px=cur, pct=round((cur / prev - 1) * 100, 2), ts=pxts)
                except Exception:
                    pass
    except Exception:
        pass
    return JSONResponse(dict(prices=prices))


@app.post('/api/evaluate/{code}')
def evaluate_api(code: str):
    """按需单票完整评估：自选与预备池同一条链路（score_and_level + save_analysis）。
    已有当日同版本结论直接复用，不重跑 LLM。"""
    with qdb.db_ctx() as db:
        row = db.execute(
            "SELECT id FROM conclusions WHERE code=? AND COALESCE(engine_version,'')=? "
            "ORDER BY updated_at DESC, id DESC LIMIT 1", (code, engine.VERSION)).fetchone()
        if not row:
            try:
                a = score_and_level(db, code, '', with_llm=True)
                if a:
                    save_analysis(db, a, session='postmarket', source='watchpool')
            except Exception as e:
                _log(f'evaluate {code} failed: {str(e)[:120]}')
    out = json.loads(overview().body)
    c = next((x for x in (out.get('conclusions') or []) if x.get('code') == code), None)
    return JSONResponse(c or {})


@app.get('/api/concepts')
def concepts_api(refresh: int = 0):
    """概念标签：同花顺概念成分（refresh=1 热概念同步约 1~4 分钟；refresh=2 全量铺底约 20~40 分钟）"""
    with qdb.db_ctx() as db:
        if refresh:
            try:
                import concept_sync
                n_c, n_r = concept_sync.sync(db, full=(refresh >= 2))
            except Exception as e:
                return JSONResponse(dict(ok=False, err=str(e)[:200]), status_code=500)
            return JSONResponse(dict(ok=True, concepts=n_c, rows=n_r))
        try:
            import concepts as _cp
            return JSONResponse(dict(ok=True, **_cp.stats(db)))
        except Exception as e:
            return JSONResponse(dict(ok=False, err=str(e)[:200]), status_code=500)


def _wp_regime(db):
    """v4 regime 取值（market_temp + 炸板率）→ (score, zbr)，失败返回 (None, None)。"""
    try:
        import market_temp as _mtw
        _mv = _mtw.compute(db)
        return _mv.get('score'), _mv.get('zbr')
    except Exception:
        return None, None


def _wp_live(db, r, temp_score, idx_pct):
    """预备池盘中重估（价格口径、无LLM）：实时现价 + 时点归一量能 + 买区位置判定。
    返回 dict 并入行（前端加列显示）；失败返回空壳，前端回退原列。"""
    code = str(r['code'])
    out = dict(px=r.get('px'), pct=r.get('pct'), vr=None, level='', tag='', action='', reasons=[])
    try:
        sm = datalayer.spot_map_cached(db, ttl=60)
        s = sm.get(code) or {}
        if s.get('price'):
            out['px'] = round(float(s['price']), 2)
            out['pct'] = round(float(s.get('pct') or 0), 2)
    except Exception:
        pass
    try:
        kl = qdb.get_kline(db, code, 400)
        f = engine.compute_features(kl)
        if not f:
            return out
        z = engine.price_zones(f)
        thr_full = qdb.get_number(db, 'thr_full_score')
        thr_light = qdb.get_number(db, 'thr_light_score')
        # v4：档位由「反转共振三条」驱动（3/3→满仓档、2/3→轻仓档），不再用单一分数阈值
        _pr = (None, None)
        _tminw = qdb.get_number(db, 'regime_temp_min', engine.REGIME_TEMP_MIN)
        _zminw = qdb.get_number(db, 'regime_zbr_min', engine.REGIME_ZBR_MIN)
        f['regime_temp_min'], f['regime_zbr_min'] = _tminw, _zminw
        try:
            _pr = _wp_regime(db)
            f['market_temp'], f['zbr'] = _pr
            _r3 = engine.resonance(f)
            _nh = int(_r3.get('n_hit') or 0)
        except Exception:
            _nh = 0
        base = '满仓猛干' if _nh >= 3 else ('轻仓尝试' if _nh >= 2 else '观望')
        gates = engine.full_gates(f, thr_full, temp=temp_score)
        vr = None
        try:
            amts = [float(b.get('amount') or 0) for b in kl[-6:]]
            if len(amts) >= 6 and amts[-1] > 0:
                vr = reassess.time_adjusted_vr(amts[-1], sum(amts[-6:-1]) / 5)
        except Exception:
            pass
        vr_ok = _vr_clamp(qdb.get_number(db, 'reassess_vr_thr', 1.0))
        v = signals.price_verdict(base, out['px'], z.get('buy_lo'), z.get('buy_hi'),
                                  z.get('sl'), z.get('tp1'),
                                  pct=out['pct'] or 0, vr=vr, vr_ok=vr_ok,
                                  vr_strong=round(vr_ok * 1.5, 2), rr=z.get('rr_now'),
                                  thr_full_rr=qdb.get_number(db, 'thr_full_rr'),
                                  gates_ok=gates, is_holding=False,
                                  max_chase_px=engine.max_chase_px(z.get('buy_hi') or 0),
                                  overheat=engine.is_overheat(f)[0])
        lvl = v['verdict']
        if idx_pct is not None:
            lvl = engine.intraday_market_cap(lvl, idx_pct)
        lvl = engine.apply_temp_cap(lvl, temp_score, intraday=True, zbr=_pr[1],
                                    temp_min=_tminw, zbr_min=_zminw)
        out.update(level=lvl, tag=v.get('tag', ''), action=v.get('action', ''),
                   reasons=v.get('reasons') or [], vr=vr)
    except Exception as e:
        _log(f'预备池重估 {code} 失败: {str(e)[:80]}')
    return out


@app.get('/api/watchpool')
def watchpool_api(refresh: int = 0, rescreen: int = 0):
    """反转预备池（v4.2）：超卖/低位但尚未达到主榜入场线（急跌≥6%+收阳+ATR≥2.5）的票——
    蓄势池（反转预备：RSI6≤45、60日位置≤0.40、量比≤1.5）与趋势池（v4 默认禁用，返回空）。
    与筛选主榜互斥；仅观察，不做买入建议、不调LLM。
    rescreen=1：对池内全部票做盘中价格重估（实时价+时点量能+买区判定），行内加 live 字段。"""
    today = datetime.date.today().isoformat()
    base = None if refresh else _cache_get('watchpool')
    with qdb.db_ctx() as db:
        out = base

        def _mk(p, level, action):
            detail = _build_detail(p)
            try:
                import concepts as _cp
                _tags = _cp.labels_of(db, p['code'])
            except Exception:
                _tags = []
            return dict(code=p['code'], name=p['name'], score=round(p['score_raw'], 1),
                        concepts=_tags,
                        px=p.get('price'), pct=round(p['pct'], 2),
                        close=p['close'], vol_ratio=round(p.get('vol_ratio') or 0, 2),
                        pos60=round((p.get('pos_in_60d') or 0) * 100, 1),
                        detail=detail, buy_lo=p['buy_lo'], buy_hi=p['buy_hi'],
                        sl=p['sl'], tp1=p['tp1'], level=level, action=action)

        if out is None:
            try:
                datalayer.spot_snapshot(db, timeout=45)
            except Exception:
                pass
            try:
                picks = screener.screen(db, mode='watchpool')
            except Exception as e:
                return JSONResponse(dict(rows=[], trend_rows=[], at='', date=today,
                                         err=str(e)[:200], cached=True))
            rows = [_mk(p, '反转预备', '逼近超卖/低位 · 等急跌收阳进入买区') for p in picks]
            trend_rows = []
            try:
                trend_picks = screener.screen(db, mode='trendpool')
                trend_rows = [_mk(p, '趋势观察', 'v4 反转策略已关闭趋势池') for p in trend_picks]
            except Exception as e:
                _log(f'趋势池筛选失败: {str(e)[:80]}')
            out = dict(rows=rows, trend_rows=trend_rows,
                       at=datetime.datetime.now().strftime('%H:%M'), date=today)
            _cache_put('watchpool', out)
        if rescreen:
            temp_score = None
            try:
                import market_temp
                temp_score = market_temp.compute(db).get('score')
            except Exception:
                pass
            idx_pct = None
            try:
                import live_market
                im = live_market.index_now()
                if im:
                    idx_pct = im.get('pct')
            except Exception:
                pass
            for r in (out.get('rows') or []) + (out.get('trend_rows') or []):
                r['live'] = _wp_live(db, r, temp_score, idx_pct)
    return JSONResponse(dict(_live_px_overwrite(out), cached=base is not None))

@app.get('/api/eypai')
def eypai_api(refresh: int = 0):
    with qdb.db_ctx() as db:
        import eypai as eypai_mod
        if refresh:   # 单独刷新鳄鱼罗盘+情绪
            try:
                if eypai_mod.sync(db):
                    er = eypai_mod.get_latest(db)
                    _log(f'鳄鱼罗盘手动刷新: {er["date"]} 得分率{er["rate"]}%')
            except Exception as e:
                _log(f'鳄鱼罗盘刷新失败: {e}')
            try:
                eypai_mod.sync_emo(db)
            except Exception as e:
                _log(f'情绪数据刷新失败: {e}')
        row = eypai_mod.get_latest(db)
        matched = []
        if row:
            try:
                leaders = json.loads(row.get('leaders') or '[]')
            except Exception:
                leaders = []
            scope = {r['code'] for r in db.execute('SELECT code FROM codes')}
            scope |= {r['code'] for r in db.execute(
                'SELECT code FROM screen_picks WHERE date=(SELECT MAX(date) FROM screen_picks WHERE date<=(SELECT MAX(date) FROM kline))')}
            seen = set()
            for l in leaders:
                if l.get('code') in scope and l['code'] not in seen:
                    seen.add(l['code'])
                    matched.append(l)
        emo, emo_pct, if_chg = None, {}, None
        try:
            hist = [dict(r) for r in db.execute(
                'SELECT date,zt,dt,zbr,jinji,maxboard,amt,if_basis,im_basis,med FROM emo_daily '
                'ORDER BY date DESC LIMIT 260').fetchall()]
            if hist:
                emo = hist[0]
                asc = hist[::-1]

                def _pct(key, v):
                    vs = [h[key] for h in asc if h.get(key) is not None]
                    if v is None or not vs:
                        return None
                    return round(100.0 * sum(1 for x in vs if x <= v) / len(vs), 1)
                emo_pct = dict(zbr=_pct('zbr', emo.get('zbr')), jinji=_pct('jinji', emo.get('jinji')),
                               maxboard=_pct('maxboard', emo.get('maxboard')),
                               amt=_pct('amt', emo.get('amt')))
                if len(hist) > 20 and emo.get('if_basis') is not None \
                        and hist[20].get('if_basis') is not None:
                    if_chg = round(emo['if_basis'] - hist[20]['if_basis'], 1)
        except Exception:
            pass
        try:
            mf_adj, mf_why = eypai_mod.market_factor(db)
        except Exception:
            mf_adj, mf_why = 0, []
        try:
            import gelhon as gelhon_mod
            gelh = gelhon_mod.latest(db, 2)
            for g in gelh:
                try:
                    g['digest'] = json.loads(g.get('digest') or '{}')
                except Exception:
                    pass
        except Exception:
            gelh = []
        # 盘中实时基差：basis_conv.json 分钟级更新。
        # 性能：外网请求 ~1s，缓存 60s（数据本身分钟级），大幅减少重复拉取；refresh=1 时强制跳过缓存。
        basis_rt = None
        if refresh:
            _MEM_CACHE.pop('basis_rt', None)
        basis_rt = _mem_cache_get('basis_rt', 60)
        if basis_rt is None:
            # 性能优先：先读本地 ext_json.basis_conv（鳄鱼已分钟级同步落库，毫秒级），
            # 外网请求仅作兜底且超时压到 3s——避免冷启动首屏卡在外部域名 4~12 秒。
            try:
                _bc = eypai_mod.get_ext(db, 'basis_conv') or {}
                _syms = {k: dict(v_now=v.get('v_now'), delta_day=v.get('delta_day'),
                                 asof=v.get('asof'), ok=v.get('ok'))
                         for k, v in (_bc.get('by_sym') or {}).items() if v.get('ok')}
                if _syms:
                    basis_rt = dict(date=_bc.get('date'), updated=_bc.get('updated'), syms=_syms)
            except Exception:
                pass
        if basis_rt is None:
            try:
                import urllib.request as _ur
                _req = _ur.Request('https://www.eypai.net/data/basis_conv.json',
                                   headers={'User-Agent': 'Mozilla/5.0'})
                _bj = json.loads(_ur.urlopen(_req, timeout=3).read().decode('utf-8', 'ignore'))
                basis_rt = dict(date=_bj.get('date'), updated=_bj.get('updated'),
                                syms={k: dict(v_now=v.get('v_now'), delta_day=v.get('delta_day'),
                                              asof=v.get('asof'), ok=v.get('ok'))
                                      for k, v in (_bj.get('by_sym') or {}).items() if v.get('ok')})
            except Exception:
                pass
        if basis_rt is not None:
            _mem_cache_put('basis_rt', basis_rt)
    return JSONResponse(dict(row=row, matched=matched, emo=emo, emo_pct=emo_pct,
                             if_basis_chg=if_chg, mf_adj=mf_adj, mf_why=mf_why, gelh=gelh,
                             basis_rt=basis_rt))


@app.get('/api/gelh')
def gelh_api(refresh: int = 0):
    with qdb.db_ctx() as db:
        import gelhon as gelhon_mod
        if refresh:
            try:
                gelhon_mod.refetch(db, 8)
            except Exception as e:
                _log(f'暗盘刷新失败: {str(e)[:100]}')
        try:
            gelhon_mod.sync_industry(db)
        except Exception:
            pass
        arts = []
        for g in gelhon_mod.latest(db, 4):
            try:
                g['digest'] = json.loads(g.get('digest') or '{}')
            except Exception:
                g['digest'] = {}
            arts.append(g)
        us_views = {}
        for g in arts:
            t = g.get('title') or ''
            dg = g.get('digest') or {}
            boards = dg.get('us_boards') or []
            if not isinstance(boards, list) or not boards:
                continue
            mode = 'pre' if ('盘前' in t) else 'dark'
            if mode not in us_views:
                us_views[mode] = dict(title=t[:46], time=g.get('time_label', ''),
                                      boards=boards[:16], sentiment=dg.get('sentiment'))
        ind = [dict(r) for r in db.execute(
            'SELECT name,pct,net_in,up_cnt,dn_cnt,leader,date FROM ind_daily '
            'WHERE date=(SELECT MAX(date) FROM ind_daily) ORDER BY pct DESC')]
        us_rt = None
        us_ext_stale = False
        try:
            us_rt = gelhon_mod.us_realtime(bool(refresh))
            if us_rt and any(x.get('ext_price') for x in us_rt):
                try:
                    import datetime as _dtm
                    db.execute("INSERT OR REPLACE INTO ext_json(name,date,payload,updated) "
                               "VALUES('us_ext',?,?,?)",
                               ('us_ext', _dtm.date.today().isoformat(), json.dumps(us_rt), ''))
                except Exception:
                    pass
        except Exception:
            pass
        if us_rt is not None and not any(x.get('ext_price') for x in us_rt):
            try:
                r = db.execute("SELECT payload FROM ext_json WHERE name='us_ext' "
                               "ORDER BY date DESC LIMIT 1").fetchone()
                if r and r['payload']:
                    snap = {x['sym']: x for x in json.loads(r['payload'])}
                    filled = False
                    for x in us_rt:
                        s = snap.get(x['sym'])
                        if s and not x.get('ext_price') and s.get('ext_price'):
                            x['ext_price'] = s['ext_price']; x['ext_pct'] = s['ext_pct']
                            x['ext_ts'] = s['ext_ts']; x['ext_ts_bj'] = s.get('ext_ts_bj')
                            filled = True
                    us_ext_stale = filled
            except Exception:
                pass
        cn_idx = None
        cn_idx_stale = False
        try:
            cn_idx = gelhon_mod.cn_index_realtime()
        except Exception:
            pass
        # A股指数走新浪实时接口，收盘后/冷启动偶发失败；失败时用上次成功快照兜底，
        # 避免前端整行消失只剩美股。成功则落盘，供后续失败时读取。
        if cn_idx:
            try:
                db.execute("INSERT OR REPLACE INTO ext_json(name,date,payload,updated) "
                           "VALUES('cn_idx',?,?,?)",
                           (datetime.date.today().isoformat(), json.dumps(cn_idx), ''))
                db.commit()   # db_ctx 退出只 close 不 commit，此处必须显式提交才能让快照落盘
            except Exception:
                pass
        else:
            try:
                _r = db.execute("SELECT payload FROM ext_json WHERE name='cn_idx' "
                                "ORDER BY date DESC LIMIT 1").fetchone()
                if _r and _r['payload']:
                    cn_idx = json.loads(_r['payload'])
                    cn_idx_stale = True
            except Exception:
                pass
    us_idx = None
    try:
        us_idx = gelhon_mod.global_idx_realtime()
    except Exception:
        pass
    news, news_llm = None, None
    try:
        news = gelhon_mod.news_flash()
        news_llm = gelhon_mod.master_daily(news)
    except Exception:
        pass
    return JSONResponse(dict(arts=arts, ind=ind, us_views=us_views, us=us_rt,
                             cn_idx=cn_idx, cn_idx_stale=cn_idx_stale,
                             us_idx=us_idx, us_ext_stale=us_ext_stale,
                             news=news, news_llm=news_llm))


@app.get('/api/analysis')
def analysis_api():
    """有效性分析：RankIC（评分/四维/因子）、分层收益、期望值、净值与回撤"""
    import analysis as anal
    with qdb.db_ctx() as db:
        try:
            rep = anal.build_report(db)
        except Exception as e:
            rep = dict(status='error', samples=0, days=0, note=str(e)[:300],
                       score_ic=dict(n_days=0, mean=None, icir=None, pos_ratio=None),
                       tiers=[], advice=[])
    return JSONResponse(rep)


@app.get('/api/healthcheck')
def healthcheck_api():
    with qdb.db_ctx() as db:
        try:
            rep = ledger_mod.health_report(db)
        except Exception as e:
            rep = dict(n=0, sections=[dict(title='异常', body=str(e)[:300])],
                       advice=[], ok=False, days=0)
    return JSONResponse(rep)


@app.get('/api/export')
def export_api(period: str = 'week', asof: str = ''):
    """导出周/月走势日志（Markdown+CSV），供 AI 写周报/月报"""
    if period not in ('week', 'month'):
        return JSONResponse(dict(error='period 需为 week|month'), status_code=400)
    with qdb.db_ctx() as db:
        try:
            r = ledger_mod.export_report(db, period=period, asof=asof or None)
            _log(f'导出{period}走势日志: {r["rows"]} 条 → {r["md"]}')
            return JSONResponse(r)
        except Exception as e:
            return JSONResponse(dict(error=str(e)[:300]), status_code=500)


@app.get('/api/ledger')
def ledger_api():
    with qdb.db_ctx() as db:
        rows = ledger_mod.get_rows_named(db)
        st = ledger_mod.stats(db)
        _attach_stock_meta(db, rows)
    return JSONResponse(dict(rows=rows, stats=st, avg_fee_pct=st.get('fee_pct', 0.12)))


# ---------------- 模拟炒股 ----------------
def _sim_cash(db):
    init = qdb.get_number(db, 'sim_init_cash', 110000)
    # 实盘同步模式：设了 sim_cash_override 就用它作现金基准，
    # 不再用「初始资金+历史流水」倒算（同步实盘快照时流水是假的，会算飞）。
    override = qdb.get_number(db, 'sim_cash_override', 0)
    if override > 0:
        return init, round(override, 2)
    rows = qdb.sim_all(db)
    cash = init
    for r in rows:
        # 买侧费用只扣一次；卖侧费用按 sim_sell 同口径现算。
        cash -= r['cost'] + (r.get('fee') or 0)
        if r['status'] == 'sold':
            amt = (r['sell_price'] or 0) * r['shares']
            if amt > 0:
                cash += amt - _sell_fee(db, amt)
    return init, round(cash, 2)


def _adjust_sim_cash(db, delta):
    """买卖后调整现金：override 模式（实盘同步）直接增减基准；否则无需动（流水自动算）。"""
    ov = qdb.get_number(db, 'sim_cash_override', 0)
    if ov > 0:
        qdb.set_setting(db, 'sim_cash_override', round(max(0, ov + delta), 2))


def _sim_playbook(buy_price, px, sl, tp1, trail_sl, level, action):
    """持仓应对策略：站在「已有仓位」视角给动作（区别于「要不要买」的 verdict）。

    优先级：止损离场 > 止盈落袋 > 保本锁定中 > 减仓观察 > 持有观察。
    返回 dict(action, tone, why)；tone: red/green/blue/gray 供前端着色。
    """
    def f(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    bp, p = f(buy_price), f(px)
    if bp is None or p is None or bp <= 0 or p <= 0:
        return dict(action='—', tone='gray', why='无有效价格')
    # 有效止损：移动止损（若已抬高）优先于系统止损
    slv = f(trail_sl) or f(sl)
    # 判定是否转差
    bad = (level in ('观望', '立即止损')) or ('放弃' in (action or '')) or ('取消计划' in (action or ''))
    # 1) 破止损 → 止损离场（最高优先级）
    if slv and p <= slv:
        return dict(action='止损离场', tone='red',
                    why=f'现价 {p:.2f} ≤ {"移动" if (trail_sl and f(trail_sl) == slv) else "系统"}止损 {slv:.2f}')
    # 2) 到止盈 → 落袋
    t1 = f(tp1)
    if t1 and p >= t1:
        return dict(action='止盈落袋', tone='green', why=f'现价 {p:.2f} ≥ 止盈 {t1:.2f}')
    pnl = (p / bp - 1) * 100
    # 3) 保本锁定中：移动止损已抬到成本附近（≥成本-0.5%）且仍盈利
    if trail_sl and f(trail_sl) and f(trail_sl) >= bp * 0.995 and pnl > 0:
        return dict(action='持有·保本锁定', tone='blue',
                    why=f'已盈利 {pnl:+.1f}%，止损抬高至 {f(trail_sl):.2f}（成本附近），跌破再走')
    # 4) 判定转差且未盈利 → 减仓观察
    if bad and pnl <= 0:
        return dict(action='减仓观察', tone='gray',
                    why=f'判定转差（{level or "—"}）且浮亏 {pnl:+.1f}%，未破止损 {slv or "—"}，可减仓降低风险')
    # 5) 判定转差但仍盈利 → 抬高保护
    if bad and pnl > 0:
        return dict(action='持有·盯保护位', tone='blue',
                    why=f'判定转差但浮盈 {pnl:+.1f}%，盯紧止损 {slv or "—"}，破位再走')
    # 6) 默认持有
    return dict(action='持有观察', tone='gray',
                why=f'浮盈 {pnl:+.1f}%，未破止损 {slv or "—"}，未到止盈 {t1 or "—"}')


def _build_holding_rows(db):
    """盘中重估用：持仓应对模块数据。读模拟盘在手持仓 + 实时价 + 最新结论，
    每只给成本/现价/浮盈亏/止损/止盈/playbook应对动作。与 /api/sim 同口径。"""
    rows = []
    try:
        holds = qdb.sim_holding(db)
    except Exception:
        holds = []
    for r in holds:
        code = r['code']
        bp = float(r['buy_price'] or 0)
        sp = db.execute('SELECT price,pct,ts FROM spot WHERE code=?', (code,)).fetchone()
        px = float(sp['price']) if sp and sp['price'] else bp
        lc = db.execute('SELECT sl,tp1,level,action FROM conclusions WHERE code=? '
                        'ORDER BY updated_at DESC, id DESC LIMIT 1', (code,)).fetchone()
        sl = float(lc['sl']) if lc and lc['sl'] else None
        tp1 = float(lc['tp1']) if lc and lc['tp1'] else None
        pnl = (px / bp - 1) * 100 if bp > 0 else 0.0
        pb = _sim_playbook(bp, px, sl, tp1, None,
                           lc['level'] if lc else None, lc['action'] if lc else None)
        rows.append(dict(
            code=code, name=(r['name'] or code), buy_date=r['buy_date'],
            buy_price=round(bp, 3), px=round(px, 3),
            pnl=round(pnl, 2), pnl_amt=round((px - bp) * (r['shares'] or 0), 2),
            shares=r['shares'], sl=sl, tp1=tp1,
            action=pb.get('action'), tone=pb.get('tone'), why=pb.get('why'),
            px_ts=(sp['ts'][11:16] if sp and sp['ts'] and len(str(sp['ts'])) >= 16 else '')))
    rows.sort(key=lambda x: (-x['pnl']))
    return rows


@app.get('/api/sim')
def sim_api():
    with qdb.db_ctx() as db:
        # 交易时段刷新实时快照（min_interval=300 去重，与重估同源）；盘中能拿到实时价
        try:
            _now = datetime.datetime.now()
            _hm = _now.hour * 60 + _now.minute
            _in_session = qdb.is_trading_day(_now.date()) and (
                (9 * 60 + 25 <= _hm <= 11 * 60 + 30) or (13 * 60 <= _hm <= 15 * 60))
            if _in_session:
                datalayer.spot_snapshot(db, timeout=20, min_interval=300)
        except Exception:
            pass
        init, cash = _sim_cash(db)
        fee_pct = qdb.fee_pct_of(db, 50000)   # 展示基准（5万仓≈0.12%）；实扣按 comm_fee 动态算
        out = []
        # 盘中优先用 spot 实时快照价（与盘中重估同源），否则回退 K 线收盘价
        spot_px = {}
        for sr in db.execute('SELECT code,price,ts FROM spot WHERE price>0'):
            spot_px[sr['code']] = (float(sr['price']), sr['ts'])
        for r in qdb.sim_all(db):
            kl = qdb.get_kline(db, r['code'], 3)
            kline_px = kl[-1]['close'] if kl else None
            sp = spot_px.get(r['code'])
            # 实时价优先（盘中重估同源）；无实时快照则用 K 线收盘价
            px = sp[0] if sp else kline_px
            item = dict(r)
            item['kline_px'] = kline_px
            item['px_src'] = '实时' if sp else '收盘'
            # 名字补全：买入时存的名字为空或等于代码 → spot→codes 查真名并回写
            nm = (r['name'] or '').strip()
            if not nm or nm == r['code']:
                srow = db.execute('SELECT name FROM spot WHERE code=? LIMIT 1', (r['code'],)).fetchone()
                snm = (srow['name'] or '').strip() if srow else ''
                if not snm or snm == r['code']:
                    crow = db.execute('SELECT name FROM codes WHERE code=? LIMIT 1', (r['code'],)).fetchone()
                    cnm = (crow['name'] or '').strip() if crow else ''
                    if cnm and cnm != r['code']:
                        snm = cnm
                if snm and snm != r['code']:
                    item['name'] = snm
                    db.execute('UPDATE sim_pos SET name=? WHERE id=?', (snm, r['id']))
                    db.commit()
            item['price'] = px
            if r['status'] == 'holding' and px:
                item['updown'] = round((px / r['buy_price'] - 1) * 100, 2)
                gross = (px - r['buy_price']) * r['shares']
                sell_fee = _sell_fee(db, px * r['shares'])
                item['pnl_amt'] = round(gross - (r.get('fee') or 0) - sell_fee, 2)
            c = qdb.sim_conclusion(db, r['code'])
            if c:
                item['level'] = c['level']
                item['action'] = c.get('action')
                item['concl_date'] = c['date']
                item['quant_score'] = c['quant_score']
                item['rationale'] = c['rationale']
            # 移动止损：持仓且启用时，算有效止损（保本/ATR跟踪）
            if r['status'] == 'holding' and px and qdb.get_number(db, 'trailing_stop', 0) >= 0.5:
                try:
                    tmode = (qdb.get_setting(db, 'trailing_mode') or 'breakeven').strip().lower() or 'breakeven'
                    ttrig = qdb.get_number(db, 'trailing_trigger_pct', 5.0)
                    tamult = qdb.get_number(db, 'trailing_atr_mult', 1.6)
                    # base_sl/atr 取该股最新结论（任意 source）——止损位与 source 无关
                    base_sl = None
                    atr_N = None
                    lc = db.execute('SELECT sl,features FROM conclusions WHERE code=? '
                                    'ORDER BY updated_at DESC, id DESC LIMIT 1',
                                    (r['code'],)).fetchone()
                    if lc:
                        base_sl = lc['sl']
                        if lc['features']:
                            try:
                                atr_N = json.loads(lc['features']).get('atr20')
                            except Exception:
                                atr_N = None
                    # 没有结论（新买入的票还没跑批）时按成本 -7% 估一个基准，
                    # 否则开关打开也永远不显示，用户会以为功能坏了
                    est_base = False
                    try:
                        if not base_sl or float(base_sl) <= 0:
                            base_sl = round(float(r['buy_price']) * 0.93, 2)
                            est_base = True
                    except (TypeError, ValueError):
                        base_sl = None
                    high_since = None
                    hr = db.execute('SELECT MAX(high) h FROM kline WHERE code=? AND date>=?',
                                    (r['code'], r['buy_date'])).fetchone()
                    if hr and hr['h']:
                        high_since = float(hr['h'])
                    eff, raised, tinfo = engine.trailing_stop(
                        r['buy_price'], base_sl, high_since, px, atr_N,
                        mode=tmode, trigger_pct=ttrig, atr_mult=tamult)
                    if eff:
                        if est_base:
                            tinfo = (tinfo + ' · ' if tinfo else '') + \
                                f'该股暂无结论，基准止损按成本-7% 估算 {float(base_sl):.2f}'
                        item['trail_sl'] = round(eff, 2)
                        item['trail_base_sl'] = round(float(base_sl), 2)
                        item['trail_raised'] = bool(raised)
                        item['trail_info'] = tinfo
                        item['trail_mode'] = tmode
                except Exception:
                    pass
            # 持仓应对策略（已有仓位视角）：用现价/成本/系统止损止盈/移动止损/判定算动作
            if r['status'] == 'holding' and px:
                try:
                    lc = db.execute('SELECT sl,tp1,level,action FROM conclusions WHERE code=? '
                                    'ORDER BY updated_at DESC, id DESC LIMIT 1',
                                    (r['code'],)).fetchone()
                    # 止盈/止损位暴露给前端展示（取该股最新结论，与 playbook 同口径）
                    item['tp1'] = lc['tp1'] if lc and lc['tp1'] else None
                    item['sys_sl'] = lc['sl'] if lc and lc['sl'] else None
                    item['playbook'] = _sim_playbook(
                        r['buy_price'], px, lc['sl'] if lc else None,
                        lc['tp1'] if lc else None, item.get('trail_sl'),
                        lc['level'] if lc else None, lc['action'] if lc else None)
                except Exception:
                    pass
            out.append(item)
    with qdb.db_ctx() as _dbm:
        _attach_stock_meta(_dbm, out)
        _ts_on = qdb.get_number(_dbm, 'trailing_stop', 0) >= 0.5
        _ts_mode = (qdb.get_setting(_dbm, 'trailing_mode') or 'breakeven').strip().lower() or 'breakeven'
    return JSONResponse(dict(init_cash=init, cash=cash, positions=out, fee_pct=fee_pct,
                             trailing_on=bool(_ts_on), trailing_mode=_ts_mode))


@app.post('/api/sim/buy')
def sim_buy(body: dict = Body(...)):
    with qdb.db_ctx() as db:
        code = str(body.get('code', '')).strip()
        if not (code.isdigit() and len(code) == 6):
            return JSONResponse(dict(ok=False, msg='代码需为 6 位数字'))
        init, cash = _sim_cash(db)
        hold = qdb.sim_holding(db)
        if any(r['code'] == code for r in hold):
            return JSONResponse(dict(ok=False, msg='已持有该标的'))
        kl = qdb.get_kline(db, code, 3)
        if not kl:
            return JSONResponse(dict(ok=False, msg='无K线数据（先点盘后跑一轮同步）'))
        last_px = kl[-1]['close']
        try:
            px = float(body.get('price') or 0) or last_px
        except Exception:
            px = last_px
        if px <= 0:
            return JSONResponse(dict(ok=False, msg='价格无效'))
        if last_px and abs(px / last_px - 1) > 0.25:      # v2：防止手填价离谱
            return JSONResponse(dict(ok=False,
                                     msg=f'委托价偏离最新收盘 {last_px:.2f} 超过 25%，请检查'))
        try:
            shares = int(float(body.get('shares') or 0))
        except Exception:
            shares = 0
        if shares <= 0 or shares % 100 != 0:
            return JSONResponse(dict(ok=False, msg='数量须为 100 的正整数倍（如 100/200/1500）'))
        gross = round(shares * px, 2)
        fee = round(qdb.comm_fee(db, gross), 2)   # 买侧佣金：万一·不免5
        if gross + fee > cash:
            return JSONResponse(dict(ok=False, msg=f'现金不足：需 {gross + fee:,.0f} 元'
                                                   f'（含费 {fee}），可用 {cash:,.0f} 元'))
        name = ''
        srow = db.execute('SELECT name FROM spot WHERE code=? LIMIT 1', (code,)).fetchone()
        if srow and (srow['name'] or '').strip() and srow['name'].strip() != code:
            name = srow['name'].strip()
        if not name:
            name = qdb.sim_name(db, code) or code
        # 买入即加入自选（codes 表=自选表），无条件加入；add_code 内部会从 spot 补真名
        qdb.add_code(db, code, name)
        # buy_date 用「买入时钟日」。
        _td = datetime.date.today()
        day = _td.isoformat() if qdb.is_trading_day(_td) else \
            (qdb.latest_trade_date(db) or _td.isoformat())
        db.execute('INSERT INTO sim_pos(code,name,buy_date,buy_price,shares,cost,status,fee) '
                   "VALUES(?,?,?,?,?,?,'holding',?)", (code, name, day, px, shares, gross, fee))
        _adjust_sim_cash(db, -(gross + fee))
        db.commit()
        _log(f'模拟买入 {name} {shares}股@{px} 费用{fee}')
        return JSONResponse(dict(ok=True, shares=shares, price=px, fee=fee))


@app.post('/api/sim/sell')
def sim_sell(body: dict = Body(...)):
    with qdb.db_ctx() as db:
        code = str(body.get('code', '')).strip()
        r = [x for x in qdb.sim_holding(db) if x['code'] == code]
        if not r:
            return JSONResponse(dict(ok=False, msg='未在持仓'))
        r = r[0]
        # 盘中卖出优先用 spot 实时价；盘后/无快照时回退 kline 收盘。
        px = None
        try:
            _now = datetime.datetime.now()
            if reassess_mod.in_window(_now):
                sq = db.execute('SELECT price FROM spot WHERE code=?', (code,)).fetchone()
                if sq and sq['price']:
                    px = float(sq['price'])
        except Exception:
            px = None
        if px is None:
            kl = qdb.get_kline(db, code, 3)
            px = kl[-1]['close'] if kl else r['buy_price']
        # 支持部分卖出：shares 不传/0 = 全卖；传值须为100的倍数且不超过持仓
        total_shares = int(r['shares'] or 0)
        try:
            want = int(float(body.get('shares') or 0))
        except (TypeError, ValueError):
            want = 0
        if want == 0:
            want = total_shares
        if want <= 0 or want % 100 != 0:
            return JSONResponse(dict(ok=False, msg='卖出数量须为 100 的正整数倍'))
        if want > total_shares:
            return JSONResponse(dict(ok=False, msg=f'卖出数量 {want} 超过持仓 {total_shares} 股'))
        is_full = (want >= total_shares)

        amt = px * want
        sell_fee = round(_sell_fee(db, amt), 2)
        buy_fee_part = round((r.get('fee') or 0) * want / total_shares, 2)  # 买入费用按比例分摊
        pnl = round((px - r['buy_price']) * want - buy_fee_part - sell_fee, 2)
        _td = datetime.date.today()
        day = _td.isoformat() if qdb.is_trading_day(_td) else \
            (qdb.latest_trade_date(db) or _td.isoformat())
        if is_full:
            # 全部卖出：整条标记 sold
            db.execute("UPDATE sim_pos SET status='sold', sell_date=?, sell_price=?, pnl=? WHERE id=?",
                       (day, px, pnl, r['id']))
        else:
            # 部分卖出：新增一条 sold 记录记本次卖出，原持仓减股数/成本/费用
            db.execute('INSERT INTO sim_pos(code,name,buy_date,buy_price,shares,cost,status,fee,sell_date,sell_price,pnl) '
                       "VALUES(?,?,?,?,?,?,'sold',?,?,?,?)",
                       (code, r['name'], r['buy_date'], r['buy_price'], want,
                        round(r['buy_price'] * want, 2), buy_fee_part, day, px, pnl))
            remain = total_shares - want
            remain_cost = round((r.get('cost') or 0) - r['buy_price'] * want, 2)
            remain_fee = round((r.get('fee') or 0) - buy_fee_part, 2)
            db.execute('UPDATE sim_pos SET shares=?, cost=?, fee=? WHERE id=?',
                       (remain, remain_cost, remain_fee, r['id']))
        _adjust_sim_cash(db, amt - sell_fee)
        db.commit()
        # 卖出后若该代码已无其它持仓，自动移出自选（部分卖出时持仓仍在，不会删）
        if not any(x['code'] == code for x in qdb.sim_holding(db)):
            qdb.remove_code(db, code)
        _log(f'模拟卖出 {r["name"] or code} {want}股@{px} 盈亏{pnl:+.2f}'
             + ('' if is_full else f'（部分，余{total_shares - want}股）'))
        return JSONResponse(dict(ok=True, pnl=pnl, price=px, fee=sell_fee,
                                 shares=want, remaining=0 if is_full else total_shares - want))


def _auto_session(now=None):
    """按当前时间推断口径（v2.1）：交易时段跑批记为 intraday，只做参考、不进台账/IC"""
    now = now or datetime.datetime.now()
    if now.weekday() >= 5:
        return 'postmarket'
    hm = now.hour * 60 + now.minute
    # 整个交易日（含午休）都算盘中：当日 bar 未完成，结论只作参考、不进台账/IC
    if (9 * 60 + 25) <= hm < (15 * 60 + 5):
        return 'intraday'
    return 'postmarket'


# ---------------- 跑批 / 自选 / 设置 ----------------
_RUN_LOCK = threading.Lock()


@app.post('/api/run')
def run(body: dict = Body(default={})):
    # 守卫加锁，防并发重复起流水线。
    with _RUN_LOCK:
        if STATE['running']:
            return JSONResponse(dict(ok=False, running=True, started_at=STATE['started_at'],
                                     msg='已在跑（如确认卡死，可 POST /api/run/reset 复位）'))
        session = body.get('session') or _auto_session()
        _run_bg(session, body.get('screen', True))
    return JSONResponse(dict(ok=True, running=True, started_at=STATE['started_at']))


@app.post('/api/run/reset')
def run_reset():
    """看门狗：跑批卡死时复位（v1 只能重启进程）"""
    was = STATE['started_at']
    STATE['running'] = False
    STATE['started_at'] = None
    _log(f'手动复位跑批状态（原 started_at={was}）')
    return JSONResponse(dict(ok=True, was=was))


@app.post('/api/watchlist')
def wl_add(body: dict = Body(...)):
    # v3：支持「6 位代码 / sh600000 / 股票名称」三种输入（名称可用简称模糊匹配）
    raw = str(body.get('code') or body.get('q') or body.get('name') or '').strip()
    name_in = str(body.get('name', '') or '').strip()[:32]
    if not raw:
        return JSONResponse(dict(ok=False, msg='请输入股票代码或名称'), status_code=400)
    with qdb.db_ctx() as db:
        code, res_name, cands = qdb.resolve_code(db, raw)
        if cands:
            return JSONResponse(dict(ok=False, msg='名称匹配到多只，请补充完整名称或直接输代码',
                                     candidates=[dict(code=c, name=n) for c, n in cands]),
                                status_code=400)
        if not code:
            return JSONResponse(dict(ok=False, msg=f'找不到「{raw}」，请检查名称或输 6 位代码'),
                                status_code=400)
        name = name_in or res_name
        if not name:      # 只输代码时自动补名称
            try:
                r = db.execute('SELECT name FROM spot WHERE code=?', (code,)).fetchone()
                if r and r['name']:
                    name = str(r['name'])[:32]
            except Exception:
                pass
        cat = body.get('category') or ('etf' if code.startswith(datalayer.ETF_PREFIX) else 'stock')
        qdb.add_code(db, code, name, cat)
    return JSONResponse(dict(ok=True, code=code, name=name))


@app.delete('/api/watchlist/{code}')
def wl_del(code):
    with qdb.db_ctx() as db:
        qdb.remove_code(db, code)
    return JSONResponse(dict(ok=True))


@app.post('/api/settings')
def settings_set(body: dict = Body(...)):
    # 全量校验通过再写（事务化）：任一非法即 400 且不写。
    with qdb.db_ctx() as db:
        norms, errs = [], []
        for k, v in body.items():
            # 数字字段收到空串时视为「未改动」跳过：移动端误清空/输入中不应
            # 让整批保存回滚（曾因某字段非法导致移动止损等全部存不进去）。
            # holdings(codes)/trailing_mode(str) 空串是合法清空，不在此跳过。
            if v == '' and k in qdb.SETTING_SPEC and qdb.SETTING_SPEC[k][0] in ('float', 'int'):
                continue
            ok, norm = qdb.validate_setting(k, v)
            if ok:
                norms.append((k, norm))
            else:
                errs.append(str(norm))
        if errs:
            return JSONResponse(dict(ok=False, msg='；'.join(errs)), status_code=400)
        done = [(k, qdb.set_setting(db, k, norm)) for k, norm in norms]
    return JSONResponse(dict(ok=True, saved=dict(done), msg=''))


@app.get('/api/settings')
def settings_get():
    with qdb.db_ctx() as db:
        out = {}
        for k in qdb.SETTING_SPEC:
            v = qdb.get_setting(db, k)
            typ = qdb.SETTING_SPEC[k][0]
            if typ in ('float', 'int'):
                try:
                    out[k] = float(v) if typ == 'float' else int(float(v))
                except Exception:
                    out[k] = v
            else:
                out[k] = v
    return JSONResponse(out)


def _start_keepalive_thread():
    """内置保活线程：寄生在稳定的 app.py 进程内，每 20s 检查 3000/4917 端口，掉了用 setsid 拉起。

    背景：此沙箱无 systemd/cron/at，独立守护脚本会随工具会话被清理。4900 端口进程
    （PPID=1、无 tty）稳定存活，把保活逻辑放进所有 app.py 实例，等价于让稳定进程
    互相守护。仅当端口未监听时才拉起，幂等；拉起用 setsid 脱离会话，避免再次被回收。
    """
    import threading, subprocess, time
    py = '/root/.pyenv/versions/3.11.1/bin/python3'
    base = os.path.dirname(os.path.abspath(__file__))
    logp = os.path.join(base, 'data', 'keepalive.log')

    def _port_up(p):
        try:
            out = subprocess.run(['ss', '-ltn'], capture_output=True, text=True, timeout=5).stdout
            return (':%d ' % p) in out
        except Exception:
            return True  # 探测失败时假设在线，避免误拉起

    last_launch = {}  # port -> 上次拉起时刻，冷却期内不重复拉

    def _launch(p):
        env = dict(os.environ)
        env.update(QUANTDESK_HOST='0.0.0.0', QUANTDESK_PORT=str(p))
        with open(logp, 'a', encoding='utf-8') as fp:
            fp.write('%s 内置守护拉起 %d\n' % (
                __import__('datetime').datetime.now().strftime('%F %T'), p))
            # start_new_session=True = setsid，彻底脱离终端会话（PPID 最终归 1、无 tty）
            subprocess.Popen([py, '-X', 'utf8', 'app.py'], cwd=base, env=env,
                             stdin=subprocess.DEVNULL, stdout=fp, stderr=subprocess.STDOUT,
                             start_new_session=True)
        last_launch[p] = time.time()

    def _loop():
        while True:
            try:
                for p in (3000, 4917):
                    if _port_up(p):
                        continue
                    # 冷启动要 1-2 分钟：拉起后 90 秒冷却，避免端口还没监听就重复拉起
                    if time.time() - last_launch.get(p, 0) < 90:
                        continue
                    _launch(p)
            except Exception:
                pass
            time.sleep(20)

    threading.Thread(target=_loop, name='qd-keepalive', daemon=True).start()


if __name__ == '__main__':
    import uvicorn
    host = os.environ.get('QUANTDESK_HOST', '127.0.0.1')
    port = int(os.environ.get('QUANTDESK_PORT', '4917'))
    _start_keepalive_thread()
    uvicorn.run(app, host=host, port=port, log_level='warning')
