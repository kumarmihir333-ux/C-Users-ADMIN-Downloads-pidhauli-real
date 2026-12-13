CREATE TABLE IF NOT EXISTS custom_research_fields (
    sample_id TEXT PRIMARY KEY,
    boundary_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crop_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    crop_type TEXT NOT NULL CHECK (crop_type IN ('wheat', 'maize', 'rice', 'potato', 'lentil', 'mustard', 'other')),
    crop_year INTEGER NOT NULL CHECK (crop_year BETWEEN 2016 AND 2026),
    sowing_month INTEGER CHECK (sowing_month BETWEEN 1 AND 12),
    harvest_month INTEGER CHECK (harvest_month BETWEEN 1 AND 12),
    yield_quintal_per_hectare REAL CHECK (yield_quintal_per_hectare BETWEEN 0 AND 200),
    irrigation TEXT NOT NULL CHECK (irrigation IN ('yes', 'no', 'unknown')),
    evidence_type TEXT NOT NULL CHECK (evidence_type IN ('farmer_report', 'field_visit', 'official_record', 'other')),
    note TEXT NOT NULL DEFAULT '',
    contact_phone TEXT,
    submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_crop_observations_cell_year
    ON crop_observations(sample_id, crop_year);

CREATE TABLE IF NOT EXISTS satellite_analysis_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- A farmer's field is a new geometry. Link it to existing research cells so
-- their historical observations remain a single, deduplicated source of truth.
CREATE TABLE IF NOT EXISTS custom_field_grid_cells (
    field_id TEXT NOT NULL,
    grid_sample_id TEXT NOT NULL,
    overlap_area_sqm REAL NOT NULL,
    field_overlap_pct REAL NOT NULL,
    linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (field_id, grid_sample_id),
    FOREIGN KEY (field_id) REFERENCES custom_research_fields(sample_id) ON DELETE CASCADE,
    FOREIGN KEY (grid_sample_id) REFERENCES satellite_sample_fields(sample_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_custom_field_grid_cells_grid
    ON custom_field_grid_cells(grid_sample_id);

CREATE INDEX IF NOT EXISTS idx_satellite_analysis_history_field
    ON satellite_analysis_history(sample_id, id DESC);
