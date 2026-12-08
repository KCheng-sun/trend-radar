from trendradar.config import Settings


def test_defaults():
    s = Settings()
    assert s.db_path == "data/trendradar.db"
    assert s.collect_interval_min == 30
    assert s.digest_time == "07:30"
    assert s.zhipu_base_url == "https://open.bigmodel.cn/api/coding/paas/v4"
    assert s.zhipu_api_key == ""
    assert s.zhipu_model == ""
    assert s.llm_daily_call_limit == 200
    assert s.smtp_port == 465
    assert s.http_proxy == ""
    assert s.enabled_sources == "weibo,baidu,zhihu,bilibili,douyin,github,hackernews,v2ex"
    assert s.scoring_w_platform == 10.0
    assert s.scoring_w_rank == 50.0
    assert s.scoring_w_velocity == 1.0
    assert s.candidate_pool_size == 50
    assert s.raw_retention_days == 14
    assert s.rules == "{}"
    assert s.enabled_list == [
        "weibo", "baidu", "zhihu", "bilibili", "douyin",
        "github", "hackernews", "v2ex",
    ]
    assert s.rules_dict == {}


def test_env_override(monkeypatch):
    monkeypatch.setenv("TRENDRADAR_ZHIPU_API_KEY", "k")
    monkeypatch.setenv("TRENDRADAR_ENABLED_SOURCES", "weibo, zhihu")
    monkeypatch.setenv("TRENDRADAR_RULES", '{"block_terms": ["娱乐"]}')
    s = Settings()
    assert s.zhipu_api_key == "k"
    assert s.enabled_list == ["weibo", "zhihu"]
    assert s.rules_dict == {"block_terms": ["娱乐"]}


def test_rules_dict_invalid_json_falls_back_to_empty():
    s = Settings(rules="not json")
    assert s.rules_dict == {}
