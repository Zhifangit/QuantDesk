# QuantDesk 部署指南

**v4.1.0** · 适用于 Windows / Linux / macOS 单机部署

> v4.1 第二次审计修订：请先读 `docs/RELEASE_NOTES_V4_1_20261216.md` 与 `docs/AUDIT_ROUND2_20261216.md`。v4.0 的 +106% 回测含前视，v4.1 现实口径见发布说明；本指南的通用部署命令仍适用。

本包为完整可运行版本，包含全部源码、前端资源与跨平台启动脚本。**无需任何 API Key 即可运行**——LLM 仅为可选增强，配置方式见第 4 节。

解压到任意目录均可运行：启动脚本以自身所在目录为基准，不依赖固定安装路径。具体命令见第 2 节。

## 1. 依赖

Python 3.11（3.10 / 3.12 亦兼容，3.11 为实测版本）。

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
start_quantdesk.vbs        # 双击启动，全程无窗口（推荐）
start_quantdesk.bat        # 双击启动（会先弹一次控制台）
stop_quantdesk.vbs         # 停止
start_quantdesk.bat -stop  # 停止（命令行方式）
```

> 启动脚本以**自身所在目录**为基准（`$PSScriptRoot`），解压到任意路径（`D:\tools\quantdesk`、
> `E:\qdesk` 等）都能直接运行，无需修改任何路径。
>
> Python 解释器按以下顺序自动探测：`QUANTDESK_PYTHON` 环境变量 → 包内 `.venv\Scripts\python.exe`
> → 包内 `python.exe` → 系统 `PATH` 里的 `python` / `python3` / `py`。
> 若都找不到，请先安装 Python 3.11 并加入 PATH，或设置 `QUANTDESK_PYTHON` 指向解释器。

## 3. 访问

- 默认 `http://127.0.0.1:4917`，只绑本机。
- 要从外部访问：`export QUANTDESK_HOST=0.0.0.0`（或 `QUANTDESK_HOST=0.0.0.0 ./run.sh --daemon`）。
  **注意**：这是个人量化看板，没有登录鉴权，公网暴露等于把持仓和自选股公开，务必加防火墙白名单或反向代理鉴权。

## 4. LLM 配置（可选，包内默认为空）

**本包开箱即用，不需要任何大模型或 API Key。** 默认配置为空，系统会用内置公式算法产出全部结论
（数据同步、筛选、价位线、台账、回测完全不受影响，只是没有自然语言解读）。

需要 AI 深析时，两种方式任选：

**方式一：网页设置（推荐，即时生效无需重启）**

启动后打开「设置 → LLM 设置」，填三个字段 → 点「保存并生效」：

| 字段 | 示例 |
|---|---|
| API 地址 | `https://api.deepseek.com/chat/completions` |
| API 密钥 | `sk-...`（本地模型可留空） |
| 模型名称 | `deepseek-chat` |

点「🧪 连通测试」可先验证；点「清空（改用本地算法）」可随时回到零依赖模式。
地址与模型名必须同时填写或同时留空，否则会被拒绝。

**方式二：编辑配置文件**

把 `llm_config.example.json` 复制为 `llm_config.json`，填入自己的 `url` / `models` / `api_key`，重启服务。

任何 OpenAI 兼容接口都能用，例如：

```
DeepSeek     https://api.deepseek.com/chat/completions                            deepseek-chat
通义千问      https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions   qwen-plus
魔搭         https://api-inference.modelscope.cn/v1/chat/completions              Qwen/Qwen3-8B
本地 Ollama  http://127.0.0.1:11434/v1/chat/completions                           qwen2.5:14b
```

环境变量 `QUANTDESK_LLM_URL / QUANTDESK_LLM_MODEL / QUANTDESK_LLM_KEY` 优先级最高，
`QUANTDESK_LLM_ENABLED=0` 可强制关闭。

验证：

```bash
curl -s -X POST http://127.0.0.1:4917/api/llm/test   # 返回 "ok":true 即通
curl -s http://127.0.0.1:4917/api/llm                # 看通道状态与累计 token 用量
curl -s http://127.0.0.1:4917/api/llm/config         # 看当前配置与模式(llm|formula)
```

无 LLM 时兜底口径强制保守：乐观降为中性、信心压到满仓门槛之下，**只会降档不会升级**，
所以开不开 LLM 不影响结论的安全性，只影响解读的丰富度。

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
- 评分冻结期（走势日志 <10 交易日）内不要调评分/阈值；这是个人使用阶段的约定，可按需忽略。