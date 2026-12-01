"""推送通道抽象：Notifier 协议与异常（IM 通道后续按此协议接入）。"""

from typing import Protocol, runtime_checkable


class NotifierError(Exception):
    """推送失败（重试后仍失败）。"""


@runtime_checkable
class Notifier(Protocol):
    def send(self, subject: str, html: str) -> None: ...
