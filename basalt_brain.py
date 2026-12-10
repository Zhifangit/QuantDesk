# -*- coding: utf-8 -*-
"""basalt 深析 v2：去锚定提示词 + 输出校验 + 重试 + 版本记录

v1 的问题（评估报告 P1-4/5、工程 P1-16）
1. 提示词里直接把「量化评分 86/100」喂给模型，再要求它"独立定性" → 模型被自己的量化分锚定，
   实测乐观率 75.5%、信心中位数 64、风险中位数 0.52，分布极窄，几乎没有区分度
2. 输出只归一枚举，`confidence/risk` 直接 float() 不裁剪：risk 若按百分制返回 42 就永远不满足
   `risk<=0.55`，confidence 返回 120 则永远满足 `>=70` —— 静默改变四色
3. 无重试；model 名硬编码
v2
- 提示词不再给分值，只给结构化量价事实；明确要求置信度用满 0~100
- v2.2：风险分已改为 `formula_risk` 公式计算（LLM 的 risk 只留档），提示词不再要求输出 risk
- 返回前统一 clip + 类型校验，并记录 model/prompt_version 供复盘
"""
import json
import re
import threading
import urllib.request

BASALT_URL = 'http://127.0.0.1:8080/v1/chat/completions'
MODEL = 'qwen4-35b-a3b'
LLM_MAX_CONCURRENCY = 3      # v2.2：全局并发上限，避免重筛 4 线程把本地大脑压垮
_LLM_SEM = threading.Semaphore(LLM_MAX_CONCURRENCY)
_NEWS_CACHE = {}            # (code, date) -> [标题]；news 盘中不变，按日缓存避免重复拉取
_NEWS_LOCK = threading.Lock()
PROMPT_VERSION = 'v7'

SYSTEM = """你是资深A股量化分析师。用户给你一只标的的量价事实与近期K线。
你只做两件事：
1. 定性判断：乐观 / 中性 / 悲观（结合量价结构、位置、资金线索；数据缺口要如实降权重）
2. 给置信度(0~100整数)。
   量价共振三条（按下面机器口径判定，你据此校准信心；不要自己改口径）：
   - 放量上涨：量比≥1.2 且 当日涨跌>0
   - 多头排列：MA5>MA10>MA20>MA60
   - MACD红柱放大：柱体>0 且 柱体较前一日放大
   置信度严格档位（扎堆 70~78 视为失败）：
   - 85~100：三条全中 且 60日位置<70% 且无超买
   - 70~84：成立两条；或三条全中但 60日位置≥70% 或 RSI6≥80（不得给 85~100）
   - 40~69：只成立一条，或信号互相矛盾
     （「信号互相矛盾」= 至少成立一条共振，但同时命中至少一条过热项；除此之外不得自行降档）
   - 0~39：RSI6≥80 / 缩量上涨 / 20日涨幅>30% / 60日位置≥95% 中任意两条同时出现
   若未三条全中：rationale 必须明确写出「缺：xxx」点名缺哪一条，禁止只写"缺一条"这类含糊说法

定性时必查三件事：
- 量价持续性：放量上涨=资金真进；缩量上涨=动能衰减；放量滞涨=出货嫌疑
- 超买与乖离：RSI≥80、或收盘/MA60 乖离>25% → 追高风险，压低置信度
- 位置：现价/年内低点已超2倍、或20日内涨幅>30% → 主升段可能结束，降仓位建议

严格输出 JSON，不要其他文字：
{"view":"乐观|中性|悲观","confidence":0-100,"rationale":"80字内核心依据（含缺项点名）","note":"一句话操作提示"}"""


def _f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d


def _fmt_features(code, name, f, recent):
    lines = [
        f"标的: {name}({code})  最新交易日: {f['date']}  收盘: {f['close']:.2f}  当日涨跌: {f['pct_chg']:+.2f}%",
        f"均线: MA5={f['ma5']:.2f} MA10={f['ma10']:.2f} MA20={f['ma20']:.2f} MA60={f['ma60']:.2f} "
        f"({'多头排列' if f['ma_bull'] else '非多头'})  MA20乖离={f.get('ma20_dev', 0):+.1f}%",
        f"MACD: DIF={f['dif']:.3f} DEA={f['dea']:.3f} 柱={f['macd_hist']:.3f} "
        f"({'金叉红柱' if f['macd_golden'] else '非金叉'}, 柱体{'放大' if f.get('hist_expand') else '收缩'})",
        f"RSI 6/12/24: {f['rsi6']:.1f}/{f['rsi12']:.1f}/{f['rsi24']:.1f}",
        f"BOLL: 上{f['boll_up']:.2f} 中{f['boll_mid']:.2f} 下{f['boll_dn']:.2f}",
        f"量比(今量/前5日均量): {f['vol_ratio']:.2f}  ATR20={f.get('atr_pct', 0):.2f}% "
        f"20日高{f['hi20']:.2f} 20日低{f['lo20']:.2f} 60日高{f['hi60']:.2f}",
        f"位置: 60日区间{f.get('pos_in_60d', 0):.0%}  52周位置{f.get('pos_in_250d', 0):.0%} "
        f"距52周高{f.get('dist_52w_hi', 0):+.1f}%",
        f"年内倍数(现价/年内低): {f.get('ytd_ratio') or '?'}x  "
        f"20日内≥5%大阳: {'有' if f.get('big_day_20') else '无'}",
        "近10日K线(日期:开/高/低/收/量):",
    ]
    # v2.2：把系统口径的共振三条逐条结论直接给模型，避免它自己按别的阈值算
    try:
        import engine as _en
        _r = _en.resonance(f)
        lines.insert(-1, f"量价共振(系统口径): {_r['n_hit']}/3 成立"
                                f"（成立: {'、'.join(_r['hits']) or '无'}；"
                                f"缺: {'、'.join(_r['missing']) or '无'}；"
                                f"过热项: {'、'.join(_r['over']) or '无'}）")
    except Exception:
        pass
    for r in recent:
        lines.append(f"  {r['date']}: {r['open']:.2f}/{r['high']:.2f}/{r['low']:.2f}/"
                     f"{r['close']:.2f}/{r.get('volume', 0):.0f}")
    return '\n'.join(lines)


def _fetch_news(code, limit=5, timeout=4):
    """新闻标题（失败即空，不阻塞定性）；v2.2 按日缓存，避免重筛时每只重复拉"""
    import datetime as _dt
    key = (code, _dt.date.today().isoformat())
    with _NEWS_LOCK:
        if key in _NEWS_CACHE:
            return _NEWS_CACHE[key]
    try:
        import akshare as ak
        import datalayer
        df = datalayer._call(ak.stock_news_em, timeout, symbol=code)
        out = []
        for r in df.head(limit).itertuples(index=False):
            t = getattr(r, '新闻标题', '') or getattr(r, 'title', '')
            if t:
                out.append(str(t)[:60])
        with _NEWS_LOCK:
            _NEWS_CACHE[key] = out
        return out
    except Exception:
        with _NEWS_LOCK:
            _NEWS_CACHE[key] = []
        return []


def _call_llm(payload, timeout=90):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(BASALT_URL, data=body,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _clean(j, raw_text, f=None):
    try:
        view = j.get('view')
        view = view if view in ('乐观', '中性', '悲观') else '中性'
        conf = float(j.get('confidence', 50))
        risk = float(j.get('risk', 0.6))
    except Exception:
        return dict(view='中性', confidence=50.0, risk=0.6, rationale=str(raw_text)[:120],
                    note='', model=MODEL, prompt_version=PROMPT_VERSION, parse_error=1)
    # 容错：模型偶尔把 risk 写成百分制
    if risk > 1.0:
        risk = risk / 100.0 if risk > 1.5 else 1.0
    risk = max(0.0, min(1.0, risk))
    conf = max(0.0, min(100.0, conf))
    out = dict(view=view, confidence=round(conf, 1), risk=round(risk, 2),
               rationale=str(j.get('rationale') or '')[:200],
               note=str(j.get('note') or '')[:80],
               model=MODEL, prompt_version=PROMPT_VERSION)
    # v2.2：按「允许区间集合」校验 LLM 信心（不裁剪，只标记，保持透明）
    if f is not None:
        try:
            import engine as _e
            ab = _e.allowed_bands(f)
            out['conf_band'] = [ab['lo'], ab['hi']]
            out['conf_bands'] = ab['bands']
            out['conf_band_reason'] = ab['reason']
            out['conf_offband'] = _e.conf_offband(f, out['confidence'])
        except Exception:
            pass
    return out


def formula_risk(f):
    """风险分 v3.1：事实联动连续公式，替代 LLM 离散锚定值（实测总重复 0.42/0.45/0.55/0.62，
    v3.0 离散加减分又锚定到基础值 0.30 → 改连续项线性计分，每票不同值）"""
    r = 0.30
    rsi6 = f.get('rsi6') or 50
    # v3：提示词「60日位置≥95%」与 resonance 的过热项都用 60 日，这里原用 250 日会导致
    # 「LLM 说位置92%偏高」但风险分给低值放行满仓；取两者较大值。
    pos = max(_f(f.get('pos_in_60d'), 0.5) if f.get('pos_in_60d') is not None else 0.0,
              _f(f.get('pos_in_250d'), 0.5) if f.get('pos_in_250d') is not None else 0.0)
    vr = f.get('vol_ratio') or 1.0
    pct = f.get('pct_chg') or 0.0
    dev = f.get('ma20_dev') or 0
    r += (rsi6 - 50) * 0.004            # 连续超买项 ±0.12
    r += (pos - 0.5) * 0.30             # 连续高位项 ±0.15
    r += max(0.0, dev) * 0.004          # 乖离项
    r += (1.0 - min(vr, 2.0)) * 0.08    # 缩量项（量比<1 加分）
    if vr < 0.8 and pct > 0: r += 0.10  # 缩量上涨=动能衰减
    if f.get('ma_bull') and vr >= 1.2 and pct > 0: r -= 0.10  # 放量多头=资金真进
    return round(max(0.10, min(0.95, r)), 2)


def analyze(code, name, f, kline, timeout=60):
    recent = kline[-10:]
    user = _fmt_features(code, name, f, recent)
    news = _fetch_news(code)
    if news:
        user += "\n近期新闻标题:\n" + '\n'.join(f"  - {t}" for t in news)
    payload = dict(model=MODEL, temperature=0.3, max_tokens=400,
                   messages=[{'role': 'system', 'content': SYSTEM},
                             {'role': 'user', 'content': user}])
    last_err = None
    for attempt in (1, 2):
        try:
            with _LLM_SEM:      # 并发闸：最多 3 只同时请求本地 LLM
                resp = _call_llm(payload, timeout=timeout)
            text = resp['choices'][0]['message']['content']
            m = re.search(r'\{.*\}', text, re.S)
            if not m:
                return dict(view='中性', confidence=50.0, risk=formula_risk(f),
                            rationale=text[:120], note='', model=MODEL,
                            prompt_version=PROMPT_VERSION, parse_error=1)
            try:
                bj = _clean(json.loads(m.group(0)), text, f)
            except Exception:
                bj = dict(view='中性', confidence=50.0, risk=0.6, rationale=text[:120],
                          note='', model=MODEL, prompt_version=PROMPT_VERSION, parse_error=1)
            bj['risk_llm'] = bj.get('risk')
            bj['risk'] = formula_risk(f)
            return bj
        except Exception as e:
            last_err = e
            if attempt == 1:
                continue
    raise last_err or RuntimeError('basalt 调用失败')
