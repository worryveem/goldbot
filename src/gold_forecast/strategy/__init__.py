"""Strategy engines of the signal bot (ENG-10, DEC-AGENT-001 Q-008).

Sub-packages follow the dependency direction of ENG-13: ``swing`` (Context 03) -> ``dow``
(Context 04) -> ``trendline`` -> ``levels`` / ``entry`` -> ``risk``. ``swing``, ``dow``,
``trendline`` (Context 05) and ``entry`` (Context 06) exist so far. Every engine is a pure
function of closed candles + configuration (ENG-12): no MetaTrader 5 access, no Telegram,
no order functions (ARCH-001...008).
"""
