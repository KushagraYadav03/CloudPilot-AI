
from sqlalchemy import Column, Integer, String, DateTime
from datetime import datetime

from app.core.database import Base


class Incident(Base):

    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, index=True)

    incident_type = Column(String(100), nullable=False)

    severity = Column(String(50), nullable=False)

    message = Column(String(500), nullable=False)

    status = Column(String(50), default="OPEN")

    created_at = Column(
        DateTime,
        default=datetime.utcnow
    )
