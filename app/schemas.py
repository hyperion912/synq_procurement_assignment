from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from pydantic import field_validator


MAX_REVISION = 2**63 - 1


class BaseEvent(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    event_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    revision: int = Field(gt=0, le=MAX_REVISION)

    @field_validator("*")
    @classmethod
    def validate_database_strings(cls, value):
        if isinstance(value, str):
            if "\x00" in value:
                raise ValueError("Invalid string value")

            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("Invalid string encoding") from None

        return value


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


class AnswerRequest(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    supplier: str
    question: str

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        if value.strip().casefold() != "what are the payment terms?":
            raise ValueError("Unsupported question")

        return value


class Citation(BaseModel):
    document_id: str
    revision: int
    line: str


class AnsweredResponse(BaseModel):
    status: Literal["answered"] = "answered"
    net_days: int = Field(gt=0)
    citations: list[Citation]


class InsufficientEvidenceResponse(BaseModel):
    status: Literal["insufficient_evidence"] = "insufficient_evidence"
    citations: list[Citation] = Field(default_factory=list)


class ConflictingEvidenceResponse(BaseModel):
    status: Literal["conflicting_evidence"] = "conflicting_evidence"
    citations: list[Citation]


AnswerResponse = Annotated[
    AnsweredResponse | InsufficientEvidenceResponse | ConflictingEvidenceResponse,
    Field(discriminator="status"),
]
