"""In-memory per-IP rate limiting, daily quota caps, IP extraction, and demo key validation."""

import hmac
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from video_ad_director.models import Language

LimitReason = Literal["ip_rate_limit", "daily_text_cap", "daily_render_cap"]

DEFAULT_RATE_LIMIT_PER_MINUTE = 10
DEFAULT_DAILY_TEXT_CAP = 200
DEFAULT_DAILY_RENDER_CAP = 10
IP_WINDOW_SECONDS = 60

LIMIT_MESSAGES: dict[LimitReason, dict[Language, str]] = {
    "ip_rate_limit": {
        "en": "Too many requests from your IP address. Please wait a minute and try again.",
        "pt": "Muitas requisicoes do seu endereco IP. Aguarde um minuto e tente novamente.",
    },
    "daily_text_cap": {
        "en": "Daily storyboard generation limit reached. Please try again tomorrow (UTC).",
        "pt": "Limite diario de geracao de roteiros atingido. Tente novamente amanha (UTC).",
    },
    "daily_render_cap": {
        "en": "Daily live video render limit reached. Please try again tomorrow (UTC).",
        "pt": "Limite diario de renderizacao de video atingido. Tente novamente amanha (UTC).",
    },
}


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def _ensure_utc(value: datetime) -> datetime:
    """Normalize a datetime instance to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class RateLimiter:
    """Per-IP sliding window and daily UTC quota limiter for text and render endpoints.

    In-memory counters provide partial per-instance protection under Cloud Run
    ``min-instances=0`` scaling and are complemented by prepaid provider hard caps.
    """

    def __init__(
        self,
        rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE,
        daily_text_cap: int = DEFAULT_DAILY_TEXT_CAP,
        daily_render_cap: int = DEFAULT_DAILY_RENDER_CAP,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Initialize quota thresholds, UTC clock provider, and in-memory counters."""
        self._rate_limit_per_minute = rate_limit_per_minute
        self._daily_text_cap = daily_text_cap
        self._daily_render_cap = daily_render_cap
        self._clock = clock or _utc_now
        self._current_date: date = _ensure_utc(self._clock()).date()
        self.daily_text_count: int = 0
        self.daily_render_count: int = 0
        self._ip_history: dict[str, list[datetime]] = {}

    def _rollover_if_new_day(self, now: datetime) -> None:
        """Reset daily counters and IP history when the UTC calendar date changes."""
        utc_date = _ensure_utc(now).date()
        if utc_date == self._current_date:
            return
        self._current_date = utc_date
        self.daily_text_count = 0
        self.daily_render_count = 0
        self._ip_history.clear()

    def _check_ip_window(
        self, client_ip: str, now: datetime, lang: Language
    ) -> tuple[bool, LimitReason | None, str | None, list[datetime]]:
        """Prune expired timestamps and verify the 60-second per-IP sliding window."""
        utc_now = _ensure_utc(now)
        cutoff = utc_now - timedelta(seconds=IP_WINDOW_SECONDS)
        recent = [ts for ts in self._ip_history.get(client_ip, []) if ts > cutoff]
        if len(recent) >= self._rate_limit_per_minute:
            self._ip_history[client_ip] = recent
            return (False, "ip_rate_limit", LIMIT_MESSAGES["ip_rate_limit"][lang], recent)
        return (True, None, None, recent)

    def _check_and_record(
        self, client_ip: str, lang: Language, *, is_render: bool
    ) -> tuple[bool, LimitReason | None, str | None]:
        """Validate IP window and daily cap, recording usage only when permitted."""
        now = _ensure_utc(self._clock())
        self._rollover_if_new_day(now)
        is_allowed, reason, message, recent = self._check_ip_window(client_ip, now, lang)
        if not is_allowed:
            return (False, reason, message)
        if is_render:
            if self.daily_render_count >= self._daily_render_cap:
                return (False, "daily_render_cap", LIMIT_MESSAGES["daily_render_cap"][lang])
            self.daily_render_count += 1
        else:
            if self.daily_text_count >= self._daily_text_cap:
                return (False, "daily_text_cap", LIMIT_MESSAGES["daily_text_cap"][lang])
            self.daily_text_count += 1
        recent.append(now)
        self._ip_history[client_ip] = recent
        return (True, None, None)

    def check_and_record_text(
        self, client_ip: str, lang: Language = "en"
    ) -> tuple[bool, LimitReason | None, str | None]:
        """Check IP and daily text quotas, recording one text request when allowed."""
        return self._check_and_record(client_ip, lang, is_render=False)

    def check_and_record_render(
        self, client_ip: str, lang: Language = "en"
    ) -> tuple[bool, LimitReason | None, str | None]:
        """Check IP and daily render quotas, recording one render request when allowed."""
        return self._check_and_record(client_ip, lang, is_render=True)

    def get_snapshot(self) -> dict[str, int]:
        """Return current rate-limit configuration and daily quota usage counts."""
        self._rollover_if_new_day(_ensure_utc(self._clock()))
        return {
            "rate_limit_per_minute": self._rate_limit_per_minute,
            "daily_text_used": self.daily_text_count,
            "daily_text_cap": self._daily_text_cap,
            "daily_render_used": self.daily_render_count,
            "daily_render_cap": self._daily_render_cap,
        }


def extract_client_ip(x_forwarded_for: str | None, fallback_host: str | None) -> str:
    """Return the right-most non-empty X-Forwarded-For hop or fallback host."""
    if x_forwarded_for:
        hops = [hop.strip() for hop in x_forwarded_for.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    cleaned_fallback = (fallback_host or "").strip()
    return cleaned_fallback or "unknown"


def is_valid_demo_key(provided_key: str | None, expected_token: str) -> bool:
    """Validate a presenter demo token in constant time after stripping whitespace."""
    if provided_key is None:
        return False
    cleaned_provided = provided_key.strip()
    cleaned_expected = expected_token.strip()
    if not cleaned_provided or not cleaned_expected:
        return False
    return hmac.compare_digest(cleaned_provided, cleaned_expected)
