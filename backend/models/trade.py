"""
SQLAlchemy ORM models + Pydantic schemas for trades, signals, and performance.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import (
    Column, DateTime, Float, Index, Integer, String, Boolean, Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.core.config import settings


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class AssetClass(str, Enum):
    FOREX = "forex"
    CRYPTO = "crypto"
    EQUITY = "equity"


class TradeDirection(str, Enum):
    LONG = "long"
    SHORT = "short"


class TradeStatus(str, Enum):
    PENDING = "pending"
    OPEN = "open"
    CLOSED_TP = "closed_tp"
    CLOSED_SL = "closed_sl"
    CLOSED_MANUAL = "closed_manual"
    CANCELLED = "cancelled"


class SignalType(str, Enum):
    POTENTIAL = "potential"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


# ---------------------------------------------------------------------------
# ORM Models
# ---------------------------------------------------------------------------

class Trade(Base):
    __tablename__ = "trades"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    closed_at = Column(DateTime, nullable=True)

    symbol = Column(String(20), nullable=False, index=True)
    asset_class = Column(String(10), nullable=False)
    direction = Column(String(5), nullable=False)
    status = Column(String(20), nullable=False, default=TradeStatus.PENDING)

    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    position_size = Column(Float, nullable=False)  # units / lots / contracts

    risk_amount = Column(Float, nullable=True)      # $ risked
    risk_pct = Column(Float, nullable=True)         # % of balance risked
    rr_ratio = Column(Float, nullable=True)

    exit_price = Column(Float, nullable=True)
    pnl = Column(Float, nullable=True)
    pnl_pct = Column(Float, nullable=True)

    strategy = Column(String(50), nullable=True)    # e.g. "SMC_OB", "ICT_FVG"
    timeframe = Column(String(10), nullable=True)
    notes = Column(Text, nullable=True)

    broker_order_id = Column(String(100), nullable=True)
    is_dry_run = Column(Boolean, default=True)

    __table_args__ = (
        Index("ix_trades_symbol_status", "symbol", "status"),
        Index("ix_trades_created_at", "created_at"),
    )


class Signal(Base):
    __tablename__ = "signals"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    symbol = Column(String(20), nullable=False)
    asset_class = Column(String(10), nullable=False)
    direction = Column(String(5), nullable=False)
    signal_type = Column(String(15), nullable=False)

    entry_price = Column(Float, nullable=True)
    suggested_sl = Column(Float, nullable=True)
    suggested_tp = Column(Float, nullable=True)

    strategy = Column(String(50), nullable=True)
    timeframe = Column(String(10), nullable=True)
    confidence = Column(Float, nullable=True)   # 0-1

    smc_score = Column(Float, nullable=True)
    ict_score = Column(Float, nullable=True)
    indicator_score = Column(Float, nullable=True)

    notes = Column(Text, nullable=True)
    acted_on = Column(Boolean, default=False)
    trade_id = Column(String, nullable=True)


class DailyPerformance(Base):
    __tablename__ = "daily_performance"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(10), nullable=False, unique=True)   # YYYY-MM-DD

    starting_balance = Column(Float, nullable=False)
    ending_balance = Column(Float, nullable=False)
    pnl = Column(Float, nullable=False)
    pnl_pct = Column(Float, nullable=False)

    trades_total = Column(Integer, default=0)
    trades_won = Column(Integer, default=0)
    trades_lost = Column(Integer, default=0)
    win_rate = Column(Float, nullable=True)
    avg_rr = Column(Float, nullable=True)
    max_drawdown_pct = Column(Float, nullable=True)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

engine = create_engine(
    settings.db_url,
    connect_args={"check_same_thread": False} if "sqlite" in settings.db_url else {},
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
