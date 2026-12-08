# 热点雷达（Trend Radar）

自托管的多平台热点采集、跨平台共识分析与每日早报推送系统——用客观的多平台热度共识对抗个性化算法的信息茧房。

## 它做什么

- 每 30 分钟采集一轮：微博 / 百度 / 知乎 / B站 热搜（共识核心）+ GitHub trending / Hacker News / V2EX（开发者板块，直出）
- 同一事件在各平台的不同词条被 LLM 归并成一个事件，计算共识分（平台覆盖数 × 排名 + 上升速度）
- 入围候选事件由 LLM 生成一句话摘要与重要度（⭐1-5）
- 每天早上（默认 07:30）推送一封"最值得知道的 5 件事"早报（邮件）
- 网页仪表盘随时查看：事件总榜、共识分曲线、开发者板块

## 快速开始（Docker）

```bash
cp .env.example .env
# 编辑 .env：填入 TRENDRADAR_ZHIPU_API_KEY、SMTP 配置、TRENDRADAR_DIGEST_TO、TRENDRADAR_DASHBOARD_TOKEN
docker compose up -d
```

访问 `http://<服务器>:8000/?token=<你的令牌>`。

模型 ID 默认 `glm-5.4`（智谱 GLM Coding Plan 的 OpenAI 兼容端点 `https://open.bigmodel.cn/api/coding/paas/v4`）。

## 配置项速查

| 变量 | 默认 | 说明 |
|---|---|---|
| `TRENDRADAR_ZHIPU_API_KEY` | （必填） | 智谱 GLM Coding Plan API key |
| `TRENDRADAR_ZHIPU_MODEL` | glm-5.4 | 模型 ID |
| `TRENDRADAR_SMTP_HOST/PORT/USER/PASS/FROM` | （必填） | SMTP 邮箱（QQ/163 用授权码） |
| `TRENDRADAR_DIGEST_TO` | （必填） | 早报收件邮箱 |
| `TRENDRADAR_DASHBOARD_TOKEN` | 空 | 仪表盘访问令牌（公网必设） |
| `TRENDRADAR_COLLECT_INTERVAL_MIN` | 30 | 采集周期（分钟，≥30） |
| `TRENDRADAR_DIGEST_TIME` | 07:30 | 早报时间（服务器本地时区） |
| `TRENDRADAR_ENABLED_SOURCES` | weibo,baidu,zhihu,bilibili,github,hackernews,v2ex | 停用某源就从列表删掉 |
| `TRENDRADAR_HTTP_PROXY` | 空 | 国内服务器访问 HN 可配代理 |
| `TRENDRADAR_LLM_DAILY_CALL_LIMIT` | 200 | LLM 每日调用上限（成本护栏） |

## 源可用性说明

- **抖音**：实测被反爬（HTTP 200 空 body），默认未启用；可在 `ENABLED_SOURCES` 加回 `douyin` 自行验证
- **HN**：国内服务器可能不可达——配置 `HTTP_PROXY`，或从 `ENABLED_SOURCES` 移除 `hackernews`
- 微博/百度等源的可用性以服务器实测为准，单源失败只记日志，不影响其他源

## 本地开发

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[test]"
.venv/Scripts/pytest -q
python -m trendradar.main   # 本地跑（需要 .env）
```

单源 spike：`python -m trendradar.collectors.weibo`（各采集器模块均可 `python -m` 直接试跑）

## V1 验收清单（部署后连跑 3 天）

- [ ] 国内源采集成功率 ≥ 90%（看日志 warning 频率）
- [ ] 仪表盘：事件总榜有数据、详情页共识分曲线正常、开发者板块正常
- [ ] 每天早报按时到达，含 5 件事（摘要/⭐/来源）、新上榜、降温中、开发者板块
- [ ] 同一事件（如同一明星官宣）在早报中只出现一条
- [ ] LLM 单日成本在护栏内（kv 表 `llm_calls_<日期>` 可查）

## 后续规划

- IM 推送通道（飞书/企微/钉钉 webhook、Telegram Bot）——`Notifier` 协议已就位
- 个人规则引擎（`TRENDRADAR_RULES` 配置结构已定义：block/boost terms 与 categories）
