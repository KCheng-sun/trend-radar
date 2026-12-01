# 开发者板块中文翻译 — 短设计（V1.1）

**日期**：2026-12-01　**状态**：已批准（方案甲，会话内确认）
**动机**：用户英文阅读受限；开发者板块（HN 全英文、GitHub 描述英文、V2EX 偶有英文）不可读。

## 目标

- 开发者板块条目显示中文：早报邮件与网页 `/dev` 同时生效
- GitHub：采集仓库描述并翻译，显示 `user/repo — 中文描述（★数量）`
- HN/V2EX：英文标题翻成中文；已含中文的标题跳过（零成本）

## 非目标

- 共识核心四源翻译（本来就是中文）
- 事件标题/摘要翻译（LLM 已按中文 prompt 生成）

## 方案（甲，已选定）

- 新表 `translations(orig TEXT PRIMARY KEY, zh TEXT)`：按原文去重的翻译缓存。榜单条目跨周期重复出现 → 缓存命中，不重复调用
- 每轮采集后增量翻译：收集"无中文字符且未缓存"的文本（github 用 desc，其余用 title），单次批量 LLM 调用（≤40 条），走现有每日限额护栏；超限只跳过翻译不崩周期
- 防幻觉：LLM 返回的 orig 不在请求集 → 丢弃；zh 缺失 → 缓存原文（不再重问）
- 渲染：新条目 `DevBoardItem.desc`；`apply_display()` 把缓存译文合成进 title（github: `repo — 中文描述`，其余直接替换），模板不改
- 专名保留：prompt 要求产品名/库名/专有名词保留原文

## 迁移

- `dev_items` 加 `desc TEXT NOT NULL DEFAULT ''` 列：init_db 内 PRAGMA 检测 + ALTER TABLE（幂等，老库无损）
- 落选方案乙：不抓 GitHub 描述、只翻 HN/V2EX——改动最小但 GitHub 板块对用户仍不可读

## 交给实现者的自由度

- translate 模块位置（放 `trendradar/consensus/translate.py`）
- 批量上限数值（默认 40）
- 缓存 zh=原文 时的存取细节
