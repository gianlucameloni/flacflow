"""Private, installation-local credentials. Subsonic token auth requires the original secret."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, StringConstraints


class DeviceOptions(BaseModel):
    # Missing in pre-profile device files. Keep those credentials in shared mode.
    folder_ids: list[Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]] | None = Field(default=None, min_length=1)
    profile_id: int | None = Field(default=None, strict=True, ge=1, le=2**53 - 1)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    format: Literal["", "MP3", "FLAC"] = ""


class Device(DeviceOptions):
    username: str
    password: SecretStr

    def accepts(self, params: dict[str, str]) -> bool:
        salt = params.get("s", "")
        if len(salt) < 6 or "p" in params:
            return False
        # The digest is specified by the wire protocol. Always use TLS outside loopback.
        token = hashlib.md5((self.password.get_secret_value() + salt).encode(), usedforsecurity=False)
        return hmac.compare_digest(token.hexdigest().encode(), params.get("t", "").lower().encode())


class State(BaseModel):
    enabled: bool = False
    devices: list[Device] = Field(default_factory=list)

    def public(self) -> dict:
        return self.model_dump(exclude_none=True, exclude={"devices": {"__all__": {"password"}}})

    def find(self, username: str) -> Device | None:
        return next((d for d in self.devices if d.username == username), None)

    def issue(self, options: DeviceOptions) -> Device:
        device = Device(**options.model_dump(), username="ff-" + secrets.token_hex(8),
                        password=SecretStr(secrets.token_hex(20)))
        self.devices.append(device)
        return device


class Devices:
    def __init__(self, config: Path):
        self.path = config / "subsonic-devices.json"
        self.lock = Lock()

    def read(self) -> State:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return State()
        return State.model_validate_json(raw)

    def save(self, state: State) -> None:
        # Atomic replace. Readers see either the old or the complete new state.
        data = state.public()
        for row, device in zip(data["devices"], state.devices, strict=True):
            row["password"] = device.password.get_secret_value()
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(json.dumps(data).encode())
                tmp.close()
                os.replace(path, self.path)
            finally:
                path.unlink(missing_ok=True)
