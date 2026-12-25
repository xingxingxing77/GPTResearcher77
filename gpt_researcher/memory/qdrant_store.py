# -*- coding: utf-8 -*-
"""Qdrant 情景记忆存储适配器（plan/17 D3）。

契约对齐 SQLite 版 EpisodicMemoryStore（plan/17 §6.2 必须显式补齐）：
1. 同作用域同 run_id 更新：保留原逻辑编号、创建时间、最近使用时间与使用计数；
2. 同作用域其他 run_id 但摘要指纹相同：返回 "duplicate"，不新增点；
3. 来源去重最多十条、无有效来源不写；
4. 使用计数、作用域删除与普通写入共用同一进程内写入锁；
5. 向量为空/零/非有限/错维拒绝；写入结果不明按确定性编号核对，不盲重试。

物理点编号由 (scope, run_id) 确定性生成；载荷保留原逻辑编号。
首版一个后端进程一个写入者；不宣称多进程强一致性。
"""

from __future__ import annotations

import logging
import math
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models as rest

from .memory_models import EpisodicMemoryRecord
from .lexical_profile import LexicalData

__all__ = [
    "AmbiguousWriteError",
    "MEMORY_FORMAT_VERSION",
    "MemoryHit",
    "PAYLOAD_INDEX_FIELDS",
    "QdrantEpisodicStore",
    "deterministic_point_id",
]

logger = logging.getLogger("research")

MEMORY_FORMAT_VERSION = 1
PAYLOAD_INDEX_FIELDS = (
    "scope",
    "status",
    "embedding_model",
    "run_id",
    "summary_hash",
    "memory_id",
)

_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "gptr-episodic-v1")

# 进程级单写入者锁：所有实例共享，覆盖写入/使用计数/删除短临界区
_WRITE_LOCK = threading.RLock()


class AmbiguousWriteError(RuntimeError):
    """写入结果无法确认（核对失败）；调用方应跳过本次记忆写入。"""


@dataclass
class MemoryHit:
    """一条记忆与其词项数据。"""

    record: EpisodicMemoryRecord
    lexical: LexicalData | None


def deterministic_point_id(scope: str, run_id: str) -> str:
    """由 (scope, run_id) 生成确定性物理点编号（同一研究重试落在同一点）。"""
    return str(uuid.uuid5(_NAMESPACE, f"{scope}\x1f{run_id}"))


def _to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _one_line(value: str) -> str:
    return " ".join(str(value or "").split())


class QdrantEpisodicStore:
    """Qdrant 情景记忆存储：一条记忆一个点，1024 维余弦稠密向量。"""

    def __init__(
        self,
        *,
        collection_name: str,
        url: str | None = None,
        vector_size: int = 1024,
        timeout_seconds: float = 30.0,
        client: QdrantClient | None = None,
        api_key: str | None = None,
    ) -> None:
        # 2026-11-22 plan/39：url/api_key 支持 env 默认——不传参时读
        # MEMORY_QDRANT_URL（缺省本机 6333）与 QDRANT_API_KEY（云端集群用，
        # 本机留空即 None），同一份代码兼容本机与云端两种后端。
        resolved_url = url or os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333")
        resolved_key = api_key if api_key is not None else (os.environ.get("QDRANT_API_KEY") or None)
        self._client = client if client is not None else QdrantClient(
            url=resolved_url, api_key=resolved_key, timeout=timeout_seconds
        )
        self._collection = collection_name
        self._vector_size = vector_size
        self._ready = False

    # ---------- 集合与索引 ----------

    def _ensure_collection(self) -> None:
        """懒建集合：初始化不联网（记忆依赖失败不影响后端存活），
        首次使用时才建集合与索引；重复调用幂等。
        """
        if self._ready:
            return
        if not self._client.collection_exists(self._collection):
            self._client.create_collection(
                collection_name=self._collection,
                vectors_config=rest.VectorParams(
                    size=self._vector_size,
                    distance=rest.Distance.COSINE,
                ),
            )
        for field in PAYLOAD_INDEX_FIELDS:
            self._client.create_payload_index(
                collection_name=self._collection,
                field_name=field,
                field_schema=rest.PayloadSchemaType.KEYWORD,
            )
        self._ready = True

    # ---------- 写入 ----------

    @staticmethod
    def _validate_vector(record: EpisodicMemoryRecord) -> None:
        vector = record.embedding
        if not vector:
            raise ValueError("拒绝写入：向量为空")
        if len(vector) != record.embedding_dim:
            raise ValueError("拒绝写入：向量维度与声明不一致")
        if not all(math.isfinite(value) for value in vector):
            raise ValueError("拒绝写入：向量含非有限值")
        if all(value == 0.0 for value in vector):
            raise ValueError("拒绝写入：零向量不可检索")

    @staticmethod
    def _validate_sources(record: EpisodicMemoryRecord) -> list[str]:
        urls = [_one_line(url) for url in (record.source_urls or [])]
        urls = [url for url in urls if url]
        deduped: list[str] = []
        for url in urls:
            if url not in deduped:
                deduped.append(url)
        if not deduped:
            raise ValueError("拒绝写入：无有效来源")
        return deduped[:10]

    def _payload_from_record(
        self, record: EpisodicMemoryRecord, lexical: LexicalData | None
    ) -> dict[str, Any]:
        return {
            "memory_id": record.id,
            "scope": record.scope,
            "query": record.query,
            "summary": record.summary,
            "source_urls": self._validate_sources(record),
            "embedding_model": record.embedding_model,
            "embedding_dim": record.embedding_dim,
            "run_id": record.run_id,
            "summary_hash": record.summary_hash,
            "created_at": _to_iso(record.created_at),
            "last_used_at": (
                _to_iso(record.last_used_at) if record.last_used_at else None
            ),
            "use_count": int(record.use_count),
            "status": record.status or "active",
            "lexical_profile_id": lexical.profile_id if lexical else None,
            "term_frequencies": dict(lexical.term_frequencies) if lexical else {},
            "document_length": int(lexical.document_length) if lexical else 0,
            "format_version": MEMORY_FORMAT_VERSION,
        }

    def _find_duplicate(
        self, record: EpisodicMemoryRecord
    ) -> bool:
        """同作用域、同摘要指纹、但 run_id 不同的记录视为重复。"""
        points, _ = self._client.scroll(
            collection_name=self._collection,
            scroll_filter=rest.Filter(
                must=[
                    rest.FieldCondition(key="scope", match=rest.MatchValue(value=record.scope)),
                    rest.FieldCondition(
                        key="summary_hash", match=rest.MatchValue(value=record.summary_hash)
                    ),
                ],
                must_not=[
                    rest.FieldCondition(
                        key="run_id", match=rest.MatchValue(value=record.run_id)
                    )
                ],
            ),
            limit=1,
            with_payload=False,
            with_vectors=False,
        )
        return bool(points)

    def upsert(
        self, record: EpisodicMemoryRecord, lexical: LexicalData | None = None
    ) -> str:
        """写入一条记忆；同 run_id 更新，同摘要哈希跨研究跳过。

        Returns:
            "written" 或 "duplicate"。

        Raises:
            ValueError: 向量或来源校验失败。
            AmbiguousWriteError: 写入异常且按确定性编号核对仍无法确认。
        """
        self._validate_vector(record)
        self._ensure_collection()
        point_id = deterministic_point_id(record.scope, record.run_id)
        with _WRITE_LOCK:
            if self._find_duplicate(record):
                return "duplicate"

            existing = self._get_point(point_id)
            if existing is not None:
                payload = self._payload_from_record(record, lexical)
                # 同研究更新：保留旧逻辑编号、创建时间、使用计数与最近使用时间
                payload["memory_id"] = existing.payload["memory_id"]
                payload["created_at"] = existing.payload["created_at"]
                payload["use_count"] = existing.payload.get("use_count", 0)
                payload["last_used_at"] = existing.payload.get("last_used_at")
            else:
                payload = self._payload_from_record(record, lexical)

            try:
                self._client.upsert(
                    collection_name=self._collection,
                    points=[rest.PointStruct(id=point_id, vector=record.embedding, payload=payload)],
                    wait=True,
                )
            except Exception as exc:
                verified = self._get_point(point_id)
                if (
                    verified is not None
                    and verified.payload.get("summary_hash") == record.summary_hash
                    and verified.payload.get("memory_id") == payload["memory_id"]
                ):
                    logger.warning(
                        "Qdrant upsert 异常但确定性编号核对通过：%s", exc
                    )
                    return "written"
                raise AmbiguousWriteError(
                    f"写入结果不明且核对失败：{exc}"
                ) from exc
            return "written"

    # ---------- 读取 ----------

    def _get_point(self, point_id: str) -> rest.Record | None:
        points = self._client.retrieve(
            collection_name=self._collection,
            ids=[point_id],
            with_payload=True,
            with_vectors=True,
        )
        return points[0] if points else None

    @staticmethod
    def _record_from_point(payload: dict, vector: list[float]) -> EpisodicMemoryRecord:
        return EpisodicMemoryRecord(
            id=payload["memory_id"],
            scope=payload["scope"],
            query=payload["query"],
            summary=payload["summary"],
            source_urls=list(payload.get("source_urls") or []),
            embedding=vector,
            embedding_model=payload["embedding_model"],
            embedding_dim=int(payload["embedding_dim"]),
            run_id=payload["run_id"],
            summary_hash=payload["summary_hash"],
            created_at=_from_iso(payload["created_at"]),
            last_used_at=(
                _from_iso(payload["last_used_at"])
                if payload.get("last_used_at")
                else None
            ),
            use_count=int(payload.get("use_count", 0)),
            status=payload.get("status", "active"),
        )

    @staticmethod
    def _lexical_from_payload(payload: dict) -> LexicalData | None:
        if not payload.get("lexical_profile_id"):
            return None
        return LexicalData(
            profile_id=payload["lexical_profile_id"],
            term_frequencies=dict(payload.get("term_frequencies") or {}),
            document_length=int(payload.get("document_length") or 0),
        )

    def _hit_from_point(self, point: rest.Record) -> MemoryHit:
        vector = list(point.vector) if point.vector is not None else []
        payload = dict(point.payload or {})
        return MemoryHit(
            record=self._record_from_point(payload, vector),
            lexical=self._lexical_from_payload(payload),
        )

    def search_candidates(
        self, *, scope: str, embedding_model: str, limit: int | None = None
    ) -> list[MemoryHit]:
        """返回同 scope、同模型、active 的全部候选，按创建时间稳定排序。"""
        self._ensure_collection()
        hits = self._scroll_candidates(scope, embedding_model)
        return hits if limit is None else hits[:limit]

    def get_by_memory_id(
        self, memory_id: str, *, scope: str | None = None
    ) -> MemoryHit | None:
        """按逻辑编号取单条（写入核对与使用计数使用）。"""
        self._ensure_collection()
        must: list[Any] = [
            rest.FieldCondition(key="memory_id", match=rest.MatchValue(value=memory_id))
        ]
        if scope is not None:
            must.append(rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope)))
        points, _ = self._client.scroll(
            collection_name=self._collection,
            scroll_filter=rest.Filter(must=must),
            limit=1,
            with_payload=True,
            with_vectors=True,
        )
        return self._hit_from_point(points[0]) if points else None

    def find_kept_memory(
        self, *, scope: str, run_id: str, summary_hash: str
    ) -> MemoryHit | None:
        """写入后取"实际保留或写入"的记忆：
        先按确定性点编号（同 run 更新）取；无则按跨研究同摘要指纹取（duplicate 场景）。
        """
        self._ensure_collection()
        hit = self._hit_from_point_or_none(deterministic_point_id(scope, run_id))
        if hit is not None:
            return hit
        points, _ = self._client.scroll(
            collection_name=self._collection,
            scroll_filter=rest.Filter(
                must=[
                    rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope)),
                    rest.FieldCondition(
                        key="summary_hash", match=rest.MatchValue(value=summary_hash)
                    ),
                ],
                must_not=[
                    rest.FieldCondition(
                        key="run_id", match=rest.MatchValue(value=run_id)
                    )
                ],
            ),
            limit=1,
            with_payload=True,
            with_vectors=True,
        )
        return self._hit_from_point(points[0]) if points else None

    def _hit_from_point_or_none(self, point_id: str) -> MemoryHit | None:
        point = self._get_point(point_id)
        return self._hit_from_point(point) if point is not None else None

    @dataclass
    class RecallSnapshot:
        """一次召回的读取段快照：稠密预候选 + 词项候选（同一状态）。"""

        dense: list[tuple[EpisodicMemoryRecord, float]]  # (record, 余弦得分)
        candidates: list[MemoryHit]

    def snapshot_for_recall(
        self,
        *,
        scope: str,
        embedding_model: str,
        query_vector: list[float],
        dense_limit: int = 50,
    ) -> "QdrantEpisodicStore.RecallSnapshot":
        """短读段：在同一把写入锁内取得稠密预候选与词项候选快照。"""
        self._ensure_collection()
        scope_filter = rest.Filter(
            must=[
                rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope)),
                rest.FieldCondition(key="status", match=rest.MatchValue(value="active")),
                rest.FieldCondition(
                    key="embedding_model", match=rest.MatchValue(value=embedding_model)
                ),
            ]
        )
        with _WRITE_LOCK:
            dense: list[tuple[EpisodicMemoryRecord, float]] = []
            if query_vector:
                # 嵌入失败（空向量）时跳过稠密查询，关键词路继续（降级语义）
                try:
                    response = self._client.query_points(
                        collection_name=self._collection,
                        query=query_vector,
                        query_filter=scope_filter,
                        limit=dense_limit,
                        with_payload=True,
                        with_vectors=True,
                    )
                    for point in response.points:
                        payload = dict(point.payload or {})
                        vector = list(point.vector) if point.vector is not None else []
                        if not vector:
                            continue
                        dense.append(
                            (self._record_from_point(payload, vector), float(point.score))
                        )
                except Exception as exc:
                    logger.warning("稠密预候选查询失败：%s", exc)
                    raise
            candidates = self._scroll_candidates(scope, embedding_model)
        return QdrantEpisodicStore.RecallSnapshot(dense=dense, candidates=candidates)

    def _scroll_candidates(
        self, scope: str, embedding_model: str
    ) -> list[MemoryHit]:
        hits: list[MemoryHit] = []
        offset = None
        while True:
            points, offset = self._client.scroll(
                collection_name=self._collection,
                scroll_filter=rest.Filter(
                    must=[
                        rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope)),
                        rest.FieldCondition(key="status", match=rest.MatchValue(value="active")),
                        rest.FieldCondition(
                            key="embedding_model",
                            match=rest.MatchValue(value=embedding_model),
                        ),
                    ]
                ),
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=True,
            )
            hits.extend(self._hit_from_point(point) for point in points)
            if offset is None:
                break
        hits.sort(
            key=lambda hit: (hit.record.created_at.isoformat(), hit.record.id)
        )
        return hits

    # ---------- 使用计数与删除 ----------

    def mark_used(self, ids: list[str]) -> None:
        """命中后更新最近使用时间与次数；以明确目标值幂等写入。"""
        if not ids:
            return
        self._ensure_collection()
        now = _to_iso(datetime.now(timezone.utc))
        with _WRITE_LOCK:
            for memory_id in dict.fromkeys(ids):
                points, _ = self._client.scroll(
                    collection_name=self._collection,
                    scroll_filter=rest.Filter(
                        must=[
                            rest.FieldCondition(
                                key="memory_id", match=rest.MatchValue(value=memory_id)
                            )
                        ]
                    ),
                    limit=1,
                    with_payload=True,
                    with_vectors=False,
                )
                if not points:
                    continue
                point = points[0]
                payload = dict(point.payload or {})
                payload["last_used_at"] = now
                payload["use_count"] = int(payload.get("use_count", 0)) + 1
                self._client.set_payload(
                    collection_name=self._collection,
                    payload=payload,
                    points=[point.id],
                    wait=True,
                )

    def count(self, *, scope: str) -> int:
        self._ensure_collection()
        result = self._client.count(
            collection_name=self._collection,
            count_filter=rest.Filter(
                must=[rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope))]
            ),
            exact=True,
        )
        return int(result.count)

    def delete_scope(self, scope: str) -> int:
        """删除指定 scope 的全部记忆，返回删除条数。"""
        self._ensure_collection()
        with _WRITE_LOCK:
            total = self.count(scope=scope)
            if total:
                self._client.delete(
                    collection_name=self._collection,
                    points_selector=rest.FilterSelector(
                        filter=rest.Filter(
                            must=[
                                rest.FieldCondition(
                                    key="scope", match=rest.MatchValue(value=scope)
                                )
                            ]
                        )
                    ),
                    wait=True,
                )
            return total

# CI 第三层触发验证：无功能改动的注释行（验证后删除该分支）
