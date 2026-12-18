"""Feature (ROI) storage model."""

from sqlalchemy import JSON, Column, Float, String, Text

from semente.database.session import Base


class FeatureRecord(Base):
    """One row per stored feature; geometry is GeoJSON in EPSG:4326, attributes are validated JSON."""
    __tablename__ = "features"

    id = Column(String(64), primary_key=True)
    type = Column(String(64), index=True, nullable=False)
    owner_id = Column(String(255), index=True, nullable=True)
    name = Column(Text, nullable=True)
    geometry = Column(JSON, nullable=False)
    attributes = Column(JSON, nullable=False)
    source = Column(String(255), nullable=True)
    source_id = Column(Text, nullable=True)
    area_ha = Column(Float, nullable=True)
    created_at = Column(Text, nullable=False)
    updated_at = Column(Text, nullable=False)
