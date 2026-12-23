from typing import Any, Literal

from pydantic import BaseModel, Field


class OpenWorkspaceRequest(BaseModel):
    from_queue: bool = False
    path: str = ""
    paths: list[str] | None = None


class TagOpModel(BaseModel):
    op: Literal["set", "remove", "rename"]
    key: str
    values: list[str] | None = Field(default=None, description="for 'set'; empty removes the tag")
    new_key: str | None = Field(default=None, description="for 'rename'")


class EditTagsRequest(BaseModel):
    expected_tags: dict[str, list[str]] | None = None
    track_ids: list[int] = Field(min_length=1)
    ops: list[TagOpModel] = Field(min_length=1)
    label: Any = None  # a message {code, params} (or a plain text)


class RestoreRequest(BaseModel):
    track_ids: list[int] | None = None
    album_id: int | None = None


class IntlImportRequest(BaseModel):
    workspace_id: int = Field(gt=0)
    action: Literal["restore", "keep"]
    token: str | None = Field(default=None, min_length=64, max_length=64)


class ManualComparisonRequest(BaseModel):
    workspace_id: int = Field(gt=0)
    album_ids: list[int] = Field(min_length=2)


class VersionReviewRequest(BaseModel):
    manual_ids: list[int] | None = None
    workspace_id: int = Field(gt=0)
    action: Literal["choose", "distinct", "restore"]
    token: str | None = Field(default=None, min_length=64, max_length=64)
    album_id: int | None = Field(default=None, gt=0)


class TimelineMoveRequest(BaseModel):
    workspace_id: int = Field(gt=0)
    cursor: int = Field(ge=0)
    head_revision: str = Field(min_length=1, max_length=128)
    target: int = Field(ge=0)


class RemoveAlbumsRequest(BaseModel):
    workspace_id: int = Field(gt=0)
    album_ids: list[int] = Field(min_length=1)
    token: str | None = Field(default=None, min_length=1, max_length=64)
