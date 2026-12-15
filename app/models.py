from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Boolean, Index
from sqlalchemy.orm import relationship
from app.database import Base


class URLItem(Base):
    __tablename__ = "urls"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    short_code = Column(String(32), unique=True, index=True, nullable=True)
    long_url = Column(String(2048), nullable=False)
    normalized_url = Column(String(2048), index=True, nullable=False)
    is_custom_alias = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=True)
    click_count = Column(Integer, default=0)
    bot_click_count = Column(Integer, default=0)

    clicks = relationship("ClickEvent", back_populates="url_item", cascade="all, delete-orphan")


class ClickEvent(Base):
    __tablename__ = "click_events"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    url_id = Column(Integer, ForeignKey("urls.id", ondelete="CASCADE"), nullable=False, index=True)
    short_code = Column(String(32), nullable=False)
    clicked_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Privacy-safe daily SHA-256 hash of (UTC_DATE + IP + User-Agent + Salt) — raw IPs are NEVER persisted
    visitor_hash = Column(String(64), nullable=False, index=True)

    device_type = Column(String(32), default="Desktop")
    os_name = Column(String(64), default="Unknown")
    browser = Column(String(64), default="Unknown")
    referrer_domain = Column(String(255), default="Direct")
    country = Column(String(64), default="Unknown")
    is_bot = Column(Boolean, default=False)

    url_item = relationship("URLItem", back_populates="clicks")

    __table_args__ = (
        Index("idx_shortcode_clicked_at", "short_code", "clicked_at"),
        Index("idx_url_id_clicked_at", "url_id", "clicked_at"),
    )
