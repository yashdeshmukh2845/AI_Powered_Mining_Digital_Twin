import datetime
from sqlalchemy import Column, String, Float, Integer, DateTime, Date, Text, ForeignKey, Boolean
from sqlalchemy.orm import relationship
from backend.app.database.db import Base

class Mine(Base):
    __tablename__ = "mines"
    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    code = Column(String, unique=True, index=True)
    location = Column(String)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    elevation = Column(Float, default=300.0)
    operational_status = Column(String, default="Active")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class MineBoundary(Base):
    __tablename__ = "mine_boundaries"
    id = Column(Integer, primary_key=True, autoincrement=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    boundary_geojson = Column(Text, nullable=False)
    crs = Column(String, default="EPSG:4326")

class GeologicalUnit(Base):
    __tablename__ = "geological_units"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    name = Column(String, nullable=False)
    code = Column(String, index=True)
    description = Column(Text)
    rock_type = Column(String)
    color = Column(String, default="#8B5CF6")

class Borehole(Base):
    __tablename__ = "boreholes"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    borehole_id = Column(String, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    elevation = Column(Float, nullable=False)
    total_depth = Column(Float, nullable=False)
    x_coord = Column(Float, nullable=True)
    y_coord = Column(Float, nullable=True)
    crs = Column(String, default="UTM")
    commodity = Column(String, default="Nickel Laterite")
    is_synthetic = Column(Boolean, default=False)
    provenance_source = Column(String, default="orebit-datasets")
    start_date = Column(String)
    end_date = Column(String)

class BoreholeInterval(Base):
    __tablename__ = "borehole_intervals"
    id = Column(String, primary_key=True, index=True)
    borehole_id = Column(String, ForeignKey("boreholes.id"), index=True)
    from_depth = Column(Float, nullable=False)
    to_depth = Column(Float, nullable=False)
    lithology = Column(String)
    mn_grade = Column(Float, default=0.0)
    primary_grade = Column(Float, default=0.0)
    primary_commodity = Column(String, default="Ni")
    secondary_grade = Column(Float, default=0.0)
    secondary_commodity = Column(String, default="Fe")

class AssaySample(Base):
    __tablename__ = "assay_samples"
    id = Column(String, primary_key=True, index=True)
    interval_id = Column(String, ForeignKey("borehole_intervals.id"), index=True)
    sample_id = Column(String, index=True)
    mn_grade = Column(Float, nullable=False, default=0.0)
    fe_grade = Column(Float, default=0.0)
    sio2_grade = Column(Float, default=0.0)
    primary_grade = Column(Float, default=0.0)
    primary_element = Column(String, default="Ni")
    specific_gravity = Column(Float, default=1.6)
    commodity = Column(String, default="Nickel Laterite")
    provenance_source = Column(String, default="orebit-datasets")
    sample_date = Column(String)
    assay_source = Column(String)

class OreBlock(Base):
    __tablename__ = "ore_blocks"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    block_code = Column(String, index=True)
    min_x = Column(Float, nullable=False)
    max_x = Column(Float, nullable=False)
    min_y = Column(Float, nullable=False)
    max_y = Column(Float, nullable=False)
    min_z = Column(Float, default=0.0)
    max_z = Column(Float, default=100.0)
    volume_m3 = Column(Float, nullable=False)
    bulk_density = Column(Float, default=3.4)
    tonnage = Column(Float, nullable=False)
    est_mn_grade = Column(Float, nullable=False)
    contained_mn_tonnes = Column(Float, nullable=False)
    category = Column(String, default="Indicated")
    is_synthetic = Column(Boolean, default=False)

class ProductionRecord(Base):
    __tablename__ = "production_records"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    date = Column(String, index=True)
    actual_production_tonnes = Column(Float, nullable=False)
    planned_target_tonnes = Column(Float, nullable=False)
    operating_hours = Column(Float, default=16.0)
    downtime_hours = Column(Float, default=0.0)
    equipment_availability_pct = Column(Float, default=90.0)
    rainfall_mm = Column(Float, default=0.0)
    blasting_delay_hours = Column(Float, default=0.0)
    shift = Column(String, nullable=True)
    equipment_id = Column(String, nullable=True)
    manpower = Column(Integer, nullable=True)
    energy_consumption_kwh = Column(Float, nullable=True)
    production_efficiency_pct = Column(Float, nullable=True)
    is_synthetic = Column(Boolean, default=False)
    provenance_source = Column(String, default="imported")

class ProductionTarget(Base):
    __tablename__ = "production_targets"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    period_start = Column(String)
    period_end = Column(String)
    target_tonnes = Column(Float, nullable=False)

class Equipment(Base):
    __tablename__ = "equipment"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    name = Column(String, nullable=False)
    equipment_type = Column(String, nullable=False) # Excavator, Haul Truck, Drill Rig, Crusher
    status = Column(String, default="Operational")
    capacity_tph = Column(Float, default=150.0)
    engine_hours = Column(Float, default=4500.0)
    hours_since_last_maintenance = Column(Float, default=120.0)
    past_failure_count_90d = Column(Integer, default=1)
    average_load_pct = Column(Float, default=82.0)
    health_score = Column(Float, default=90.0)
    failure_risk_24h = Column(Float, default=0.08)
    failure_risk_48h = Column(Float, default=0.14)
    failure_risk_72h = Column(Float, default=0.22)
    critical_component = Column(String, default="Hydraulic System")

class EquipmentDowntime(Base):
    __tablename__ = "equipment_downtime"
    id = Column(String, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.id"), index=True)
    start_time = Column(String)
    end_time = Column(String)
    downtime_hours = Column(Float, nullable=False)
    reason = Column(String)
    category = Column(String)
    failure_component = Column(String, default="Hydraulic Hose")
    engine_hours_at_failure = Column(Float, default=4200.0)
    hours_since_last_maintenance = Column(Float, default=240.0)
    ambient_temp = Column(Float, default=32.0)
    rainfall_3d_sum = Column(Float, default=15.0)


class BlastingEvent(Base):
    __tablename__ = "blasting_events"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    date = Column(String, index=True)
    blast_id = Column(String, index=True)
    location = Column(String)
    powder_factor = Column(Float, default=0.5)
    delay_hours = Column(Float, default=0.0)
    status = Column(String, default="Completed")

class EnvironmentalObservation(Base):
    __tablename__ = "environmental_observations"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    date = Column(String, index=True)
    rainfall_mm = Column(Float, default=0.0)
    soil_moisture = Column(Float, default=0.3)
    ndvi = Column(Float, default=0.5)
    land_surface_temp_c = Column(Float, default=32.0)
    sar_coherence = Column(Float, default=0.7)
    data_source = Column(String, default="public_real")


class WeatherObservation(Base):
    __tablename__ = "weather_observations"
    id = Column(String, primary_key=True, index=True)
    date = Column(String, index=True)
    station_latitude = Column(Float, default=21.195078)
    station_longitude = Column(Float, default=79.104780)
    elevation_m = Column(Float, default=293.0)
    temperature_mean_c = Column(Float, nullable=False)
    temperature_max_c = Column(Float, nullable=False)
    temperature_min_c = Column(Float, nullable=False)
    precipitation_sum_mm = Column(Float, nullable=False)
    provenance_source = Column(String, default="open-meteo-21.20N79.10E293m.csv")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class SatelliteImageRecord(Base):
    __tablename__ = "satellite_images"
    id = Column(String, primary_key=True, index=True)
    file_name = Column(String, nullable=False)
    relative_path = Column(String, nullable=False)
    class_label = Column(String, nullable=False)
    predicted_label = Column(String)
    confidence = Column(Float)
    width = Column(Integer, default=64)
    height = Column(Integer, default=64)
    source_dataset = Column(String, default="EuroSAT_RGB")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class DataProvenance(Base):
    __tablename__ = "data_provenance"
    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_key = Column(String, unique=True, index=True, nullable=False)
    file_name = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    dataset_type = Column(String, nullable=False) # 'production', 'weather', 'geology_orebit', 'satellite_eurosat'
    commodity = Column(String, nullable=False)
    units = Column(String, nullable=False)
    data_origin = Column(String, default="imported") # 'imported', 'synthetic', 'derived'
    total_rows = Column(Integer, default=0)
    accepted_rows = Column(Integer, default=0)
    rejected_rows = Column(Integer, default=0)
    validation_warnings = Column(Text, default="[]")
    date_range = Column(String)
    spatial_info = Column(String)
    is_synthetic = Column(Boolean, default=False)
    status = Column(String, default="Ready")
    imported_at = Column(DateTime, default=datetime.datetime.utcnow)

class DataImport(Base):
    __tablename__ = "data_imports"
    id = Column(Integer, primary_key=True, autoincrement=True)
    file_name = Column(String, nullable=False)
    dataset_type = Column(String, nullable=False)
    status = Column(String, default="Success")
    total_rows = Column(Integer, default=0)
    imported_rows = Column(Integer, default=0)
    rejected_rows = Column(Integer, default=0)
    error_log = Column(Text, default="[]")
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)

class ModelVersion(Base):
    __tablename__ = "model_versions"
    id = Column(String, primary_key=True, index=True)
    model_type = Column(String, nullable=False) # 'prospectivity' or 'production'
    version = Column(String, nullable=False)
    algorithm = Column(String, nullable=False)
    metrics_json = Column(Text, default="{}")
    feature_names_json = Column(Text, default="[]")
    file_path = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class ModelMetric(Base):
    __tablename__ = "model_metrics"
    id = Column(Integer, primary_key=True, autoincrement=True)
    model_version_id = Column(String, ForeignKey("model_versions.id"), index=True)
    metric_name = Column(String, nullable=False)
    metric_value = Column(Float, nullable=False)
    dataset_split = Column(String, default="test")

class Forecast(Base):
    __tablename__ = "forecasts"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, ForeignKey("mines.id"), index=True)
    date = Column(String, index=True)
    forecast_tonnes = Column(Float, nullable=False)
    target_tonnes = Column(Float, nullable=False)
    shortfall_tonnes = Column(Float, nullable=False)
    shortfall_pct = Column(Float, nullable=False)
    risk_level = Column(String, nullable=False)
    model_version_id = Column(String, ForeignKey("model_versions.id"))

class RiskAssessment(Base):
    __tablename__ = "risk_assessments"
    id = Column(String, primary_key=True, index=True)
    forecast_id = Column(String, ForeignKey("forecasts.id"), index=True)
    risk_level = Column(String, nullable=False)
    risk_score = Column(Float, nullable=False)
    primary_factors_json = Column(Text, default="[]")

class Recommendation(Base):
    __tablename__ = "recommendations"
    id = Column(String, primary_key=True, index=True)
    forecast_id = Column(String, ForeignKey("forecasts.id"), index=True)
    priority = Column(String, nullable=False) # 'High', 'Medium', 'Low'
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    rationale = Column(Text)
    affected_block_or_mine = Column(String)
    est_production_impact_tonnes = Column(Float, default=0.0)
    status = Column(String, default="Pending Review") # 'Pending Review', 'Approved', 'Rejected', 'Implemented'
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class RecommendationFeedback(Base):
    __tablename__ = "recommendation_feedback"
    id = Column(Integer, primary_key=True, autoincrement=True)
    recommendation_id = Column(String, ForeignKey("recommendations.id"), index=True)
    user_action = Column(String, nullable=False)
    comments = Column(Text)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)

class SimulationScenario(Base):
    __tablename__ = "simulation_scenarios"
    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text)
    parameters_json = Column(Text, nullable=False)
    results_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    action_type = Column(String, nullable=False)
    entity_type = Column(String, nullable=False)
    entity_id = Column(String)
    payload_json = Column(Text, default="{}")
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)


class MiningLog(Base):
    __tablename__ = "mining_log"
    log_id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, index=True, nullable=False)
    cell_id = Column(String, index=True, nullable=False)
    lon = Column(Float, nullable=False)
    lat = Column(Float, nullable=False)
    status = Column(String, default="planned", nullable=False)  # planned | mined | skipped
    predicted_score = Column(Float, nullable=False)
    predicted_mn_pct = Column(Float, nullable=True)
    p10 = Column(Float, nullable=True)
    p90 = Column(Float, nullable=True)
    actual_mn_pct = Column(Float, nullable=True)
    tonnes_extracted = Column(Float, nullable=True)
    mined_date = Column(String, nullable=True)
    operator = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    data_source = Column(String, default="synthetic", nullable=False)
    model_version = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class UploadedAssay(Base):
    __tablename__ = "uploaded_assays"
    id = Column(String, primary_key=True, index=True)
    mine_id = Column(String, index=True, nullable=False)
    name = Column(String, nullable=True)
    sample_type = Column(String, default="assay")  # assay | occurrence | mine
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    mn_pct = Column(Float, nullable=True)
    fe_pct = Column(Float, nullable=True)
    sio2_pct = Column(Float, nullable=True)
    depth = Column(Float, default=15.0)
    data_source = Column(String, default="uploaded", nullable=False)
    verified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
