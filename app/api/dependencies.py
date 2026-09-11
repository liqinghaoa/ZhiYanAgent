"""FastAPI dependencies for request-scoped ProjectMemory transactions."""

from __future__ import annotations

from collections.abc import Generator
from typing import Callable

from fastapi import Request
from sqlalchemy.orm import Session


from app.adapters.xingchen.ag01_client import XingchenAg01Client, XingchenAg01Config
from app.core.config import Settings
from app.services.ag01_execution import Ag01Invoker
from app.services.demo_agents import DemoAgentSpec
from app.services.router import DeterministicRouter
from app.services.spark_router import SparkRouterClient, SparkRouterConfig


Ag01ClientLease = tuple[Ag01Invoker, Callable[[], None] | None]
Ag01ClientLeaseFactory = Callable[[], Ag01ClientLease]
DemoAgentClientLeaseFactory = Callable[[DemoAgentSpec], Ag01ClientLease]


def create_spark_router(settings: Settings, http_client: httpx.Client | None = None) -> SparkRouterClient:
    """Build the optional Spark Router from already-loaded settings.

    The caller owns an injected client when supplied.  This helper deliberately
    does not read environment files or change the application's default Router.
    """
    import httpx

    active_client = http_client or httpx.Client(
        timeout=httpx.Timeout(settings.spark_router_timeout_seconds)
    )
    return SparkRouterClient(
        SparkRouterConfig(
            api_base=settings.spark_api_base,
            api_password=settings.spark_router_api_password,
            model=settings.spark_router_model or "4.0Ultra",
            temperature=settings.spark_router_temperature or 0.0,
        ),
        active_client,
        fallback=DeterministicRouter(),
    )


def get_database_session(request: Request) -> Generator[Session, None, None]:
    """Yield the app-injected Session; routes decide whether to commit or roll back."""
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        yield session


def create_ag01_client_lease_factory(settings: Settings) -> Ag01ClientLeaseFactory:
    """Defer runtime client construction until a user explicitly requests AG01 work."""

    def create_lease() -> Ag01ClientLease:
        import httpx

        http_client = httpx.Client(
            timeout=httpx.Timeout(
                connect=settings.xingchen_connect_timeout_seconds,
                read=settings.xingchen_read_timeout_seconds,
                write=settings.xingchen_read_timeout_seconds,
                pool=settings.xingchen_connect_timeout_seconds,
            )
        )
        client = XingchenAg01Client(
            XingchenAg01Config(
                api_base=settings.xingchen_workflow_api_base,
                api_key=settings.xingchen_api_key,
                api_secret=settings.xingchen_api_secret,
                flow_id=settings.ag01_flow_id,
                bot_id="AG01_ResearchInsight_DEV",
                # AG01 routinely exceeds a single-response gateway budget. Keep
                # normal research requests on the same SSE transport as its
                # verified project Demo path.
                use_streaming_workflow_api=True,
                total_timeout_seconds=settings.ag01_execution_timeout_seconds,
            ),
            http_client,
        )
        return client, http_client.close

    return create_lease


def create_demo_agent_client_lease_factory(settings: Settings) -> DemoAgentClientLeaseFactory:
    """Create request-scoped fixed-demo clients without exposing runtime configuration."""

    def create_lease(spec: DemoAgentSpec) -> Ag01ClientLease:
        import httpx

        http_client = httpx.Client(
            timeout=httpx.Timeout(
                connect=settings.xingchen_connect_timeout_seconds,
                read=settings.xingchen_read_timeout_seconds,
                write=settings.xingchen_read_timeout_seconds,
                pool=settings.xingchen_connect_timeout_seconds,
            )
        )
        client = XingchenAg01Client(
            XingchenAg01Config(
                api_base=settings.xingchen_workflow_api_base,
                api_key=settings.xingchen_api_key,
                api_secret=settings.xingchen_api_secret,
                flow_id=getattr(settings, spec.flow_setting_name),
                expected_agent_id=spec.agent_id,
                expected_task_type=spec.task_type,
                workflow_uid=None if spec.key == "ag01" else "AG00_Zhiyan_Main",
                bot_id=spec.bot_id,
                # Long-running fixed Demos use the synchronous SSE workflow
                # path. The corresponding platform end node must have its
                # streaming output switch enabled before publication.
                use_streaming_workflow_api=spec.key in {"ag01", "ag02", "ag03", "ag04"},
                total_timeout_seconds=getattr(
                    settings,
                    f"{spec.key}_execution_timeout_seconds",
                ),
            ),
            http_client,
        )
        return client, http_client.close

    return create_lease
