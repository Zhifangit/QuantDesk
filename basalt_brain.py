# -*- coding: utf-8 -*-
"""basalt 深析：去锚定提示词 + 输出校验 + 重试 + 版本记录 + 多通道 + 公式兜底"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get('QUANTDESK_LLM_CONFIG') or os.path.join(BASE_DIR, 'llm_config.json')

PROMPT_VERSION = 'v8'
FORMULA_MODEL = 'formula-v1'

# 默认留空：没配置任何通道时直接走本地公式算法（不发请求、不撞端口、不等待）
DEFAULTS = dict(
    enabled=True,
    url='',
    models=[],
    api_key='',
    providers=None,             # 可选：多供应商数组，见 llm_config.example.json
    timeout=90,
    max_tokens=400,
    temperature=0,  # v2.3 专家团：确定性解码，评分可复现
    retry=2,
    min_interval=0,             # 两次调用之间的最小间隔（秒），用于避开免费档 RPM 限流
    fallback='formula',         # formula | neutral
    fallback_conf_cap=65,       # 公式兜底时信心上限（压到满仓门槛 70 之下）
)

LLM_MAX_CONCURRENCY = 3      # v2.2：全局并发上限，避免重筛 4 线程把本地大脑压垮
_LLM_SEM = threading.Semaphore(LLM_MAX_CONCURRENCY)
_NEWS_CACHE = {}            # (code, date) -> [标题]；news 盘中不变，按日缓存避免重复拉取
_NEWS_LOCK = threading.Lock()


def _f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d


def _load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as fp:
            raw = json.load(fp)
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in DEFAULTS and v is not None:
                    cfg[k] = v
    except FileNotFoundError:
        pass
    except Exception:
        pass  # 配置坏了不该让整个服务起不来，退回默认值
    env = os.environ
    if env.get('QUANTDESK_LLM_URL'):
        cfg['url'] = env['QUANTDESK_LLM_URL'].strip()
    if env.get('QUANTDESK_LLM_MODEL'):
        cfg['models'] = [x.strip() for x in env['QUANTDESK_LLM_MODEL'].split(',') if x.strip()]
    if env.get('QUANTDESK_LLM_KEY'):
        cfg['api_key'] = env['QUANTDESK_LLM_KEY'].strip()
    if env.get('QUANTDESK_LLM_ENABLED', '').lower() in ('0', 'false', 'off'):
        cfg['enabled'] = False
    if not isinstance(cfg.get('models'), (list, tuple)) or not cfg['models']:
        cfg['models'] = list(DEFAULTS['models'])
    cfg['models'] = [str(m) for m in cfg['models'] if str(m).strip()]
    return cfg


CFG = _load_config()


def _endpoints():
    """把配置摊平成「通道列表」：[{name,url,models,key}]，按顺序降级。

    优先用 providers（多供应商，每个供应商独立限流池）；没有就退回单 url/models/api_key。
    """
    out = []
    for i, p in enumerate(CFG.get('providers') or []):
        if not isinstance(p, dict):
            continue
        url = (p.get('url') or '').strip()
        models = [str(m).strip() for m in (p.get('models') or []) if str(m).strip()]
        if not url or not models:
            continue
        out.append(dict(name=p.get('name') or f'provider{i + 1}', url=url, models=models,
                        key=(p.get('api_key') or '').strip(),
                        thinking=(p.get('thinking') or '').strip().lower()))
    if not out:
        out.append(dict(name='自定义通道', url=(CFG.get('url') or '').strip(),
                        models=list(CFG.get('models') or []),
                        key=(CFG.get('api_key') or '').strip(),
                        thinking=(CFG.get('thinking') or '').strip().lower()))
    return out


ENDPOINTS = _endpoints()

# 兼容旧代码（app.py / gelhon.py 直接读这两个常量）
BASALT_URL = ENDPOINTS[0]['url']
MODEL = ENDPOINTS[0]['models'][0] if ENDPOINTS[0]['models'] else ''


def reload_config():
    """从 llm_config.json 重新加载配置并重建通道表——设置页保存后立即生效，不必重启服务。

    返回 (ok, msg)。配置非法时保留原配置，避免把服务搞成不可用。
    """
    global CFG, ENDPOINTS, BASALT_URL, MODEL
    try:
        new_cfg = _load_config()
    except Exception as e:
        return False, f'配置加载失败: {str(e)[:120]}'
    CFG = new_cfg
    ENDPOINTS = _endpoints()
    BASALT_URL = ENDPOINTS[0]['url'] if ENDPOINTS else ''
    MODEL = ENDPOINTS[0]['models'][0] if ENDPOINTS and ENDPOINTS[0]['models'] else ''
    # 换通道后旧的探活/熔断结果不再有效
    _PROBE['at'], _PROBE['ok'] = 0.0, False
    _COOL.clear()
    # gelhon 等模块持有旧常量引用，这里同步一遍
    try:
        import gelhon
        gelhon.BASALT_URL = BASALT_URL
        gelhon.MODEL = MODEL
    except Exception:
        pass
    return True, 'ok'


def save_config(url=None, api_key=None, model=None, enabled=True, timeout=None):
    """把设置页填的三个字段写进 llm_config.json（单通道形态），随后热重载。

    url / api_key / model 全空 = 关闭 LLM，直接走本地公式算法。
    密钥留空但地址/模型没变 = 保留原密钥（设置页不回显密钥，留空是「不修改」而非「清除」）。
    """
    cfg = {}
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as fp:
            raw = json.load(fp)
        if isinstance(raw, dict):
            cfg = raw
    except Exception:
        pass
    url = (url or '').strip()
    api_key = (api_key or '').strip()
    model = (model or '').strip()
    # 留空且地址/模型与现有通道一致 → 沿用原密钥，避免「只改地址忘填密钥」把 Key 抹掉
    if not api_key and url:
        for e in _endpoints():
            if (e.get('url') or '').strip() == url:
                old = (e.get('key') or '').strip()
                if _api_key(old):
                    api_key = old
                break
    cfg['enabled'] = bool(enabled)
    # 单通道形态：清掉 providers，避免旧的 basalt/deepseek 残留继续被使用
    cfg.pop('providers', None)
    # 清掉描述旧多通道架构的注释键：新用户看到「本地 8080 / Tailscale」只会困惑，
    # 且旧副本里的密钥提示不该跟着分发包走
    for stale in ('_providers_说明', '_其他免费通道_备用', '_通道说明', '_安全提示'):
        cfg.pop(stale, None)
    if url and model:
        cfg['url'] = url
        cfg['models'] = [model]
        cfg['api_key'] = api_key
    else:
        cfg['url'] = ''
        cfg['models'] = []
        cfg['api_key'] = ''
    if timeout:
        try:
            cfg['timeout'] = int(timeout)
        except Exception:
            pass
    cfg['_说明'] = ('LLM 通道配置。url / api_key / models 三处留空 = 不调用任何大模型，'
                  '直接用本地公式算法出结论。改完在设置页保存即生效，无需重启。')
    tmp = CONFIG_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fp:
        json.dump(cfg, fp, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)
    return reload_config()


def _ep_reachable(ep, timeout=0.4):
    """通道是否真能连上：云端看有没有真 Key，本地看端口是否在听。

    只看 _ep_ok 不够——本地地址永远通过，但 8080 没起服务时它其实用不了，
    设置页回填就会显示一个假的"当前通道"。
    """
    url = (ep.get('url') or '').strip()
    if not url.startswith('http'):
        return False
    if _is_local(url):
        import socket
        try:
            host = '127.0.0.1'
            rest = url.split('//', 1)[1]
            hostport = rest.split('/', 1)[0]
            if ':' in hostport:
                host, port = hostport.rsplit(':', 1)
            else:
                port = '443' if url.startswith('https') else '80'
            if host in ('localhost', '0.0.0.0'):
                host = '127.0.0.1'
            s = socket.create_connection((host, int(port)), timeout=timeout)
            s.close()
            return True
        except Exception:
            return False
    return bool(_api_key(ep.get('key')))


def config_view():
    """给设置页回填用的当前配置（api_key 脱敏，只回是否已填）。

    回填「当前真正会用到的通道」：优先第一个真能连上的通道，再退到第一个有地址的。
    直接取 ENDPOINTS[0] 会误导——本地 8080 常没起服务，真正干活的是后面的云端通道。
    """
    ep = None
    for e in ENDPOINTS:
        if _ep_reachable(e):
            ep = e
            break
    if ep is None:
        for e in ENDPOINTS:
            if (e.get('url') or '').strip():
                ep = e
                break
    url = (ep.get('url') or '').strip() if ep else ''
    models = list(ep.get('models') or []) if ep else []
    return dict(url=url, model=(models[0] if models else ''),
                has_key=bool(_api_key(ep.get('key'))) if ep else False,
                enabled=bool(CFG.get('enabled')),
                mode=('llm' if is_configured() else 'formula'))


def _is_local(url):
    return ('127.0.0.1' in url) or ('localhost' in url) or ('0.0.0.0' in url)


# 占位符识别：按子串匹配，避免每加一个供应商就要维护精确字符串
PLACEHOLDER_MARKS = ('在这里填', '填你的', '在这里', 'your_api_key', 'your-api-key',
                     'sk-xxx', '你的key', '你的Key', '<', 'todo')


def _api_key(key=None):
    k = (key if key is not None else CFG.get('api_key') or '').strip()
    if not k:
        return ''
    low = k.lower()
    if any(m.lower() in low for m in PLACEHOLDER_MARKS):
        return ''
    return k


def _ep_ok(ep):
    url = (ep.get('url') or '').strip()
    if not url.startswith('http'):
        return False
    if _is_local(url):
        return True
    return bool(_api_key(ep.get('key')))


def is_configured():
    """LLM 是否真的可用：至少一个通道可用（云端必须配了真 Key），否则直接走公式兜底，不去撞 401"""
    if not CFG.get('enabled'):
        return False
    return any(_ep_ok(ep) for ep in ENDPOINTS)


def describe():
    """给 /api/llm 用的脱敏状态"""
    now = time.time()
    return dict(enabled=bool(CFG.get('enabled')), configured=is_configured(),
                url=BASALT_URL, models=list(ENDPOINTS[0]['models']),
                has_key=bool(_api_key(ENDPOINTS[0].get('key'))),
                local=_is_local(BASALT_URL),
                providers=[dict(name=e['name'], url=e['url'], models=e['models'],
                                has_key=bool(_api_key(e.get('key'))), usable=_ep_ok(e),
                                thinking=e.get('thinking') or 'default')
                           for e in ENDPOINTS],
                fallback=CFG.get('fallback'), timeout=CFG.get('timeout'),
                max_tokens=CFG.get('max_tokens'), temperature=CFG.get('temperature'),
                min_interval=CFG.get('min_interval'),
                config_path=CONFIG_PATH, prompt_version=PROMPT_VERSION,
                usage=dict(_USAGE),
                cooling={k: int(t - now) for k, t in _COOL.items() if t > now})


def _headers(key=None):
    h = {'Content-Type': 'application/json'}
    k = _api_key(key)
    if k:
        h['Authorization'] = 'Bearer ' + k
    return h


_PROBE = {'at': 0.0, 'ok': False}
# 真实 token 用量累计（进程内，重启清零），用于估算账单
_USAGE = {'calls': 0, 'prompt': 0, 'completion': 0, 'cached': 0, 'reasoning': 0}


def _acc_usage(resp):
    u = resp.get('usage') or {}
    if not u:
        return
    _USAGE['calls'] += 1
    _USAGE['prompt'] += int(u.get('prompt_tokens') or 0)
    _USAGE['completion'] += int(u.get('completion_tokens') or 0)
    _USAGE['cached'] += int(u.get('prompt_cache_hit_tokens')
                            or (u.get('prompt_tokens_details') or {}).get('cached_tokens') or 0)
    rd = u.get('completion_tokens_details')
    if isinstance(rd, dict):
        _USAGE['reasoning'] += int(rd.get('reasoning_tokens') or 0)


# 熔断：某通道的某模型返回 429（云端免费档晚高峰常态）后，冷却期内直接跳过，
# 避免每只票都白撞一次；不同供应商是独立限流池，所以 key 里带 url
_COOL = {}
COOL_SECONDS = 120
_LAST_CALL = {'at': 0.0}


def _throttle():
    """调用最小间隔：免费档常按 RPM 限流，连续猛打必然 429"""
    gap = float(CFG.get('min_interval') or 0)
    if gap <= 0:
        return
    wait = _LAST_CALL['at'] + gap - time.time()
    if wait > 0:
        time.sleep(min(wait, gap))
    _LAST_CALL['at'] = time.time()


def _post(url, payload, timeout, key=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'),
                                 headers=_headers(key))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def chat_text(messages, max_tokens=None, temperature=None, timeout=None):
    """按「供应商 → 模型」顺序降级 + 429 熔断 / 5xx 退避。返回 (text, model, err)"""
    timeout = timeout or CFG['timeout']
    max_tokens = int(max_tokens or CFG['max_tokens'])
    temperature = CFG['temperature'] if temperature is None else temperature
    retry = max(1, int(CFG.get('retry') or 2))
    last = None
    now = time.time()
    for ep in ENDPOINTS:
        if not _ep_ok(ep):
            last = f'{ep["name"]}: 未配置 Key'
            continue
        for model in ep['models']:
            ck = f'{ep["url"]}|{model}'
            until = _COOL.get(ck, 0)
            if until > now:
                last = f'{model}: 冷却中({int(until - now)}s)'
                continue
            mt = max_tokens
            for attempt in range(1, retry + 1):
                try:
                    _throttle()
                    payload = dict(model=model, temperature=temperature,
                                   max_tokens=mt, messages=messages)
                    # 思考开关：DeepSeek 默认开启，reasoning 计入输出 token（实测占 93%）
                    th = ep.get('thinking')
                    if th in ('disabled', 'off', 'false'):
                        payload['thinking'] = {'type': 'disabled'}
                    elif th in ('enabled', 'on', 'true'):
                        payload['thinking'] = {'type': 'enabled'}
                    with _LLM_SEM:      # 并发闸：最多 3 只同时请求
                        resp = _post(ep['url'], payload, timeout, ep.get('key'))
                    _acc_usage(resp)
                    msg = (resp.get('choices') or [{}])[0].get('message') or {}
                    txt = msg.get('content') or ''
                    if not txt.strip():
                        # 思考型模型把 max_tokens 吃光 → 正文为空，放大额度再试一次
                        last = f'{model}: 空回复(可能被思考占满)'
                        if attempt < retry:
                            mt = max(2048, mt * 4)
                            continue
                        break
                    return txt, model, None
                except urllib.error.HTTPError as e:
                    last = f'{model}: HTTP {e.code}'
                    if e.code == 429:
                        # 限流：不重试同一模型，熔断后降级到下一个模型/供应商
                        _COOL[ck] = time.time() + COOL_SECONDS
                        break
                    if e.code in (500, 502, 503, 504) and attempt < retry:
                        time.sleep(2.0 * attempt)
                        continue
                    break
                except Exception as e:
                    last = f'{model}: {str(e)[:80]}'
                    if attempt < retry:
                        continue
                    break
    return '', None, last or 'LLM 调用失败'


def probe(timeout=5, ttl=60):
    """/healthz 用：探活「任一」通道即可。带 60s 缓存，避免每次健康检查都真打一次云端请求"""
    if not is_configured():
        return False
    now = time.time()
    if _PROBE['at'] and now - _PROBE['at'] < ttl:
        return _PROBE['ok']
    ok = False
    for ep in ENDPOINTS:
        if not _ep_ok(ep):
            continue
        url = ep['url'].replace('/chat/completions', '/models')
        try:
            req = urllib.request.Request(url, headers=_headers(ep.get('key')))
            with urllib.request.urlopen(req, timeout=timeout) as r:
                ok = r.status == 200
        except Exception:
            try:
                txt, _, _ = chat_text([{'role': 'user', 'content': 'ping'}],
                                      max_tokens=8, timeout=timeout)
                ok = bool(txt.strip())
            except Exception:
                ok = False
        if ok:
            break
    _PROBE['at'], _PROBE['ok'] = now, ok
    return ok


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
        f"距52周高{f.get('dist_52w_hi', 0):+.1f}%  20日涨幅{f.get('chg20', 0):+.1f}%",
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


def _extract_json(txt):
    """稳健提取 LLM 输出里的第一个完整 JSON 对象。

    原用 re.search(r'\\{.*\\}', re.S) 贪婪匹配：模型先给示例 JSON 再给答案、
    或 rationale 末尾带说明文字时，会把整段吞进去导致 json.loads 失败 → 静默降级。
    改为从每个 '{' 位置用 JSONDecoder.raw_decode 尝试，取第一个解析成功且为 dict 的。
    """
    if not txt:
        return None
    dec = json.JSONDecoder()
    for i, ch in enumerate(txt):
        if ch != '{':
            continue
        try:
            obj, _ = dec.raw_decode(txt, i)
            if isinstance(obj, dict):
                return obj
        except (ValueError, json.JSONDecodeError):
            continue
    return None


def _clean(j, raw_text, f=None):
    try:
        view = j.get('view')
        view = view if view in ('乐观', '中性', '悲观') else '中性'
        conf = float(j.get('confidence', 50))
        # risk 键缺失或为 null 时默认 0.6。
        _rk = j.get('risk')
        risk = float(_rk) if _rk is not None else 0.6
    except Exception:
        # 异常输出（[{...}]、纯字符串、confidence 非数值等）不得伪装成正常结论
        return dict(view='中性', confidence=50.0, risk=0.6, rationale=str(raw_text)[:120],
                    note='', model=MODEL, prompt_version=PROMPT_VERSION,
                    conf_offband=0, conf_bands=[], fallback=1, parse_error=1,
                    conf_hits=None, conf_miss='')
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
            rr = _e.resonance(f)
            out['conf_hits'] = rr['n_hit']
            out['conf_miss'] = '+'.join(rr['missing']) or '无'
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
    # 位置字段缺失时默认 0.5（中性），与其他字段同口径。
    pos = max(_f(f.get('pos_in_60d'), 0.5) if f.get('pos_in_60d') is not None else 0.5,
              _f(f.get('pos_in_250d'), 0.5) if f.get('pos_in_250d') is not None else 0.5)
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


def formula_view(f):
    """无 LLM 时的等价替代：把 SYSTEM 提示词里的档位规则逐条翻成公式。

    档位与 engine.allowed_bands（=提示词）同源；档内用连续量（风险分）插值，
    避免像 LLM 那样扎堆同一个值。返回 (view, confidence, why)。
    """
    import engine as _e
    ab = _e.allowed_bands(f)
    r = _e.resonance(f)
    hits, over = r['n_hit'], len(r['over'])
    lo, hi = ab['lo'], ab['hi']
    risk = formula_risk(f)
    q = 1.0 - max(0.0, min(1.0, (risk - 0.10) / 0.85))
    conf = round(lo + q * (hi - lo), 1)
    if over >= 2:
        view = '悲观'
    elif hits >= 2 and over <= 1:
        view = '乐观'
    else:
        view = '中性'
    why = f'共振{hits}/3({("、".join(r["hits"]) or "无")})，超买项{over}({("、".join(r["over"]) or "无")})，风险{risk:.2f}'
    return view, conf, why


def fallback_result(f, reason='', parse_error=0, raw_text=''):
    """LLM 不可用 / 解析失败时的替代结论（默认公式档位，不再锁死"满仓猛干"）"""
    if (CFG.get('fallback') or 'formula') == 'neutral':
        bj = dict(view='中性', confidence=40.0, risk=0.65,
                  rationale=f'basalt不可用({str(reason)[:40]})，仅量化分', note='',
                  model='none', prompt_version=PROMPT_VERSION)
    else:
        view, conf, why = formula_view(f)
        # 兜底口径必须保守：乐观降为中性、信心压到满仓门槛下，
        # 确保 LLM 不可用只会降档/不变、绝不升级。
        if view == '乐观':
            why += '（兜底强制中性：LLM不可用不升级档位）'
            view = '中性'
            conf = min(conf, float(CFG.get('fallback_conf_cap', 65)))
        head = f'公式兜底({str(reason)[:36]})：' if reason else '公式定性：'
        bj = dict(view=view, confidence=conf, risk=formula_risk(f),
                  rationale=(head + why)[:200], note='',
                  model=FORMULA_MODEL, prompt_version=PROMPT_VERSION)
    bj['fallback'] = 1
    bj['risk_llm'] = None
    # 公式兜底由 resonance/allowed_bands 同一套口径算出，天然在档内；仅补齐字段免得下游 KeyError
    bj.setdefault('conf_offband', 0)
    bj.setdefault('conf_bands', [])
    bj.setdefault('conf_hits', None)
    bj.setdefault('conf_miss', '')
    if parse_error:
        bj['parse_error'] = 1
        if raw_text:
            bj['rationale'] = str(raw_text)[:120]
    return bj


def analyze(code, name, f, kline, timeout=60):
    """返回结论 dict。LLM 不可用时自动降级为公式档位（不抛异常，调用方不用再兜一层）。"""
    if not is_configured():
        return fallback_result(f, reason='未配置 LLM')
    recent = kline[-10:]
    user = _fmt_features(code, name, f, recent)
    news = _fetch_news(code)
    if news:
        user += "\n近期新闻标题:\n" + '\n'.join(f"  - {t}" for t in news)
    txt, model, err = chat_text([{'role': 'system', 'content': SYSTEM},
                                 {'role': 'user', 'content': user}],
                                max_tokens=CFG['max_tokens'], timeout=timeout)
    if not txt.strip():
        return fallback_result(f, reason=err or '调用失败')
    parsed = _extract_json(txt)
    if parsed is None:
        return fallback_result(f, reason='未返回 JSON', parse_error=1, raw_text=txt)
    try:
        bj = _clean(parsed, txt, f)
    except Exception:
        return fallback_result(f, reason='JSON 解析失败', parse_error=1, raw_text=txt)
    bj['risk_llm'] = bj.get('risk')
    bj['risk'] = formula_risk(f)     # 风险分始终取公式（v3.1 起）
    # 记录真实应答模型（多通道降级后不失真）。
    bj['model'] = model or bj.get('model') or MODEL
    return bj