"""配置加载：所有可调项集中于此，经 .env / 环境变量注入（前缀 TRENDRADAR_）。"""

import json
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRENDRADAR_",
        env_file=None,  # 默认不读文件；仅 Settings.load() 显式读 .env，避免测试受环境影响
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 存储与调度
    db_path: str = "data/trendradar.db"
    collect_interval_min: int = 30
    digest_time: str = "07:30"

    # LLM（火山方舟 OpenAI 兼容端点）
    ark_base_url: str = "https://ark.cn-beijing.volces.com/api/plan/v3"
    ark_api_key: str = ""
    ark_model: str = ""
    llm_daily_call_limit: int = 200

    # SMTP 邮件推送（早报通道）
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_from: str = ""
    digest_to: str = ""

    # Web 仪表盘
    dashboard_token: str = ""

    # 采集
    http_proxy: str = ""
    enabled_sources: str = "weibo,baidu,zhihu,bilibili,github,hackernews,v2ex"

    # 共识评分
    scoring_w_platform: float = 10.0
    scoring_w_rank: float = 50.0
    scoring_w_velocity: float = 1.0
    candidate_pool_size: int = 50
    raw_retention_days: int = 14

    # 个人规则口子（V1 只定义结构，不实现引擎）
    rules: str = "{}"

    @property
    def enabled_list(self) -> list[str]:
        return [s.strip() for s in self.enabled_sources.split(",") if s.strip()]

    @property
    def rules_dict(self) -> dict:
        try:
            value = json.loads(self.rules)
        except (ValueError, TypeError):
            return {}
        return value if isinstance(value, dict) else {}

    @classmethod
    def load(cls) -> "Settings":
        """从 .env（若存在）与环境变量构造配置。"""
        return cls(_env_file=".env" if os.path.exists(".env") else None)
