"""HTTP client for the shared inference platform.

Implements the consumer side of `inference-platform/contract/INFERENCE_CONTRACT.md`.
Request-path calls are fail-open by design: the gateway must still answer from the
provider when the inference service is unreachable, so callers treat
`InferenceUnavailable` as "skip the cache layer", never as a request failure.
Startup is the exception -- `verify()` raises `InferenceConfigError` so a
misconfigured or missing engine stops the process instead of silently serving
with no cache at all.

Score scales are preserved deliberately. The contract exposes normalized
`score`/`probabilities` *and* `score_raw`/`logits`; this client returns the raw
values because every existing threshold in the gateway was calibrated against
raw cross-encoder logits. Adopting the normalized scale is a separate, measured
change (see `docs/ARCHITECTURE.md`, shadow cache mode).
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from typing import Any, overload

import httpx

from app.core.config import config
from app.core.retry import execute_with_retry

logger = logging.getLogger(__name__)

# Reasonable for a local sidecar: fast to fail, and the caller degrades to the
# provider path rather than hanging the request.
_CONNECT_TIMEOUT = 2.0


class InferenceError(RuntimeError):
    """Base class for inference-platform failures."""


class InferenceUnavailable(InferenceError):
    """The engine could not answer: transport failure, timeout, 5xx, or 503.

    Callers must degrade (skip semantic cache / use judge fallbacks) instead of
    raising to the client.
    """


class InferenceUnreachable(InferenceUnavailable):
    """No TCP connection could be made: the engine is down or not deployed.

    Distinguished from other `InferenceUnavailable` failures because retrying a
    refused connection cannot succeed and would only add backoff latency to a
    cache lookup that is about to fall through to the provider anyway.
    """


class InferenceRequestError(InferenceError):
    """The engine rejected the request (4xx other than 429).

    This is a caller bug -- a wrong model id or a payload the contract does not
    allow -- so it is logged loudly rather than silently swallowed.
    """


class InferenceConfigError(InferenceError):
    """The engine cannot serve this gateway; the process must not start.

    Raised only from `verify()` at startup. A request-path failure is a
    `InferenceUnavailable` and degrades; a boot-time failure means every request
    would silently bypass the cache, so it is fatal instead.
    """


def _is_retryable(exc: BaseException) -> bool:
    """Transient faults only: 5xx, throttling, timeouts.

    A refused/failed connection is not transient -- the engine is down -- so it
    fails fast instead of spending the request's latency budget on backoff.
    """
    return isinstance(exc, InferenceUnavailable) and not isinstance(
        exc, InferenceUnreachable
    )


@dataclass
class SparseVector:
    """Sparse lexical vector (indices + weights) produced by FastEmbed/BM25."""

    indices: list[int]
    values: list[float]


@dataclass
class DualEmbeddingResult:
    """Combined dense and sparse embedding results from a single request."""

    dense: list[list[float]]
    sparse: list[SparseVector] | None = None


class InferenceClient:
    """Async client for embeddings, reranking, and NLI.

    Sync variants exist for the two places that legitimately run off the event
    loop (the reranker pipeline, which is dispatched with `asyncio.to_thread`,
    and CLI scripts). Mixing them is fine; calling a sync variant from a
    coroutine is not, because it blocks the loop for the full round trip.

    Supports per-role endpoint URLs (`embed_url`, `rerank_url`, `relevance_url`,
    `nli_url`) for production deployments where models are split across distinct
    microservices or containers. Each role URL falls back to `base_url` when unset,
    preserving single-container / local development with zero overhead.
    """

    def __init__(
        self,
        base_url: str | None = None,
        *,
        embed_url: str | None = None,
        rerank_url: str | None = None,
        relevance_url: str | None = None,
        nli_url: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.base_url = (base_url or config.INFERENCE_BASE_URL).rstrip("/")
        self.embed_url = (embed_url or config.INFERENCE_EMBED_URL).rstrip("/")
        self.rerank_url = (rerank_url or config.INFERENCE_RERANK_URL).rstrip("/")
        self.relevance_url = (relevance_url or config.INFERENCE_RELEVANCE_URL).rstrip(
            "/"
        )
        self.nli_url = (nli_url or config.INFERENCE_NLI_URL).rstrip("/")

        self.enabled = bool(
            self.base_url
            or self.embed_url
            or self.rerank_url
            or self.relevance_url
            or self.nli_url
        )
        self.timeout = timeout if timeout is not None else config.INFERENCE_TIMEOUT_SECONDS
        self.max_retries = max_retries if max_retries is not None else config.INFERENCE_MAX_RETRIES

        self._async_clients: dict[str, httpx.AsyncClient] = {}
        self._sync_clients: dict[str, httpx.Client] = {}

    def url_for(self, role: str) -> str:
        """Resolve the effective base URL for a given role.

        Per-role URL overrides take precedence; if unset, fall back to self.base_url.
        """
        if role == "embed":
            return self.embed_url or self.base_url
        if role == "rerank":
            return self.rerank_url or self.base_url
        if role == "relevance":
            return self.relevance_url or self.rerank_url or self.base_url
        if role in ("nli", "classify"):
            return self.nli_url or self.base_url
        return self.base_url

    def timeout_for(self, role: str) -> float:
        """Resolve the configured timeout for a given role."""
        if role == "embed":
            return config.INFERENCE_EMBED_TIMEOUT_SECONDS
        if role == "rerank":
            return config.INFERENCE_RERANK_TIMEOUT_SECONDS
        if role == "relevance":
            return config.INFERENCE_RELEVANCE_TIMEOUT_SECONDS
        if role in ("nli", "classify"):
            return config.INFERENCE_NLI_TIMEOUT_SECONDS
        return self.timeout

    # -- backward-compatible client accessors -------------------------------

    @property
    def _async_client(self) -> httpx.AsyncClient | None:
        target_url = self.base_url or (
            next(iter(self._async_clients)) if self._async_clients else ""
        )
        return self._async_clients.get(target_url)

    @_async_client.setter
    def _async_client(self, client: httpx.AsyncClient | None) -> None:
        if client is None:
            self._async_clients.clear()
        else:
            target_url = self.base_url or ""
            self._async_clients[target_url] = client

    @property
    def _sync_client(self) -> httpx.Client | None:
        target_url = self.base_url or (
            next(iter(self._sync_clients)) if self._sync_clients else ""
        )
        return self._sync_clients.get(target_url)

    @_sync_client.setter
    def _sync_client(self, client: httpx.Client | None) -> None:
        if client is None:
            self._sync_clients.clear()
        else:
            target_url = self.base_url or ""
            self._sync_clients[target_url] = client

    # -- lifecycle ---------------------------------------------------------

    def _limits(self) -> httpx.Limits:
        return httpx.Limits(max_keepalive_connections=20, max_connections=100)

    def _timeout_for_val(self, val: float) -> httpx.Timeout:
        return httpx.Timeout(val, connect=_CONNECT_TIMEOUT)

    def _async_for(
        self, url: str | None = None, timeout: float | None = None
    ) -> httpx.AsyncClient:
        target_url = url or self.base_url
        effective_timeout = timeout or self.timeout
        client = self._async_clients.get(target_url)
        if client is None and self.base_url in self._async_clients and not target_url:
            client = self._async_clients.get(self.base_url)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                base_url=target_url,
                timeout=self._timeout_for_val(effective_timeout),
                limits=self._limits(),
            )
            self._async_clients[target_url] = client
        return client

    def _sync_for(
        self, url: str | None = None, timeout: float | None = None
    ) -> httpx.Client:
        target_url = url or self.base_url
        effective_timeout = timeout or self.timeout
        client = self._sync_clients.get(target_url)
        if client is None and self.base_url in self._sync_clients and not target_url:
            client = self._sync_clients.get(self.base_url)
        if client is None or client.is_closed:
            client = httpx.Client(
                base_url=target_url,
                timeout=self._timeout_for_val(effective_timeout),
                limits=self._limits(),
            )
            self._sync_clients[target_url] = client
        return client

    def _async(self) -> httpx.AsyncClient:
        return self._async_for(self.base_url)

    def _sync(self) -> httpx.Client:
        return self._sync_for(self.base_url)

    async def aclose(self) -> None:
        for client in list(self._async_clients.values()):
            if not client.is_closed:
                await client.aclose()
        self._async_clients.clear()
        for sync_client in list(self._sync_clients.values()):
            if not sync_client.is_closed:
                sync_client.close()
        self._sync_clients.clear()

    # -- error mapping -----------------------------------------------------

    @staticmethod
    def _raise_for(response: httpx.Response, operation: str) -> None:
        if response.status_code < 400:
            return
        detail: Any
        try:
            detail = response.json()
        except ValueError:
            detail = response.text[:500]
        # 429 is a transient throttle; 503 means "model not loaded yet". Both are
        # worth retrying and both must degrade rather than fail the request.
        if response.status_code == 429 or response.status_code >= 500:
            raise InferenceUnavailable(
                f"{operation} -> HTTP {response.status_code}: {detail}"
            )
        raise InferenceRequestError(
            f"{operation} -> HTTP {response.status_code}: {detail}"
        )

    def _transport_error(
        self, exc: Exception, operation: str, target_url: str = ""
    ) -> InferenceUnavailable:
        url = target_url or self.base_url
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return InferenceUnreachable(
                f"{operation} failed: cannot connect to {url} ({exc!r})"
            )
        return InferenceUnavailable(f"{operation} failed: {exc!r}")

    # -- embeddings --------------------------------------------------------

    @staticmethod
    def _pin_for(role: str) -> str:
        return {
            "embed": config.INFERENCE_EMBED_MODEL,
            "rerank": config.INFERENCE_RERANK_MODEL,
            "relevance": config.INFERENCE_RELEVANCE_MODEL,
            "nli": config.INFERENCE_NLI_MODEL,
        }.get(role, "")

    @classmethod
    def _with_role(
        cls, payload: dict[str, Any], role: str, model: str | None
    ) -> dict[str, Any]:
        """Name the role, and pin the model only when one is configured."""
        pin = model or cls._pin_for(role)
        if pin:
            payload["model"] = pin
        else:
            payload["role"] = role
        return payload

    def _embed_payload(
        self,
        texts: list[str],
        model: str | None,
        dense: bool = True,
        sparse: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "input": texts,
            "dense": dense,
            "sparse": sparse,
        }
        return self._with_role(payload, "embed", model)

    @staticmethod
    def _extract_vectors(body: dict[str, Any], expected: int) -> list[list[float]]:
        data = body.get("data")
        if not isinstance(data, list) or len(data) != expected:
            raise InferenceUnavailable(
                f"embeddings response had {len(data or [])} vectors, expected {expected}"
            )
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        return [[float(v) for v in item["embedding"]] for item in ordered]

    @staticmethod
    def _extract_dual_vectors(
        body: dict[str, Any], expected: int
    ) -> DualEmbeddingResult:
        dense_vectors: list[list[float]] = []
        if "data" in body and isinstance(body["data"], list):
            ordered = sorted(body["data"], key=lambda item: item.get("index", 0))
            dense_vectors = [[float(v) for v in item["embedding"]] for item in ordered]

        sparse_vectors: list[SparseVector] | None = None
        if "sparse" in body and isinstance(body["sparse"], list):
            ordered_sparse = sorted(body["sparse"], key=lambda item: item.get("index", 0))
            sparse_vectors = [
                SparseVector(
                    indices=[int(idx) for idx in item.get("indices", [])],
                    values=[float(val) for val in item.get("values", [])],
                )
                for item in ordered_sparse
            ]

        return DualEmbeddingResult(dense=dense_vectors, sparse=sparse_vectors)

    @overload
    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> list[list[float]] | DualEmbeddingResult: ...

    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> Any:
        if not texts:
            return DualEmbeddingResult(dense=[]) if sparse else []
        if sparse or not dense:
            return await self.embed_dual(texts, dense=dense, sparse=sparse, model=model)

        url = self.url_for("embed")
        timeout = self.timeout_for("embed")
        payload = self._embed_payload(texts, model, dense=True, sparse=False)

        async def _call() -> list[list[float]]:
            try:
                response = await self._async_for(url, timeout).post(
                    "/embeddings", json=payload
                )
            except (httpx.HTTPError, OSError) as exc:
                raise self._transport_error(exc, "embeddings", url) from exc
            self._raise_for(response, "embeddings")
            return self._extract_vectors(response.json(), len(texts))

        return await execute_with_retry(
            _call,
            timeout_seconds=timeout,
            max_retries=self.max_retries,
            retry_predicate=_is_retryable,
        )

    async def embed_one(self, text: str, *, model: str | None = None) -> list[float]:
        vectors = await self.embed([text], model=model)
        return vectors[0]

    @overload
    def embed_sync(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> list[list[float]] | DualEmbeddingResult: ...

    def embed_sync(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> Any:
        if not texts:
            return DualEmbeddingResult(dense=[]) if sparse else []
        if sparse or not dense:
            return self.embed_dual_sync(texts, dense=dense, sparse=sparse, model=model)

        url = self.url_for("embed")
        timeout = self.timeout_for("embed")
        payload = self._embed_payload(texts, model, dense=True, sparse=False)
        try:
            response = self._sync_for(url, timeout).post("/embeddings", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise self._transport_error(exc, "embeddings", url) from exc
        self._raise_for(response, "embeddings")
        return self._extract_vectors(response.json(), len(texts))

    async def embed_dual(
        self,
        texts: list[str],
        *,
        dense: bool = True,
        sparse: bool = True,
        role: str = "embed",
        model: str | None = None,
    ) -> DualEmbeddingResult:
        """Perform dual dense + sparse embedding according to INFERENCE_CONTRACT.md."""
        if not texts:
            return DualEmbeddingResult(dense=[])

        url = self.url_for(role)
        timeout = self.timeout_for(role)
        payload = self._embed_payload(texts, model, dense=dense, sparse=sparse)

        async def _call() -> DualEmbeddingResult:
            try:
                response = await self._async_for(url, timeout).post(
                    "/embeddings", json=payload
                )
            except (httpx.HTTPError, OSError) as exc:
                raise self._transport_error(exc, "embeddings", url) from exc
            self._raise_for(response, "embeddings")
            return self._extract_dual_vectors(response.json(), len(texts))

        return await execute_with_retry(
            _call,
            timeout_seconds=timeout,
            max_retries=self.max_retries,
            retry_predicate=_is_retryable,
        )

    def embed_dual_sync(
        self,
        texts: list[str],
        *,
        dense: bool = True,
        sparse: bool = True,
        role: str = "embed",
        model: str | None = None,
    ) -> DualEmbeddingResult:
        """Synchronous variant of dual dense + sparse embedding."""
        if not texts:
            return DualEmbeddingResult(dense=[])

        url = self.url_for(role)
        timeout = self.timeout_for(role)
        payload = self._embed_payload(texts, model, dense=dense, sparse=sparse)
        try:
            response = self._sync_for(url, timeout).post("/embeddings", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise self._transport_error(exc, "embeddings", url) from exc
        self._raise_for(response, "embeddings")
        return self._extract_dual_vectors(response.json(), len(texts))

    # -- rerank ------------------------------------------------------------

    @staticmethod
    def _extract_scores(body: dict[str, Any], expected: int) -> list[float]:
        """Raw logits in *input* order (prefers ``score_raw`` over normalized ``score``)."""
        results = body.get("results")
        if not isinstance(results, list) or len(results) != expected:
            raise InferenceUnavailable(
                f"rerank response had {len(results or [])} results, expected {expected}"
            )
        scores = [0.0] * expected
        for item in results:
            index = int(item["index"])
            if not 0 <= index < expected:
                raise InferenceUnavailable(f"rerank index {index} out of range")
            raw_score = item.get("score_raw")
            if raw_score is None:
                raw_score = item.get("score", 0.0)
            scores[index] = float(raw_score)
        return scores

    # Backward compatible alias for tests/callers
    _extract_rerank_scores = _extract_scores

    def _rerank_payload(
        self,
        query: str,
        documents: list[str],
        role: str,
        model: str | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"query": query, "documents": documents}
        return self._with_role(payload, role, model)

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        role: str = "rerank",
        model: str | None = None,
    ) -> list[float]:
        if not documents:
            return []
        url = self.url_for(role)
        timeout = self.timeout_for(role)
        payload = self._rerank_payload(query, documents, role, model)

        async def _call() -> list[float]:
            try:
                response = await self._async_for(url, timeout).post(
                    "/rerank", json=payload
                )
            except (httpx.HTTPError, OSError) as exc:
                raise self._transport_error(exc, "rerank", url) from exc
            self._raise_for(response, "rerank")
            return self._extract_scores(response.json(), len(documents))

        return await execute_with_retry(
            _call,
            timeout_seconds=timeout,
            max_retries=self.max_retries,
            retry_predicate=_is_retryable,
        )

    def rerank_sync(
        self,
        query: str,
        documents: list[str],
        *,
        role: str = "rerank",
        model: str | None = None,
    ) -> list[float]:
        if not documents:
            return []
        url = self.url_for(role)
        timeout = self.timeout_for(role)
        payload = self._rerank_payload(query, documents, role, model)
        try:
            response = self._sync_for(url, timeout).post("/rerank", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise self._transport_error(exc, "rerank", url) from exc
        self._raise_for(response, "rerank")
        return self._extract_scores(response.json(), len(documents))

    # -- NLI ---------------------------------------------------------------

    @staticmethod
    def _logits_for(item: dict[str, Any], labels: list[str]) -> list[float]:
        logits = item.get("logits")
        if isinstance(logits, list) and logits:
            return [float(v) for v in logits[: len(labels)]]
        probabilities = item.get("probabilities") or {}
        return [
            math.log(max(float(probabilities.get(label, 0.0)), 1e-12))
            for label in labels
        ]

    def _classify_payload(
        self, pairs: list[tuple[str, str]], model: str | None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "pairs": [[premise, hypothesis] for premise, hypothesis in pairs]
        }
        return self._with_role(payload, "nli", model)

    @staticmethod
    def _extract_logits(body: dict[str, Any], expected: int) -> list[list[float]]:
        results = body.get("results")
        labels = body.get("labels") or []
        if not isinstance(results, list) or len(results) != expected:
            raise InferenceUnavailable(
                f"classify response had {len(results or [])} results, expected {expected}"
            )
        ordered = sorted(results, key=lambda item: item.get("index", 0))
        return [InferenceClient._logits_for(item, labels) for item in ordered]

    async def classify(
        self, pairs: list[tuple[str, str]], *, model: str | None = None
    ) -> list[list[float]]:
        if not pairs:
            return []
        url = self.url_for("nli")
        timeout = self.timeout_for("nli")
        payload = self._classify_payload(pairs, model)

        async def _call() -> list[list[float]]:
            try:
                response = await self._async_for(url, timeout).post(
                    "/classify", json=payload
                )
            except (httpx.HTTPError, OSError) as exc:
                raise self._transport_error(exc, "classify", url) from exc
            self._raise_for(response, "classify")
            return self._extract_logits(response.json(), len(pairs))

        return await execute_with_retry(
            _call,
            timeout_seconds=timeout,
            max_retries=self.max_retries,
            retry_predicate=_is_retryable,
        )

    def classify_sync(
        self, pairs: list[tuple[str, str]], *, model: str | None = None
    ) -> list[list[float]]:
        if not pairs:
            return []
        url = self.url_for("nli")
        timeout = self.timeout_for("nli")
        payload = self._classify_payload(pairs, model)
        try:
            response = self._sync_for(url, timeout).post("/classify", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise self._transport_error(exc, "classify", url) from exc
        self._raise_for(response, "classify")
        return self._extract_logits(response.json(), len(pairs))

    # -- startup verification ----------------------------------------------

    def required_roles(self) -> list[str]:
        """Roles this gateway depends on, honouring the USE_* role toggles."""
        roles = ["embed"]
        if config.USE_RERANKER_MODEL:
            roles.append("rerank")
        if config.USE_RELEVANCE_MODEL:
            roles.append("relevance")
        if config.USE_NLI_MODEL:
            roles.append("nli")
        return roles

    def role_urls(self) -> dict[str, str]:
        """Resolve the endpoint that serves each role."""
        return {
            "embed": self.embed_url or self.base_url,
            "rerank": self.rerank_url or self.base_url,
            "relevance": self.relevance_url or self.rerank_url or self.base_url,
            "nli": self.nli_url or self.base_url,
        }

    async def verify(self) -> dict[str, Any]:
        """Fail startup unless the engine can serve every role this gateway needs."""
        if not self.enabled:
            raise InferenceConfigError(
                "INFERENCE_BASE_URL is not set. Dense embeddings, reranking and NLI "
                "are served by the inference engine; start the inference engine and "
                "point INFERENCE_BASE_URL at it."
            )

        role_urls = self.role_urls()
        bodies: dict[str, dict[str, Any]] = {}
        unverified: set[str] = set()
        for url in sorted({url for url in role_urls.values() if url}):
            try:
                response = await self._async_for(url).get("/models")
            except (httpx.HTTPError, OSError) as exc:
                raise InferenceConfigError(
                    f"inference: cannot reach {url} ({exc!r}). Start the inference "
                    "engine or fix INFERENCE_BASE_URL."
                ) from exc
            if response.status_code in (404, 405):
                unverified.add(url)
                logger.warning(
                    "inference: %s does not implement GET /models (HTTP %s); role and "
                    "dimension verification is skipped for it.",
                    url,
                    response.status_code,
                )
                bodies[url] = {}
                continue
            if response.status_code >= 400:
                raise InferenceConfigError(
                    f"inference: {url}/models returned HTTP {response.status_code}"
                )
            bodies[url] = response.json() or {}

        missing = [
            role
            for role in self.required_roles()
            if role_urls[role] not in unverified
            and role not in ((bodies.get(role_urls[role]) or {}).get("loaded") or {})
        ]
        if missing:
            loaded: set[str] = set()
            failed: dict[str, Any] = {}
            for body in bodies.values():
                loaded.update(body.get("loaded") or {})
                failed.update(body.get("failed") or {})
            raise InferenceConfigError(
                f"inference: engine is missing required role(s) {sorted(missing)}; "
                f"loaded={sorted(loaded)} failed={failed}."
            )

        embed = ((bodies.get(role_urls["embed"]) or {}).get("loaded") or {}).get(
            "embed"
        ) or {}
        remote_dim = embed.get("dim")
        if remote_dim and int(remote_dim) != int(config.INFERENCE_EMBEDDING_DIM):
            raise InferenceConfigError(
                f"inference: engine serves dim={remote_dim} but the gateway expects "
                f"INFERENCE_EMBEDDING_DIM={config.INFERENCE_EMBEDDING_DIM}."
            )
        remote_model = str(embed.get("model") or "")
        if (
            remote_model
            and config.EMBEDDING_MODEL_NAME
            and config.EMBEDDING_MODEL_NAME not in remote_model
        ):
            raise InferenceConfigError(
                f"inference: engine serves {remote_model} but "
                f"EMBEDDING_MODEL_NAME={config.EMBEDDING_MODEL_NAME}."
            )

        logger.debug(
            "inference: verified %d role(s) across %d endpoint(s) "
            "(embed=%s rev=%s dim=%s device=%s)",
            len(self.required_roles()),
            len(bodies),
            remote_model,
            embed.get("revision"),
            remote_dim,
            next(iter(bodies.values())).get("device"),
        )
        return next(iter(bodies.values()))

    async def healthy(self) -> bool:
        """Non-raising `verify()`, for dependency alerting (`/health/deps`)."""
        try:
            await self.verify()
        except InferenceError:
            return False
        return True


class MockInferenceClient(InferenceClient):
    """Deterministic offline inference client for unit tests and local isolation."""

    def __init__(self, dimension: int = 384) -> None:
        super().__init__(base_url="http://mock-inference:7997", timeout=1.0, max_retries=0)
        self.dimension = dimension

    def _mock_dense(self, text: str) -> list[float]:
        hasher = hashlib.sha256(text.encode("utf-8"))
        digest = hasher.digest()
        raw = [float(digest[i % len(digest)]) - 128.0 for i in range(self.dimension)]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [round(x / norm, 6) for x in raw]

    def _mock_sparse(self, text: str) -> SparseVector:
        tokens = re.findall(r"\w+", text.lower())
        if not tokens:
            return SparseVector(indices=[1], values=[1.0])

        counts: dict[int, int] = {}
        for token in tokens:
            token_id = int(hashlib.md5(token.encode("utf-8")).hexdigest()[:8], 16) % 10_000_000 + 1
            counts[token_id] = counts.get(token_id, 0) + 1

        indices = sorted(counts.keys())
        values = [round(float(counts[k]), 4) for k in indices]
        return SparseVector(indices=indices, values=values)

    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> Any:
        return self.embed_sync(texts, model=model, dense=dense, sparse=sparse)

    def embed_sync(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        dense: bool = True,
        sparse: bool = False,
    ) -> Any:
        dense_vecs = [self._mock_dense(t) for t in texts] if dense else []
        if sparse or not dense:
            sparse_vecs = [self._mock_sparse(t) for t in texts] if sparse else None
            return DualEmbeddingResult(dense=dense_vecs, sparse=sparse_vecs)
        return dense_vecs

    async def embed_dual(
        self,
        texts: list[str],
        *,
        dense: bool = True,
        sparse: bool = True,
        role: str = "embed",
        model: str | None = None,
    ) -> DualEmbeddingResult:
        return self.embed_dual_sync(texts, dense=dense, sparse=sparse, role=role, model=model)

    def embed_dual_sync(
        self,
        texts: list[str],
        *,
        dense: bool = True,
        sparse: bool = True,
        role: str = "embed",
        model: str | None = None,
    ) -> DualEmbeddingResult:
        dense_vecs = [self._mock_dense(t) for t in texts] if dense else []
        sparse_vecs = [self._mock_sparse(t) for t in texts] if sparse else None
        return DualEmbeddingResult(dense=dense_vecs, sparse=sparse_vecs)

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        role: str = "rerank",
        model: str | None = None,
    ) -> list[float]:
        return self.rerank_sync(query, documents, role=role, model=model)

    def rerank_sync(
        self,
        query: str,
        documents: list[str],
        *,
        role: str = "rerank",
        model: str | None = None,
    ) -> list[float]:
        q_tokens = set(re.findall(r"\w+", query.lower()))
        scores: list[float] = []
        for doc in documents:
            d_tokens = set(re.findall(r"\w+", doc.lower()))
            overlap = len(q_tokens.intersection(d_tokens))
            score = round(min(1.0, overlap / (len(q_tokens) or 1)), 4)
            scores.append(score)
        return scores

    async def verify(self) -> dict[str, Any]:
        return {
            "device": "mock",
            "loaded": {
                "embed": {"dim": self.dimension, "model": config.EMBEDDING_MODEL_NAME},
                "rerank": {"model": "mock-reranker"},
                "relevance": {"model": "mock-relevance"},
                "nli": {"model": "mock-nli"},
            },
        }

    async def healthy(self) -> bool:
        return True
