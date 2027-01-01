"""服务端到客户端的 WebSocket 帧发布器。"""
from __future__ import annotations

from pymud.event import MudEvent, MudEventLike
from pymud.models.sessions import SessionStateList
from pymud.ws.protocol import (
    ConfigReloadFrame,
    ErrorReportFrame,
    EventBatchFrame,
    EventPublishFrame,
    HeartbeatFrame,
    MessageShowFrame,
    MudFrame,
    ResourceUsageFrame,
    SessionCloseRequestFrame,
    SessionsChangedFrame,
)


class MudFramePublisher:
    """构造服务端到客户端的下行协议帧。"""

    @staticmethod
    def build_close_request(
        request_id: str, action: str, sessions: list[str]
    ) -> SessionCloseRequestFrame:
        """构造关闭确认请求帧。"""
        return SessionCloseRequestFrame(
            request_id=request_id, action=action, sessions=sessions
        )

    @staticmethod
    def build_event(session_id: str, event: MudEventLike) -> EventPublishFrame:
        """构造单个会话事件帧（延迟事件在此时物化为 MudEvent）。"""
        return EventPublishFrame(session_id=session_id, event=event.materialize())

    @staticmethod
    def build_batch(
        session_id: str,
        events: list[MudEvent],
        to_seq: int | None = None,
        missing_before: int | None = None,
    ) -> EventBatchFrame:
        """构造会话事件批次帧（``to_seq`` 非空即订阅补发帧）。"""
        return EventBatchFrame(
            session_id=session_id,
            events=events,
            to_seq=to_seq,
            missing_before=missing_before,
        )

    @staticmethod
    def build_sessions(state: SessionStateList) -> SessionsChangedFrame:
        """构造会话状态变化帧。"""
        return SessionsChangedFrame(state=state)

    @staticmethod
    def build_heartbeat() -> HeartbeatFrame:
        """构造 WebSocket 心跳帧。"""
        return HeartbeatFrame()

    @staticmethod
    def build_error(
        code: int, message: str, details: dict | None = None
    ) -> ErrorReportFrame:
        """构造协议错误帧。"""
        return ErrorReportFrame(code=code, message=message, details=details)

    @staticmethod
    def build_config_reload(
        changed: list[str], requires_restart: bool = False, generation: int = 0
    ) -> ConfigReloadFrame:
        """构造配置重载帧——通知各页面重新拉取配置。"""
        return ConfigReloadFrame(
            changed=list(changed),
            requires_restart=requires_restart,
            generation=generation,
        )

    @staticmethod
    def build_resource_usage(
        *,
        rss_bytes: int | None,
        cpu_percent: float | None,
        cpu_count: int,
        ws_client_count: int,
        sampled_at: int,
    ) -> ResourceUsageFrame:
        """构造进程资源采样广播帧。"""
        return ResourceUsageFrame(
            rss_bytes=rss_bytes,
            cpu_percent=cpu_percent,
            cpu_count=cpu_count,
            ws_client_count=ws_client_count,
            sampled_at=sampled_at,
        )

    @staticmethod
    def build_message_show(
        *, dialog_id: str, session: str, title: str, text: str
    ) -> MessageShowFrame:
        """构造 ``#message`` 全局模态提示帧。"""
        return MessageShowFrame(
            dialog_id=dialog_id,
            session=session,
            title=title,
            text=text,
        )

    @staticmethod
    def build(frame: MudFrame) -> MudFrame:
        """返回任意已构造的下行帧。"""
        return frame
