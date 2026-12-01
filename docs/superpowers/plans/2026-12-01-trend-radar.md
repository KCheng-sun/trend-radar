# 热点雷达（Trend Radar）V1 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现自托管热点采集-共识-AI-推送单体服务：多平台热榜采集 → 跨平台共识评分 + LLM 事件归并/摘要 → Web 仪表盘 + 每日早报邮件。

**Architecture:** 单体 Python 服务（FastAPI + SQLite + APScheduler 同进程）：每 30 分钟跑一轮采集/归并/评分流水线，每天 07:30 发早报。Docker Compose 部署于国内云服务器，LLM 走火山方舟 OpenAI 兼容端点。

**Tech Stack:** Python 3.12、httpx、pydantic-settings、openai SDK、Jinja2、FastAPI、uvicorn、APScheduler、BeautifulSoup4、pytest + respx。

**Spec:** `docs/superpowers/specs/2026-12-01-trend-radar-design.md`（本计划从规格推导，执行者需同时读规格）

## Global Constraints

- Python ≥ 3.12；依赖下限：httpx≥0.27、pydantic≥2.7、pydantic-settings≥2.3、openai≥1.40、jinja2≥3.1、fastapi≥0.111、uvicorn≥0.30、apscheduler≥3.10、beautifulsoup4≥4.12、pytest≥8、respx≥0.21
- 密钥（ARK_API_KEY、SMTP 授权码）只经 `.env` 注入；`.gitignore` 排除 `.env`、`data/`；真实密钥绝不写入仓库
- 采集间隔 ≥ 30 分钟（默认 30）；只抓公开接口，无登录态
- LLM 只处理候选池（默认 top 50）；每日调用上限默认 200（kv 计数护栏）
- SQLite 单文件 `data/trendradar.db`；单用户；仪表盘 token 访问控制
- 时区：全部服务器本地时间（`datetime.now()`；Docker `TZ=Asia/Shanghai`）
- TDD 红-绿-重构；每任务一次提交
- 配置 env 前缀 `TRENDRADAR_`（如 `TRENDRADAR_ARK_API_KEY`）

## Review Focus

（规格隐含、最可能咬人的五类输入；对应测试已加入所属任务）

1. **LLM 返回非法 JSON 或幻觉 event_id** → 归并层拒绝非法 assignment、把词条当新事件，不崩溃。测试：T7 `test_chat_json_retries_then_raises`、T9 `test_hallucinated_event_id_creates_new_event`
2. **单采集源失败/畸形数据** → 只跳过该源，其余照常。测试：T3 `test_run_collectors_isolates_failures`、T11 `test_cycle_continues_when_collector_fails`
3. **重复词条（幂等）** → 已附着词条不重复建事件。测试：T2 `test_attach_term_idempotent`、T9 `test_already_attached_term_skipped_without_llm`
4. **空数据周期/空早报** → 无内容时跳过发送，页面空态不崩溃。测试：T12 `test_empty_store_returns_none`、T13 `test_send_digest_job_skips_when_no_digest`
5. **SMTP 发送失败** → 重试一次；仍失败记日志返回失败，任务不上抛。测试：T13 `test_send_retries_once`、`test_send_digest_job_swallows_notifier_error`

---

### Task 1: 项目骨架与配置加载

**Files:**
- Create: `pyproject.toml`、`trendradar/__init__.py`、`trendradar/config.py`、`.env.example`、`.gitignore`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Settings`（pydantic-settings，env 前缀 `TRENDRADAR_`）。字段与默认值：`db_path="data/trendradar.db"`、`collect_interval_min=30`、`digest_time="07:30"`、`ark_base_url="https://ark.cn-beijing.volces.com/api/plan/v3"`、`ark_api_key=""`、`ark_model=""`、`llm_daily_call_limit=200`、`smtp_host=""`、`smtp_port=465`、`smtp_user=""`、`smtp_pass=""`、`smtp_from=""`、`digest_to=""`、`dashboard_token=""`、`http_proxy=""`、`enabled_sources="weibo,baidu,zhihu,douyin,bilibili,github,hackernews,v2ex"`、`scoring_w_platform=10.0`、`scoring_w_rank=50.0`、`scoring_w_velocity=1.0`、`candidate_pool_size=50`、`raw_retention_days=14`、`rules="{}"`
- Produces: `Settings.load() -> Settings`（存在 `.env` 时读入）；属性 `enabled_list -> list[str]`（逗号拆分去空白）；属性 `rules_dict -> dict`（JSON 解析 `rules`）
- 个人规则口子（规格 §2）：`rules` 为 JSON 字符串，schema 写入 `.env.example` 注释：`{"block_terms": [], "boost_terms": [], "block_categories": [], "boost_categories": []}`——V1 只定义结构，不实现引擎

- [ ] **Step 1: 写失败测试**

```python
def test_defaults():
    s = Settings()
    assert s.collect_interval_min == 30
    assert s.digest_time == "07:30"
    assert s.ark_base_url == "https://ark.cn-beijing.volces.com/api/plan/v3"
    assert s.rules == "{}"
    # enabled_list / rules_dict
def test_env_override(monkeypatch):
    monkeypatch.setenv("TRENDRADAR_ARK_API_KEY", "k")
    monkeypatch.setenv("TRENDRADAR_ENABLED_SOURCES", "weibo, zhihu")
    s = Settings()
    assert s.ark_api_key == "k" and s.enabled_list == ["weibo", "zhihu"]
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/test_config.py -v`　Expected: FAIL（ModuleNotFoundError: trendradar）

- [ ] **Step 3: 实现**

`pyproject.toml`（元数据 + Global Constraints 依赖 + `[tool.pytest.ini_options] testpaths=["tests"]`）；`config.py`（上述字段 + load/enabled_list/rules_dict）；`.gitignore`（`.env`、`data/`、`__pycache__/`、`*.pyc`、`.pytest_cache`）；`.env.example`（全部变量带中文注释；`TRENDRADAR_ARK_API_KEY=<your-ark-key>` 占位；`TZ=Asia/Shanghai`；rules schema 注释）

- [ ] **Step 4: 运行确认通过**　Run: `pytest tests/test_config.py -v`　Expected: PASS
- [ ] **Step 5: 提交**　`git add -A && git commit -m "feat: project skeleton and settings"`

---

### Task 2: 存储层（schema + repository）

**Files:**
- Create: `trendradar/models.py`、`trendradar/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Produces（models.py 数据类）:
  - `RawEntry(platform: str, term: str, rank: int, heat: int | None, captured_at: datetime)`
  - `Event(event_id: int, title: str, summary: str, importance: int, first_seen_at: datetime, last_seen_at: datetime, status: str)`
  - `EventTerm(event_id: int, term: str, platform: str)`
  - `DevBoardItem(platform: str, title: str, rank: int, url: str, extra: str = "")`
- Produces（store.py，均接收 `conn: sqlite3.Connection`）:
  `init_db` / `save_raw_entries(conn, entries)` / `get_current_terms(conn) -> dict[str, list[tuple[str, int]]]`（每平台最近一次快照的 (term, rank)）/ `prune_raw_entries(conn, days)` / `save_dev_items(conn, platform, items)`（整板替换）/ `get_dev_board(conn) -> dict[str, list[DevBoardItem]]` / `list_active_events(conn) -> list[Event]`（status='active'，last_seen_at 倒序）/ `create_event(conn, term, platform) -> int`（title=term、summary=''、importance=0）/ `attach_term(conn, event_id, term, platform)`（幂等）/ `update_event_details(conn, event_id, title, summary, importance)` / `touch_event(conn, event_id)`（last_seen_at=now）/ `set_event_status(conn, event_id, status)` / `add_event_score(conn, event_id, score)` / `get_event_scores(conn, event_id, limit=96) -> list[tuple[datetime, float]]`（时间正序）/ `get_event_terms(conn, event_id) -> list[EventTerm]` / `log_push(conn, channel, subject, html)` / `kv_get(conn, key) -> str | None` / `kv_set(conn, key, value)`
- 表（init_db）：`raw_entries(id,platform,term,rank,heat,captured_at)`；`events(id,title,summary,importance,first_seen_at,last_seen_at,status)`（status ∈ active/cooling/archived）；`event_terms(id,event_id,term,platform,UNIQUE(event_id,term,platform))`；`event_scores(id,event_id,score,computed_at)`；`dev_items(id,platform,rank,title,url,extra,board_time)`；`push_log(id,channel,subject,html,sent_at)`；`kv(key PRIMARY KEY,value)`

- [ ] **Step 1: 写失败测试**（in-memory `sqlite3.connect(":memory:")` + init_db）
  测试名与关键断言：`test_init_db_idempotent`（连跑两次不报错）；`test_save_and_get_current_terms_returns_latest_snapshot`（存两轮，返回后一轮）；`test_attach_term_idempotent`（两次 attach → get_event_terms 仅 1 条）；`test_create_event_returns_id`；`test_add_and_get_event_scores_ordered`；`test_prune_raw_entries`（过期行删除）；`test_kv_roundtrip`；`test_list_active_events_filters_status`；`test_dev_items_replace_board`（同平台二次保存 → 只剩新板）；`test_log_push`
- [ ] **Step 2: 运行确认失败**　Run: `pytest tests/test_store.py -v`　Expected: FAIL
- [ ] **Step 3: 实现 models.py + store.py**（纯 sqlite3 标准库；不引入 ORM）
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: sqlite storage layer"`

---

### Task 3: 采集器框架与微博热搜

**Files:**
- Create: `trendradar/collectors/base.py`、`trendradar/collectors/weibo.py`、`trendradar/collectors/__init__.py`（registry）
- Test: `tests/test_collectors_weibo.py`

**Interfaces:**
- Produces: `CollectorError(Exception)`；`BaseCollector(ABC)`：`platform: ClassVar[str]`、`__init__(self, client: httpx.Client)`、`collect() -> list[RawEntry]`（失败抛 CollectorError；`captured_at=datetime.now()`）
- Produces: `COLLECTORS: dict[str, type[BaseCollector]]`（registry，本任务含 `"weibo"`，后续任务追加）
- Produces: `run_collectors(collectors: dict[str, BaseCollector]) -> dict[str, list[RawEntry] | None]`（每源 try/except；失败立即重试 1 次，再失败记 None 并 log warning；绝不向调用方抛异常）
- Produces: `build_collectors(settings) -> dict[str, BaseCollector]`（按 `settings.enabled_list` 过滤 registry；`http_proxy` 非空时 client 设代理）
- 微博端点（钉死）：GET `https://m.weibo.cn/api/container/getIndex?containerid=106003type%3D25%26t%3D3%26filter_type%3Drealtimehot`，带浏览器 UA；解析 `data.cards[0].card_group[]`：`term=item["desc"]`、`heat=item["desc_extr"]`（int|None）、`rank=序号+1`。若 spike 实测字段名不同，同步修正 fixture 与解析

- [ ] **Step 1: 写失败测试**（respx mock）
  `test_weibo_parses_realtime_hot`（fixture JSON → 3 条 RawEntry，term/rank/heat 正确）；`test_weibo_malformed_raises_collector_error`；`test_run_collectors_isolates_failures`（fake：一抛 CollectorError 一正常 → 前者 None 后者有数据，无异常抛出）；`test_run_collectors_retries_once`（第一次 collect 抛、第二次成功 → 返回数据）；`test_build_collectors_respects_enabled_sources`
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 base.py（含 run/build）+ weibo.py + `__init__.py`**（各采集器模块带 `__main__` spike 入口：`python -m trendradar.collectors.weibo` 打印采集结果）
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: spike（真实网络）**　Run: `python -m trendradar.collectors.weibo`　Expected: 打印若干条目；失败仅记录，不阻塞
- [ ] **Step 6: 提交**　`git commit -m "feat: collector framework and weibo"`

---

### Task 4: 百度、知乎、B站采集器

**Files:**
- Create: `trendradar/collectors/baidu.py`、`trendradar/collectors/zhihu.py`、`trendradar/collectors/bilibili.py`（`__init__.py` 注册）
- Test: `tests/test_collectors_cn.py`

**Interfaces:**
- Consumes: `BaseCollector` / `run_collectors`（Task 3）
- Produces: registry 增 `"baidu"`、`"zhihu"`、`"bilibili"`
- 端点与解析（钉死）：
  - baidu：GET `https://top.baidu.com/api/board?platform=wise&tab=realtime` → `data.cards[0].content[]`：`term=word`、`heat=hotScore`
  - zhihu：GET `https://api.zhihu.com/topstory/hot-list?limit=50` → `data[]`：`term=target.title`、`heat=detail_text` 中数字（如 "1234万热度"→1234，解析失败为 None）
  - bilibili：GET `https://api.bilibili.com/x/web-interface/search/square?limit=30` → `data.list[]`：`term=keyword`、`rank=position`（缺省序号+1）、`heat=None`

- [ ] **Step 1: 写失败测试**（respx；每源各两个：正常解析 + 畸形抛 CollectorError）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现三个采集器并注册**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: spike（真实网络）**　Run: 依次 `python -m trendradar.collectors.baidu` / `zhihu` / `bilibili`，记录失败源（可在 `.env` 用 `TRENDRADAR_ENABLED_SOURCES` 停用）
- [ ] **Step 6: 提交**　`git commit -m "feat: baidu zhihu bilibili collectors"`

---

### Task 5: 抖音热点采集器（spike + 可停用）

**Files:**
- Create: `trendradar/collectors/douyin.py`（注册）
- Test: `tests/test_collectors_douyin.py`

**Interfaces:**
- Produces: registry 增 `"douyin"`；GET `https://www.douyin.com/aweme/v1/web/hot/search/list/`（浏览器 UA）→ `data.word_list[]`：`term=word`、`heat=hot_value`、`rank=position`（缺省序号+1）

- [ ] **Step 1: 写失败测试**（respx：正常 + 畸形）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 douyin.py**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: spike（关键决策点）**　Run: `python -m trendradar.collectors.douyin`。若被风控/接口失效：把 `config.py` 的 `enabled_sources` 默认值去掉 `douyin`、`.env.example` 同步、在设计文档 §8.1 抖音行追加"实测不可用，已从默认源移除"备注——三处随本任务提交
- [ ] **Step 6: 提交**　`git commit -m "feat: douyin collector (spike-gated)"`

---

### Task 6: 开发者板块采集（HN / V2EX / GitHub trending）

**Files:**
- Create: `trendradar/collectors/dev_base.py`、`trendradar/collectors/hackernews.py`、`trendradar/collectors/v2ex.py`、`trendradar/collectors/github.py`（`__init__.py` 注册 DEV registry）
- Test: `tests/test_collectors_dev.py`

**Interfaces:**
- Produces: `BaseDevCollector(ABC)`：`platform: ClassVar[str]`、`__init__(client: httpx.Client)`、`collect() -> list[DevBoardItem]`
- Produces: `DEV_COLLECTORS: dict[str, type[BaseDevCollector]]` + `run_dev_collectors(collectors: dict[str, BaseDevCollector]) -> dict[str, list[DevBoardItem] | None]`（失败隔离同 run_collectors）+ `build_dev_collectors(settings) -> dict[str, BaseDevCollector]`
- 端点（钉死）：
  - HN：GET `https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30` → `hits[]`：`title`、`url`、`extra=f"{points} pts"`、`rank=index+1`（国内不可达 → None 降级，属预期，规格 §5）
  - V2EX：GET `https://www.v2ex.com/api/topics/hot.json` → `[{title, url}]`、`rank=index+1`、`extra=""`
  - GitHub：GET `https://github.com/trending` HTML → BeautifulSoup 解析 `article` 元素：`url="https://github.com" + h2 内 a 的 href`、`title=href 去前导 /`、`extra=` 行内 star 文本、`rank=序号+1`

- [ ] **Step 1: 写失败测试**（respx：HN/V2EX JSON fixture、GitHub 内嵌 HTML fixture 字符串；各含畸形 → CollectorError；`test_run_dev_collectors_isolates_failures`）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 dev_base + 三个采集器**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: spike（真实网络）**　Run: 依次 `python -m trendradar.collectors.hackernews` / `v2ex` / `github`；国内网络 HN 失败属正常（可在 `.env` 停用或配 `TRENDRADAR_HTTP_PROXY`）
- [ ] **Step 6: 提交**　`git commit -m "feat: dev board collectors (hn v2ex github)"`

---

### Task 7: LLM 客户端（火山方舟 OpenAI 兼容）

**Files:**
- Create: `trendradar/ai/__init__.py`、`trendradar/ai/llm.py`
- Test: `tests/test_llm.py`

**Interfaces:**
- Consumes: `Settings`（Task 1）、`kv_get/kv_set`（Task 2）
- Produces: `LLMError(Exception)`、`LLMDailyLimitExceeded(LLMError)`
- Produces: `LLMClient(settings: Settings, conn: sqlite3.Connection | None = None)`：
  - `chat_json(system: str, user: str, max_retries: int = 2) -> dict`——`openai.OpenAI(base_url=settings.ark_base_url, api_key=settings.ark_api_key)` 的 `chat.completions.create(model=settings.ark_model, response_format={"type": "json_object"})`；解析 content 中 JSON（剥离 ```json 围栏）；解析失败重试；超限抛 `LLMError`
  - `chat_text(system: str, user: str) -> str`
  - 每次调用前 `_guard()`：conn 存在时查 kv `llm_calls_{本地日期}`，≥ `llm_daily_call_limit` 抛 `LLMDailyLimitExceeded`，否则 +1

- [ ] **Step 1: 写失败测试**（monkeypatch `openai.OpenAI` 注入 fake completions）
  `test_chat_json_parses`；`test_chat_json_strips_code_fence`；`test_chat_json_retries_then_raises`（先坏后好 → 返回好；全坏 → LLMError）；`test_daily_limit_raises_and_counts`（计数到上限抛 LLMDailyLimitExceeded；kv 计数递增）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 llm.py**（模块带 `__main__` spike 入口：发一条 "ping" 打印回复）
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: spike（真实调用）**　`.env` 填真实 `TRENDRADAR_ARK_API_KEY` 与候选模型 ID；Run: `python -m trendradar.ai.llm`；模型 ID 无效时按报错换方舟控制台可用模型名，把最终 `TRENDRADAR_ARK_MODEL` 写入 `.env`（不入库）
- [ ] **Step 6: 提交**　`git commit -m "feat: volcengine ark llm client"`

---

### Task 8: 共识评分

**Files:**
- Create: `trendradar/consensus/__init__.py`、`trendradar/consensus/scoring.py`
- Test: `tests/test_scoring.py`

**Interfaces:**
- Produces: 常量 `MIN_CONSENSUS_PLATFORMS = 3`（规格 §7：≥3 源同时上榜共识才成立；早报与候选池用它过滤，仪表盘不受限）
- Produces: `ScoringWeights(w_platform: float, w_rank: float, w_velocity: float)`
- Produces: `current_presence(event_terms: list[EventTerm], current: dict[str, list[tuple[str, int]]]) -> list[tuple[str, int]]`（事件的 (term,platform) 命中当前榜单 → (platform, rank) 列表）
- Produces: `compute_score(occurrences: list[tuple[str, int]], prev_occurrences: list[tuple[str, int]] | None, w: ScoringWeights) -> float`
  公式（钉死）：`coverage = w_platform × 不同平台数`；`rank_score = Σ w_rank / rank`；`velocity = (prev_rank_score − cur_rank_score) × w_velocity`（prev 为 None 时取 0，可为负）；`score = max(0.0, coverage + rank_score + velocity)`

- [ ] **Step 1: 写失败测试**
  `test_single_platform`（`[("weibo",1)]`，w=(10,50,1) → 60.0）；`test_two_platforms`（`[("weibo",1),("zhihu",5)]` → 20 + 50×1.2 = 80.0）；`test_rising_velocity`（prev `[("weibo",10)]` → cur `[("weibo",1)]`，+45）；`test_falling_clamps_zero`；`test_current_presence_filters`（词条不匹配平台榜单 → 空）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 scoring.py**（纯函数）
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: consensus scoring"`

---

### Task 9: 事件归并（LLM）

**Files:**
- Create: `trendradar/consensus/merger.py`
- Test: `tests/test_merger.py`

**Interfaces:**
- Consumes: `LLMClient.chat_json`（Task 7）、store（Task 2）
- Produces: `MergeResult(new_event_ids: list[int], merged_count: int)`
- Produces: `merge_terms(conn, llm: LLMClient, new_entries: list[RawEntry]) -> MergeResult`
  行为（钉死）：`new_entries` 为空 → 不调 LLM 直接返回；先剔除已附着词条（活动事件 EventTerm 中 term+platform 均相同者）；活动事件取 last_seen 最近 30 个及其 terms；prompt：system 说明"热点事件归并助手，只输出 JSON"；user 传 `{"active_events":[{"event_id":…,"terms":[…]}],"new_terms":[{"platform":…,"term":…}]}`；期望 `{"assignments":[{"term":…,"event_id": int|null}]}`；**校验**：event_id 不在活动集、或 term 不在 new_entries → 当作 null（新建）；null → `create_event + attach_term`；非空 → `attach_term + touch_event`

- [ ] **Step 1: 写失败测试**（FakeLLM 桩 `chat_json`，记录调用次数）
  `test_merges_into_existing_event`；`test_creates_new_event_on_null`；`test_hallucinated_event_id_creates_new_event`（返回不存在 id → 新建）；`test_already_attached_term_skipped_without_llm`（LLM 调用数=0）；`test_empty_input_no_llm_call`
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 merger.py**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: llm event merger"`

---

### Task 10: 事件摘要与重要度（LLM）

**Files:**
- Create: `trendradar/consensus/details.py`
- Test: `tests/test_details.py`

**Interfaces:**
- Produces: `refresh_event_details(conn, llm: LLMClient, event_ids: list[int]) -> None`
  行为（钉死）：过滤 `summary == ''` 的事件；过滤后为空 → 不调 LLM；一次批量调用：user 传各事件词条；期望 `{"events":[{"event_id":int,"title":str(≤20字),"summary":str(一句话),"importance":int}]}`；importance clamp 到 1..5；event_id 不在请求集 → 跳过该条；逐条 `update_event_details`

- [ ] **Step 1: 写失败测试**（FakeLLM）：`test_updates_title_summary_importance`；`test_importance_clamped`（输入 9 → 存 5）；`test_unknown_event_id_skipped`；`test_no_call_when_all_summarized`
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 details.py**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: llm event details"`

---

### Task 11: 流水线一周期编排

**Files:**
- Create: `trendradar/pipeline.py`
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `run_collectors`/`run_dev_collectors`/`build_collectors`/`build_dev_collectors`（T3/T6）、`merge_terms`（T9）、`refresh_event_details`（T10）、`current_presence`/`compute_score`/`ScoringWeights`（T8）、store 全套（T2）、`LLMClient`（T7）
- Produces: `CycleReport(collected: dict[str, int | None], merged_new: int, scored: int, llm_calls: int)`（collected：各源条数，None=失败）
- Produces: `run_cycle(settings: Settings, conn, collectors: dict[str, BaseCollector] | None = None, dev_collectors: dict[str, BaseDevCollector] | None = None, llm: LLMClient | None = None) -> CycleReport`（None 参数 → `build_collectors(settings)` / 新建 `LLMClient(settings, conn)`；测试注入 fake）
  周期步骤（钉死）：
  1. 两个 run_* → `save_raw_entries` + `save_dev_items`；失败源记 None 继续
  2. `current = get_current_terms(conn)`；活动事件已附着词条（term+platform）剔除 → `new_entries` → `merge_terms`
  3. 每个活动事件：`occ = current_presence(terms, current)`；非空 → prev_occ 从 kv `occ:{event_id}` 读 JSON → `compute_score` → `add_event_score` + `touch_event` + kv_set 覆盖为本轮 occ
  4. 状态迁移：`last_seen_at` 超过 2h → cooling；超过 3 天 → archived（并删 kv `occ:{event_id}`）
  5. 候选池：活动事件按最新 EventScore 降序前 `candidate_pool_size` 个 → `refresh_event_details`（其 summary 为空者；LLMDailyLimitExceeded 捕获记日志跳过）
  6. `prune_raw_entries(raw_retention_days)`；`llm_calls` = 周期前后 kv `llm_calls_{日期}` 差值

- [ ] **Step 1: 写失败测试**（fake collectors + FakeLLM + `:memory:` sqlite）
  `test_full_cycle_merges_cross_platform_event`（weibo/zhihu 各一条同义词条，FakeLLM 归并同 event → EventScore 覆盖两平台、score > 单平台）；`test_cycle_continues_when_collector_fails`（一源抛错 → collected 为 None，其余照常，无异常上抛）；`test_no_llm_when_nothing_new`（LLM 调用数=0）；`test_cooling_and_archive_transitions`（直接改 last_seen_at 制造超时）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 pipeline.py**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: pipeline cycle orchestration"`

---

### Task 12: 早报构建

**Files:**
- Create: `trendradar/digest/__init__.py`、`trendradar/digest/builder.py`
- Test: `tests/test_digest.py`

**Interfaces:**
- Consumes: store（T2）、`MIN_CONSENSUS_PLATFORMS`（T8）
- Produces: `DigestEvent(event_id: int, title: str, summary: str, importance: int, platforms: list[str], trend: str)`（trend ∈ "↑"/"↓"/"—"）
- Produces: `Digest(top_events: list[DigestEvent], rising: list[str], cooling: list[str], dev_boards: dict[str, list[DevBoardItem]])`
- Produces: `build_digest(conn, top_n: int = 5) -> Digest | None`
  选取（钉死）：top_events：活动、summary 非空、当前 presence 平台数 ≥ `MIN_CONSENSUS_PLATFORMS`，按 (importance DESC, 最新 EventScore DESC) 取 top_n；platforms=当前 presence 平台名；trend=最新分 vs 前一分；rising：first_seen 24h 内活动事件按最新分前 5 的 title；cooling：status='cooling' 且 last_seen 48h 内前 5 的 title；dev_boards=`get_dev_board`；以上皆空 → None
- Produces: `render_digest_html(digest: Digest, date: datetime) -> str`（Jinja2 模板字符串常量放 builder.py；标题 `热点早报 · {date:%Y-%m-%d}`；四个 section；⭐ × importance）

- [ ] **Step 1: 写失败测试**（预置 store 数据）
  `test_top_events_ordering_and_fields`（含 ≥3 平台门槛过滤：两平台事件不上榜）；`test_rising_and_cooling_sections`；`test_empty_store_returns_none`；`test_render_contains_title_and_sections`
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 builder.py**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: digest builder"`

---

### Task 13: SMTP 邮件推送与早报任务

**Files:**
- Create: `trendradar/notify/__init__.py`、`trendradar/notify/base.py`、`trendradar/notify/email_smtp.py`、`trendradar/jobs.py`
- Test: `tests/test_notify.py`

**Interfaces:**
- Produces: `Notifier(Protocol)`：`send(subject: str, html: str) -> None`；`NotifierError(Exception)`（规格 §8.4 多通道抽象——IM 通道后续按此协议新增）
- Produces: `EmailNotifier(settings)`：`smtplib.SMTP_SSL(host, port)` → login → `send_message(MIMEText(html, "html"))`；发件人 = `smtp_from or smtp_user`，收件人 = `digest_to`；smtplib 异常立即重试 1 次，再失败抛 `NotifierError`
- Produces（jobs.py）：`send_digest_job(settings, conn, notifier: Notifier) -> bool`：`build_digest` → None → log + return False；`render_digest_html(datetime.now())` → `notifier.send` 抛 `NotifierError` → log + return False；成功 → `log_push("email", subject, html)` + return True

- [ ] **Step 1: 写失败测试**（monkeypatch `smtplib.SMTP_SSL`）
  `test_send_constructs_message`（to/subject/html 正确）；`test_send_retries_once`（先抛 SMTPException 后成功 → 成功）；`test_send_fails_after_retry`（两次抛 → NotifierError）；`test_send_digest_job_skips_when_no_digest`（空库 → False 且 SMTP 未调用）；`test_send_digest_job_swallows_notifier_error`（send 抛 → False 不上抛）；`test_send_digest_job_logs_push`（成功 → push_log 1 行）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 notify + jobs**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: smtp notifier and digest job"`

---

### Task 14: Web 仪表盘

**Files:**
- Create: `trendradar/web/__init__.py`、`trendradar/web/app.py`、`trendradar/web/svg.py`、`trendradar/web/templates/board.html`、`detail.html`、`dev.html`
- Modify: `pyproject.toml`（package-data 声明 templates）
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: store（T2）
- Produces: `sparkline_svg(values: list[float], width=120, height=30) -> str`、`curve_svg(values: list[float], width=600, height=160) -> str`（svg.py：polyline 折线、min-max 归一化；空列表 → `<svg></svg>`）
- Produces: `create_app(settings: Settings, conn: sqlite3.Connection) -> FastAPI`
  路由（钉死）：`GET /` 事件总榜（活动事件按最新 EventScore 降序；卡片：title、summary、`⭐`×importance、平台徽章、trend 箭头、最近 24 个分的 sparkline；空态文案"暂无数据，等待下一轮采集"）；`GET /events/{event_id}` 详情（curve_svg 全量 scores、词条列表；未知 id → 404）；`GET /dev` 三榜直出
  鉴权（钉死）：`dashboard_token` 为空 → 放行；否则 query `?token=` 或 header `X-Token` 必须匹配 → 否则 401
- 模板渲染：Jinja2 `FileSystemLoader` 指向包内 `templates/`（pyproject 声明 package-data，Docker `pip install .` 生效）

- [ ] **Step 1: 写失败测试**（fastapi TestClient）
  `test_board_requires_token`（错 token → 401）；`test_token_empty_allows`；`test_board_lists_events`（页面含 event title）；`test_event_detail_404`；`test_sparkline_svg_shape`（以 `<svg` 开头）；`test_curve_empty_no_crash`
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 svg.py + app.py + 三模板 + pyproject package-data**
- [ ] **Step 4: 运行确认通过**　Expected: PASS
- [ ] **Step 5: 提交**　`git commit -m "feat: web dashboard"`

---

### Task 15: 调度器、入口与 Docker 部署

**Files:**
- Create: `trendradar/scheduler.py`、`trendradar/main.py`、`Dockerfile`、`docker-compose.yml`、`README.md`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `run_cycle`（T11）、`send_digest_job`（T13）、`create_app`（T14）、`EmailNotifier`（T13）
- Produces: `ConfigError(Exception)`；`parse_hhmm(s: str) -> tuple[int, int]`（"07:30"→(7,30)；非法 → ValueError）
- Produces: `build_scheduler(settings, cycle_fn, digest_fn) -> BackgroundScheduler`（interval 任务：`collect_interval_min` 分钟跑 cycle_fn；cron 任务：hour/minute = parse_hhmm(digest_time) 跑 digest_fn）
- Produces: `main()`：`Settings.load()` → 校验（`smtp_host`/`digest_to` 为空 → ConfigError；`dashboard_token` 为空 → log warning）→ `init_db` → 先跑一轮 `run_cycle`（开机即有数据）→ `build_scheduler(...).start()` → `uvicorn.run(create_app(...), host="0.0.0.0", port=8000)`；`python -m trendradar.main` 可执行
- Dockerfile（钉死）：`FROM python:3.12-slim`、`WORKDIR /app`、`COPY . .`、`RUN pip install --no-cache-dir .`、`ENV TZ=Asia/Shanghai`、`EXPOSE 8000`、`VOLUME /app/data`、`CMD ["python", "-m", "trendradar.main"]`
- docker-compose.yml：`build: .`、`ports: "8000:8000"`、`env_file: .env`、`volumes: ./data:/app/data`、`restart: unless-stopped`
- README：快速开始（`cp .env.example .env` → 填 key → `docker compose up -d` → 访问 `http://<server>:8000/?token=…`）、配置项表、停用源方法、3 天验收清单（规格 §12）、IM 通道 TODO（Notifier 协议）

- [ ] **Step 1: 写失败测试**：`test_parse_hhmm_valid`；`test_parse_hhmm_invalid`；`test_build_scheduler_registers_two_jobs`（interval 触发器 = 30 分钟；cron = 7:30）
- [ ] **Step 2: 运行确认失败**　Expected: FAIL
- [ ] **Step 3: 实现 scheduler.py / main.py / Dockerfile / compose / README**
- [ ] **Step 4: 运行确认通过**　Run: `pytest tests/test_scheduler.py -v`　Expected: PASS
- [ ] **Step 5: 全量回归**　Run: `pytest -q`　Expected: 全绿
- [ ] **Step 6: 部署物校验**　Run: `docker compose config`（无 Docker 环境时：本地临时 `.env`（假 SMTP 值）跑 `python -m trendradar.main`，启动无异常后 Ctrl-C）
- [ ] **Step 7: 提交**　`git commit -m "feat: scheduler entrypoint and docker deployment"`
