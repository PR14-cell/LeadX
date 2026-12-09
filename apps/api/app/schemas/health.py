from typing import Literal

from pydantic import BaseModel, ConfigDict


class APIInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    status: Literal["ok"]


class ApplicationHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    service: str
    version: str


class DependencyHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "unavailable"]
    dependency: Literal["database", "redis"]