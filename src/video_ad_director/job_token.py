"""Stateless HMAC-SHA256 signed render job tokens with fal.ai URL allowlist validation."""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel as PydanticBaseModel
from pydantic import ConfigDict, ValidationError

from video_ad_director.exceptions import JobTokenError

FAL_QUEUE_ALLOWED_PREFIX = "https://queue.fal.run/"
JOB_TOKEN_TTL_SECONDS = 1800
_VALID_SCENE_NUMBERS: tuple[int, ...] = (1, 2, 3)


@dataclass(frozen=True)
class SignedSceneJob:
    """Verified fal.ai queue endpoints bound to a single scene number."""

    scene_number: Literal[1, 2, 3]
    status_url: str
    response_url: str


class _TokenScenePayload(PydanticBaseModel):
    """Serialized per-scene entry inside a signed job token."""

    model_config = ConfigDict(extra="forbid")
    scene_number: Literal[1, 2, 3]
    status_url: str
    response_url: str


class _TokenPayload(PydanticBaseModel):
    """Serialized payload encoded in a stateless render job token."""

    model_config = ConfigDict(extra="forbid")
    scenes: list[_TokenScenePayload]
    exp: int


def is_allowed_fal_queue_url(url: str) -> bool:
    """Return True when url is a safe canonical fal.run queue endpoint."""
    if not url.startswith(FAL_QUEUE_ALLOWED_PREFIX) or "@" in url:
        return False
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.netloc == "queue.fal.run" and ".." not in parsed.path


def _sign_b64_payload(payload_b64: str, secret: str) -> str:
    """Compute urlsafe unpadded HMAC-SHA256 signature for an encoded payload."""
    digest = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _validate_scene_job(scene: SignedSceneJob) -> None:
    """Ensure scene number and queue URLs satisfy allowlist constraints."""
    if scene.scene_number not in _VALID_SCENE_NUMBERS:
        raise JobTokenError(f"Unsupported scene_number in job token: {scene.scene_number}")
    if not is_allowed_fal_queue_url(scene.status_url):
        raise JobTokenError("Disallowed fal.ai status_url in job token")
    if not is_allowed_fal_queue_url(scene.response_url):
        raise JobTokenError("Disallowed fal.ai response_url in job token")


def create_job_token(
    scenes: list[SignedSceneJob],
    secret: str,
    *,
    now_epoch: int | None = None,
    ttl_seconds: int = JOB_TOKEN_TTL_SECONDS,
) -> str:
    """Create an HMAC-SHA256 signed token wrapping scene polling URLs."""
    if not secret.strip():
        raise JobTokenError("Job token signing secret must not be empty")
    if not scenes:
        raise JobTokenError("At least one scene job is required to create a job token")
    if ttl_seconds <= 0:
        raise JobTokenError("ttl_seconds must be positive")
    for scene in scenes:
        _validate_scene_job(scene)

    current_epoch = int(time.time()) if now_epoch is None else now_epoch
    serialized_scenes = [
        {"scene_number": s.scene_number, "status_url": s.status_url, "response_url": s.response_url}
        for s in scenes
    ]
    payload = {"scenes": serialized_scenes, "exp": current_epoch + ttl_seconds}
    raw_json = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw_json).rstrip(b"=").decode("ascii")
    return f"{payload_b64}.{_sign_b64_payload(payload_b64, secret)}"


def verify_job_token(
    token: str,
    secret: str,
    *,
    now_epoch: int | None = None,
) -> list[SignedSceneJob]:
    """Verify token signature, expiry, and fal.ai URL allowlist constraints."""
    if not secret.strip():
        raise JobTokenError("Job token signing secret must not be empty")
    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise JobTokenError("Malformed job token format")
    payload_b64, sig_b64 = parts
    if not hmac.compare_digest(sig_b64, _sign_b64_payload(payload_b64, secret)):
        raise JobTokenError("Invalid job token signature")

    padded = payload_b64 + ("=" * (-len(payload_b64) % 4))
    try:
        raw_bytes = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
        parsed = _TokenPayload.model_validate_json(raw_bytes)
    except (ValueError, ValidationError) as exc:
        raise JobTokenError("Invalid job token payload") from exc

    current_epoch = int(time.time()) if now_epoch is None else now_epoch
    if parsed.exp < current_epoch:
        raise JobTokenError("Job token has expired")
    if not parsed.scenes:
        raise JobTokenError("Job token contains no scenes")

    verified = [
        SignedSceneJob(item.scene_number, item.status_url, item.response_url)
        for item in parsed.scenes
    ]
    for scene in verified:
        _validate_scene_job(scene)
    return verified
