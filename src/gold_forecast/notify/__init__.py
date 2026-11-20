"""Telegram Notification Engine V1.1 (Context 09): READY signal -> Telegram message.

Rules: TG-01...TG-06, TG-08...TG-10 and TG-11...TG-17 (owner decision DEC-TG-001: at-least-once
delivery within a deadline counted from ``processed_at`` - ``null`` sends nothing; Bot API
``sendMessage`` over HTTPS with the standard library to a configured chat allowlist; extra
lines signal ID / UTC touch time / disclaimer; prices with the tick-size decimals and the Entry
band widened outward; leverage floored to an integer, R:R net floored to 2 decimals; data-source
prices unconverted; 3 attempts with 5 s x 2^n backoff honouring ``retry_after``).

Layers: ``eligibility`` (only deliverable ``READY`` decisions within the deadline) ->
``formatter`` (pure plain text, nothing recomputed) -> ``service`` (claim, send, record) ->
``transport`` (injectable; ``BotApiTransport`` for the real API) + ``store`` (JSON snapshot +
JSONL log). Outbound only: no command reception, no order, no broker or exchange account
(ARCH-001...008, TG-01, TG-06, ENG-56). Importing or building anything here sends nothing.
"""

from gold_forecast.notify.eligibility import Eligibility, IneligibleReason, assess_eligibility
from gold_forecast.notify.formatter import (
    DISCLAIMER,
    MessageFormatError,
    format_leverage,
    format_price,
    format_rr,
    format_signal_message,
    price_decimals,
)
from gold_forecast.notify.models import (
    DeliveryRecord,
    DeliveryState,
    DeliveryStatus,
    SendOutcome,
    SendResult,
    delivery_id,
    destination_ref,
    redact,
)
from gold_forecast.notify.service import (
    DestinationResult,
    DispatchAction,
    NotificationOutcome,
    NotificationService,
    build_notification_service,
)
from gold_forecast.notify.settings import (
    ALGORITHM_ID,
    NOTIFICATION_TYPE,
    TelegramConfigError,
    TelegramCredentials,
    TelegramSettings,
    load_telegram_settings,
)
from gold_forecast.notify.store import DeliveryStore, DeliveryStoreError
from gold_forecast.notify.transport import BotApiTransport, TelegramTransport, classify_response

__all__ = [
    "ALGORITHM_ID",
    "DISCLAIMER",
    "NOTIFICATION_TYPE",
    "BotApiTransport",
    "DeliveryRecord",
    "DeliveryState",
    "DeliveryStatus",
    "DeliveryStore",
    "DeliveryStoreError",
    "DestinationResult",
    "DispatchAction",
    "Eligibility",
    "IneligibleReason",
    "MessageFormatError",
    "NotificationOutcome",
    "NotificationService",
    "SendOutcome",
    "SendResult",
    "TelegramConfigError",
    "TelegramCredentials",
    "TelegramSettings",
    "TelegramTransport",
    "assess_eligibility",
    "build_notification_service",
    "classify_response",
    "delivery_id",
    "destination_ref",
    "format_leverage",
    "format_price",
    "format_rr",
    "format_signal_message",
    "load_telegram_settings",
    "price_decimals",
    "redact",
]
