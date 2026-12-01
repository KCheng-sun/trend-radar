# 开发者板块中文翻译 — 实施计划

> REQUIRED SUB-SKILL: superpowers:executing-plans。TDD 红绿循环，每任务一次提交。
> Spec: `docs/superpowers/specs/2026-12-01-dev-translation-design.md`

## Task 1: 存储层 — desc 字段、translations 缓存表、迁移

**Files**: `trendradar/models.py`、`trendradar/store.py`；Test: `tests/test_store.py`（追加）

- `DevBoardItem` 加 `desc: str = ""`；`dev_items` 表加 `desc` 列（老库幂等迁移：PRAGMA table_info 检测 + ALTER）
- `save_dev_items` / `get_dev_board` 往返 desc
- 新表 `translations(orig TEXT PRIMARY KEY, zh TEXT)`；`save_translation(conn, orig, zh)`、`get_translations(conn, texts) -> dict[str, str]`（仅命中项）

测试：desc 往返；translations 命中/未命中；老 schema 迁移（建旧表插行 → init_db → 列存在且行保留）

## Task 2: GitHub 采集器抓仓库描述

**Files**: `trendradar/collectors/github.py`；Test: `tests/test_collectors_dev.py`（追加）

- 解析 trending HTML 中 article 内描述段落（`p` 元素）→ `DevBoardItem.desc`（无描述 → `""`）

测试：fixture HTML（含描述）→ desc 正确；无描述 → `""`

## Task 3: 翻译模块（缓存 + 批量 + 展示合成）

**Files**: Create `trendradar/consensus/translate.py`；Test: `tests/test_translate.py`

- `needs_translation(text) -> bool`：无 CJK 字符才需翻
- `translate_texts(conn, llm, texts, batch_limit=40) -> dict[str, str]`：过滤已缓存 → 批量 chat_json（system 要求专名保留、只输出 JSON；期望 `{"translations":[{"orig","zh"}]}`）→ 防幻觉（orig 不在请求集丢弃）→ 逐条 save_translation（缺 zh 存原文）→ 返回命中+新翻的并集
- `apply_display(items, trans) -> list[DevBoardItem]`：github → `f"{title} — {zh}"`（desc 有译文时）；其余 → `zh or title`；返回新对象（不改入参）

测试：needs_translation；缓存命中不调 LLM（两次调用第二次 0 次）；幻觉 orig 丢弃；zh 缺失存原文；apply_display 三分支（github/英文替换/无译文原样）

## Task 4: 流水线接线 + 早报/网页渲染

**Files**: `trendradar/pipeline.py`、`trendradar/digest/builder.py`、`trendradar/web/app.py`；Test: `tests/test_pipeline.py`、`tests/test_digest.py`、`tests/test_web.py`（追加）

- pipeline 步骤 1.5（采集保存后、merge 前）：取当前 dev 板 → 按平台收集待翻文本（github→desc，其余→title 且 needs_translation）→ `translate_texts`；`LLMDailyLimitExceeded` 捕获记日志跳过
- digest `build_digest` 与 web `/dev` 路由：`get_translations` + `apply_display` 后再渲染（模板不改）

测试：pipeline 触发一次翻译调用且写入缓存；翻译超限不崩周期；digest html 含中文译文；`/dev` 页面含中文译文

## 收尾验证

- `pytest -q` 全绿
- 重启本地演示服务（真实库迁移 + 真实翻译一轮）→ 用户浏览器与邮箱实际查看
- `README.md` 加一行功能说明
