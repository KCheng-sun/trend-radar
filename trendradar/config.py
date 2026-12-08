"""配置加载：所有可调项集中于此，经 .env / 环境变量注入（前缀 TRENDRADAR_）。"""

import json
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    """运行时必需配置缺失。"""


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

    # LLM（智谱 GLM OpenAI 兼容端点）
    zhipu_base_url: str = "https://open.bigmodel.cn/api/coding/paas/v4"
    zhipu_api_key: str = ""
    zhipu_model: str = ""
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
    enabled_sources: str = "weibo,baidu,zhihu,bilibili,douyin,github,hackernews,v2ex"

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

    def validate_runtime(self) -> None:
        """入口启动前校验：早报通道必配；仪表盘令牌缺失仅警告。"""
        import logging

        logger = logging.getLogger(__name__)
        if not self.smtp_host or not self.digest_to:
            raise ConfigError("早报推送必需配置缺失：TRENDRADAR_SMTP_HOST / TRENDRADAR_DIGEST_TO")
        if not self.zhipu_api_key or not self.zhipu_model:
            raise ConfigError("LLM 配置缺失：TRENDRADAR_ZHIPU_API_KEY / TRENDRADAR_ZHIPU_MODEL")
        if not self.dashboard_token:
            logger.warning("DASHBOARD_TOKEN 未设置，仪表盘无访问控制（公网部署务必设置）")
