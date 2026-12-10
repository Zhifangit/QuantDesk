# QuantDesk 部署说明（云主机 / 另一台机器）

本包是 QuantDesk v2.2+（含 12-10 合并 WorkBuddy 云端 v3 的 LLM 多通道架构）。
代码与原 Windows 版一致，补了跨平台启动脚本 `run.sh`。

## 1. 依赖

Python 3.11（3.10/3.12 应该也能跑，3.11 实测）。

```bash
pip install -r requirements.txt
```

`akshare` 依赖较重（会带 pandas/lxml/beautifulsoup4），装完约 200MB。

## 2. 启动

**Linux / macOS**

```bash
chmod +x run.sh
./run.sh --daemon          # 后台跑，日志 data/quantdesk.out
./run.sh --stop            # 停止
```

**Windows**

```
start_quantdesk.bat        # 双击；-stop 停止
```

> Windows 的 `start_quantdesk.ps1` 里写死了 `C:\QuantDesk` 和
> `C:\TradingAgentsCN\vendors\python\python.exe`。换机器请改这两处，或直接用 `python app.py` 前台跑。

## 3. 访问

- 默认 `http://127.0.0.1:4917`，只绑本机。
- 要从外部访问：`export QUANTDESK_HOST=0.0.0.0`（或 `QUANTDESK_HOST=0.0.0.0 ./run.sh --daemon`）。
  **注意**：这是个人量化看板，没有登录鉴权，公网暴露等于把持仓和自选股公开，务必加防火墙白名单或反向代理鉴权。

## 4. LLM 配置

默认走本机 basalt（`http://127.0.0.1:8080/v1`，模型 `qwen4-35b-a3b`）。
要换/加通道：复制 `llm_config.example.json` 为 `llm_config.json`，填 `providers` 数组
（按顺序降级，每个供应商独立限流池；占位 Key 的供应商自动跳过）。
环境变量 `QUANTDESK_LLM_URL / QUANTDESK_LLM_MODEL / QUANTDESK_LLM_KEY` 优先级最高。
改完重启。验证：

```bash
curl -s -X POST http://127.0.0.1:4917/api/llm/test   # 返回 "ok":true 即通
curl -s http://127.0.0.1:4917/api/llm                # 看通道状态与累计 token 用量
```

没配 Key 也能跑：自动降级到公式档位定性（数据同步、筛选、价位线、台账、回测都不受影响），
只是没有自然语言解读，且兜底口径强制保守（乐观降中性、信心压到满仓门槛下，绝不升级档位）。

## 5. 数据

- 包里**不含** `data/quant.db`。首次启动会建空库，跑第一次「盘后跑一轮」时全量同步（约 5~8 分钟，K 线 5000+ 只）。
- 想把本机的自选股 / 设置 / 台账 / 历史 K 线一起搬过去：把本机 `C:\QuantDesk\data\quant.db`
  拷到新机器的 `data/` 下即可（先停服务再拷）。
- 数据库是 SQLite + WAL，单文件，直接 scp 就行。

## 6. 每日动线

| 时间 | 动作 |
|---|---|
| 9:25–9:30 | 竞价策略（仅这 5 分钟有效） |
| 9:30–15:00 | 开盘再评估 / 盘中重筛 |
| **15:05 后** | 盘后跑一轮（当日 bar 定稿 + 台账重算） |

## 7. 已知情况

- 外部情报里的「情绪时序」接口经常 30 秒超时，已改成各步独立容错，不影响其他同步。
- 盘中模块的成交量进度曲线是硬编码经验值，节假日/半日市会失真。
- 台账样本目前远低于 40 笔 / 10 个交易日的调参门槛，不要据当前统计调参数。
- 评分冻结期（走势日志 <10 交易日）内不动评分/阈值；详见 `docs/HANDOFF.md`。