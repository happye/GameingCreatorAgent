"""Shared assembly for the CLI and Studio single-frame generation commands."""

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Literal

from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.static_observation_generation import (
    StaticGenerationAuthorization,
    StaticGenerationProposal,
    execute_static_observation_generation,
    generation_paths,
    verify_authorization_against_proposal,
)
from gamingcreator.application.static_observations import PublishStatus, StaticCollectionArtifact
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.deepseek_static_observations import (
    DeepSeekStaticObservationProvider,
)
from gamingcreator.infrastructure.http_transport import VisionTransport
from gamingcreator.infrastructure.static_observation_attempts import (
    SqliteStaticGenerationLedger,
    static_collection_guard,
)
from gamingcreator.infrastructure.static_observation_store import SqliteStaticObservationStore


def _publish(project: Path, artifact: StaticCollectionArtifact) -> PublishStatus:
    store = SqliteStaticObservationStore.open(project, read_only=False)
    try:
        return store.publish(artifact)
    finally:
        store.close()


def publish_static_import(project: Path, artifact: StaticCollectionArtifact) -> PublishStatus:
    package = artifact.package
    with static_collection_guard(project, package.run_id, package.collection_id):
        if generation_paths(project)[2].exists():
            with closing(SqliteStaticGenerationLedger(project)) as ledger:
                ledger.require_unreserved_collection(package.run_id, package.collection_id)
        return _publish(project, artifact)


def _require_unused_collection(project: Path, proposal: StaticGenerationProposal) -> None:
    try:
        with closing(SqliteStaticObservationStore.open(project, read_only=True)) as store:
            store.load_collection(proposal.run_id, proposal.collection_id)
    except AppError as error:
        if error.code in {"static.store_missing", "static.collection_missing"}:
            return
        raise
    raise AppError(
        "static.collection_conflict",
        "该集合已有观察。请查已有观察或使用原授权接续，不再发送。",
        ExitCode.STORAGE,
    )


async def run_static_generation(
    project: Path,
    proposal: StaticGenerationProposal,
    authorization: StaticGenerationAuthorization,
    timeline: StoredTimeline,
    operation: Literal["dispatch", "resume"],
    transport_factory: Callable[[], VisionTransport] | None = None,
) -> dict[str, object]:
    verify_authorization_against_proposal(proposal, authorization)
    with (
        static_collection_guard(project, proposal.run_id, proposal.collection_id),
        closing(SqliteStaticGenerationLedger(project)) as ledger,
    ):
        if operation == "dispatch" and ledger.load_attempt(proposal.proposal_sha256) is None:
            ledger.require_unreserved_collection(proposal.run_id, proposal.collection_id)
            _require_unused_collection(project, proposal)
        provider = None
        context = None
        if operation == "dispatch" and transport_factory is not None:
            provider = DeepSeekStaticObservationProvider(
                transport_factory(), price_snapshot=DEEPSEEK_FLASH_20261004
            )
            context = CancellationContext(
                proposal.run_id, float(proposal.parameters.timeout_seconds + 5)
            )
        return await execute_static_observation_generation(
            proposal=proposal,
            authorization=authorization,
            timeline=timeline,
            ledger=ledger,
            publisher=lambda artifact: _publish(project, artifact),
            provider=provider,
            context=context,
            operation=operation,
        )
