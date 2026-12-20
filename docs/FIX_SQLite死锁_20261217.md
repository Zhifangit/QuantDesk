# v3 数据库死锁（反复卡死/502）根因与修复（2026-12-17）

## 现象
唤醒 v3 后,进程和端口都在、对外首页(静态)200,但所有数据接口(overview/healthz)
持续超时(HTTP 000),等待 45 秒+ 不恢复。不是启动慢,是死锁。

## 定位过程
1. py-spy 抓栈:v3 进程(如 3806)的多个 AnyIO worker 线程**全部卡在
   `latest_trade_date (quantdb.py:562)`**,即 `SELECT MAX(date) FROM kline` 这个简单读。
2. 独立 sqlite 连接用 2 秒超时都拿不到读锁 → 确认数据库被锁死。
3. fuser 显示只有 v3 进程开着库;WAL 0 字节、shm 停在启动时刻 → 锁是进程内部连接互相持有。
4. 杀掉 v3 进程后锁释放、查询恢复 → 坐实是进程内连接死锁。

## 根因
`quantdb.py` 的 `get_conn()` 里,**每个新连接都执行 `PRAGMA journal_mode=WAL`**。
但 WAL 是库级持久属性,这个 PRAGMA 需要拿库级锁。冷启动时多个请求并发、每个
`db_ctx()` 都新建连接并试图设 WAL,互相争抢库级锁 → 全部读线程卡死在
latest_trade_date,形成死锁。这是"唤醒后有时几十秒打不开"的真正原因。

## 修复（v3 + v4 两版 quantdb.py 同步）
- `get_conn()` 里**删除**每次连接的 `PRAGMA journal_mode=WAL`(保留连接级的
  busy_timeout/synchronous/foreign_keys,这些每次设无害)。
- `_init_db()` 里在 `_INIT_LOCK` 内、建 schema 前**只设一次** WAL。

## 验证
- 重启 v3 加载修复后,并发 20 个 healthz 请求:全部 200(0.24~0.97s),无一超时。
- 压测后连续 10 次 healthz:10/10 成功。
- 独立直查数据库:0.175s。
- 对外首页 + 数据接口:均 200。

## 附带确认
- 昨晚更换的 LLM(deepseek-v4.1-flash,qianwenaiapi 端点)在进程重启后配置仍在,
  `/api/llm/test` 实测 0.78s 通过。healthz 里 basalt:false 仅是 probe 缓存未刷新,非故障。
