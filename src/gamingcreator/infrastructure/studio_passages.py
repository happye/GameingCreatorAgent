"""One immutable set of verified passage embeddings for repeated Studio searches."""

import hashlib
import json
from array import array
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock
from time import monotonic

from gamingcreator.application.providers import (
    CancellationContext,
    EmbeddingRequest,
    ProviderResult,
    ProviderStatus,
)
from gamingcreator.domain.models import Embedding, EmbeddingSpace
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider

# One retained corpus per process. For long timelines use 3 KiB of float64 data
# per row plus identifiers and metadata, within the 128 MiB passage budget.
MAX_PASSAGES = 25_000


def _retain(passages: tuple[Embedding, ...]) -> tuple[Embedding, ...]:
    if len(passages) <= 8192:
        return passages
    return tuple(
        replace(item, vector=memoryview(array("d", item.vector).tobytes()).cast("d"))
        for item in passages
    )


@dataclass(frozen=True, slots=True)
class _Snapshot:
    repository: Path
    project: Path
    run_id: str
    space: EmbeddingSpace
    passages: tuple[Embedding, ...]

    def matches(self, request: EmbeddingRequest) -> bool:
        return (
            self.run_id == request.run_id
            and len(self.passages) == len(request.texts) - 1
            and all(
                item.text_hash == hashlib.sha256(text.encode()).hexdigest()
                for item, text in zip(self.passages, request.texts[1:], strict=True)
            )
        )


class PassageCache:
    def __init__(self) -> None:
        self._lock = Lock()
        self._snapshot: _Snapshot | None = None

    def read(self) -> _Snapshot | None:
        with self._lock:
            return self._snapshot

    def publish(self, snapshot: _Snapshot) -> None:
        with self._lock:
            self._snapshot = snapshot


@dataclass(frozen=True, slots=True)
class StudioEmbeddings:
    provider: LocalEmbeddingProvider
    project: Path
    cache: PassageCache

    async def embed(
        self, request: EmbeddingRequest, context: CancellationContext
    ) -> ProviderResult[tuple[Embedding, ...]]:
        local = self.provider
        if (
            not local.use_cache
            or local.space.dimension != 384
            or request.schema_version != "embedding-v1"
            or not 2 <= len(request.texts) <= MAX_PASSAGES + 1
            or not all(isinstance(text, str) for text in request.texts)
            or not request.texts[0].startswith("query: ")
            or not all(text.startswith("passage: ") for text in request.texts[1:])
        ):
            return await local.embed(request, context)
        started = monotonic()
        snapshot = self.cache.read()
        if (
            snapshot is not None
            and snapshot.repository == local.repository
            and snapshot.project == self.project
            and snapshot.space == local.space
            and snapshot.matches(request)
        ):
            # Always verify the pinned model and embed the actual query. Keep a
            # local reference across await even if another project replaces the slot.
            result = await local.embed(replace(request, texts=request.texts[:1]), context)
            if result.status != ProviderStatus.COMPLETED or result.output is None:
                return result
            if result.metadata.execution_details is None:
                return await local.embed(request, context)
            details = json.loads(result.metadata.execution_details)
            count = len(snapshot.passages)
            details["cachedTexts"] += count
            details["memoryPassages"] = count
            details["totalTexts"] = len(request.texts)
            metadata = replace(
                result.metadata,
                elapsed_ms=int((monotonic() - started) * 1000),
                execution_details=json.dumps(details, sort_keys=True),
            )
            return replace(result, output=result.output + snapshot.passages, metadata=metadata)

        result = await local.embed(request, context)
        if result.status == ProviderStatus.COMPLETED and result.output is not None:
            self.cache.publish(
                _Snapshot(
                    local.repository,
                    self.project,
                    request.run_id,
                    local.space,
                    _retain(result.output[1:]),
                )
            )
        return result
