from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_REVISION = 2**63 - 1


class BaseEvent(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    event_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    revision: int = Field(gt=0, le=MAX_REVISION)


class UpsertEvent(BaseEvent):
    operation: Literal["upsert"]
    supplier: str
    visibility: Literal["finance", "operations"]
    excerpt: str


class WithdrawEvent(BaseEvent):
    operation: Literal["withdraw"]


DocumentEvent = Annotated[
    UpsertEvent | WithdrawEvent,
    Field(discriminator="operation"),
]


class EventResponse(BaseModel):
    status: Literal[
        "applied",
        "stale",
        "retry",
        "duplicate_revision",
    ]
