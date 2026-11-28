"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class BatchReviewPayload(BaseModel):
    """批量审核抄表请求：同一 batch_id 重发时按批内回执幂等。"""
    batch_id: str
    entry_ids: list[int] = Field(default_factory=list)


class BatchReviewResult(BaseModel):
    """批量审核结果：逐笔回执，受理/拒绝/重复互不影响。"""
    ok: bool
    message: str
    batch_id: str
    receipts: list[dict[str, Any]] = Field(default_factory=list)


class CorrectPayload(BaseModel):
    """抄表详情页改值续办：沿原批项修正读数后重新审核。"""
    values: dict[str, Any] = Field(default_factory=dict)
    batch_id: str | None = None
