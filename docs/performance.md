# GoClip 性能与恢复验证

## 混合负载

Windows 单机，Python 3.11，API、Worker、发压端分进程，Docker MySQL 8 / Redis 7 / RabbitMQ 3。10 万合成用户、10 万视频、100 万观看事件，测试过程中继续写入。两版共用实验数据库及新索引，依次测试、不重置热度和缓存外部状态。旧版为工作区 `d9ac15a` 快照叠加 `7159771` 变更文件，非完整历史克隆。每档发压 15 秒另计收尾；闭环请求，推荐/搜索/点赞/评论/上传权重 45/25/20/9/1。上传成功指受理，不代表处理完成。RPS 包含错误。表内链接包含延迟分位数、资源及队列采样。

| 组别 | 并发 | 请求 | RPS | 推荐 P95 ms | 搜索 P95 ms | 错误 | 主机内存峰值 % |
|---|---:|---:|---:|---:|---:|---:|---:|
|[第一轮原版](perf-baseline.json)|50|736|46.91|2781.0|2812.0|0|95.8|
|[第一轮原版](perf-baseline.json)|100|740|45.76|4984.0|6047.0|0|95.4|
|[第一轮中间版](perf-intermediate.json)|50|654|41.77|3172.0|2766.0|0|95.9|
|[第一轮中间版](perf-intermediate.json)|100|694|42.34|5813.0|6344.0|2|97.0|
|[第二轮新版](perf-updated.json)|50|583|37.35|3625.0|4110.0|0|97.2|
|[第二轮新版](perf-updated.json)|100|670|41.43|6860.0|6750.0|0|98.6|
|[第二轮原版](perf-control.json)|50|680|42.13|2719.0|2422.0|0|97.1|
|[第二轮原版](perf-control.json)|100|702|43.37|4890.0|5171.0|0|97.1|
|[独立复测原版](perf-isolated-baseline.json)|50|665|42.35|3609.0|2985.0|0|97.0|
|[独立复测原版](perf-isolated-baseline.json)|100|769|47.92|5203.0|6468.0|2|97.2|
|[独立复测新版](perf-isolated-release.json)|50|894|50.45|2391.0|2453.0|0|99.0|
|[独立复测新版](perf-isolated-release.json)|100|553|34.06|6719.0|6610.0|1|99.6|

本轮镜像构建结束后，旧版与新版依次执行。50 并发吞吐 42.35 → 50.45 RPS，推荐 P95 3609.0 → 2391.0 ms；100 并发吞吐 47.92 → 34.06 RPS，推荐 P95 5203.0 → 6719.0 ms。单轮样本不可当作持续容量。

第一轮中间版仅有单词查询优化与监控改造，100 并发发生一次连接错误和一次上传限流。第二轮已拆分公共候选、合并关注与近期互动查询、加入 orjson，和镜像构建有重叠；独立复测在镜像导出后进行。前两轮采样没有记录连接获取总耗时，独立复测修正了指标名。以上短测受主机资源、写入历史与请求排队影响，不能用作生产容量承诺。尚未证实混合吞吐稳定提升。建议后续分机发压，固定数据库快照，按相同顺序交叉重复，并同时采集排队、锁和序列化耗时。

## 单关键词查询

原查询对每个视频执行分组、计数、排序，MySQL 计划出现临时表和 filesort。由于主键是 `(term,video_id)`，只有一个词时每个命中计数必为 1。新查询按 `term_top(term,created_at DESC,video_id ASC)` 读取前 60 条，多词保留原评分。在同一连接交替执行两种 SQL，每词 2 组预热、10 组计时，每次都验证 60 个 ID 及顺序一致。时间包括本地数据库往返，不含 HTTP 或模型。

| 词项 | 原查询中位数 ms | 新查询中位数 ms | 耗时降幅 |
|---|---:|---:|---:|
|redis|23.903|2.063|91.4%|
|python|23.855|2.115|91.1%|
|旅行|23.331|2.317|90.1%|

[执行计划和逐次用时](perf-term.json)。这里的加速只适用于上述 SQL，不能外推到整个搜索接口。

## 故障演练

运行 `scripts/recovery.py`：12,261,912 字节 MP4 分两片，错误校验值、缺片完成请求均被拒绝。API 重启后找回首片，重复提交返回同一视频 ID。强制结束已领取任务的 Worker，6 秒测试租约下第 2 次领取完成，10.92 秒后发布，Range 读取返回 206。另有测试模拟向量第二批失败、缺失向量补偿、越权重试与并发重试、语音窗口重试和迁移降级后再升级。

## 复现

在项目目录安装 `requirements-dev.txt` 并激活虚拟环境。只在隔离实验端口空闲时运行。将旧版项目代码置于 `.goclip/baseline/` 才能使用 `--before`；本机已保留基线，源码包不包括旧版。依次执行：

```powershell
docker compose -p goclip_bench -f deployments/lab.yml up -d --wait
python scripts/seed.py
python scripts/recovery.py
python scripts/term_bench.py
python scripts/mixed.py --before --seconds 15 --steps 50 100 --output mixed
python scripts/mixed.py --seconds 15 --steps 50 100 --output verified
docker compose -p goclip_bench -f deployments/lab.yml down
```

每次报告在 `.goclip/bench`。实验脚本禁用本地模型和 `.env`。服务端连接池等待可查 `goclip_pool_wait_seconds`，推荐和搜索分阶段耗时见 `goclip_stage_seconds`。
