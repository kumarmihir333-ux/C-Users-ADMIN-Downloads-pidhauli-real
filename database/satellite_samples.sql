CREATE TABLE IF NOT EXISTS satellite_sample_fields (
    sample_id TEXT PRIMARY KEY,
    district TEXT NOT NULL CHECK (district IN ('Begusarai', 'Patna')),
    crop_label TEXT NOT NULL CHECK (crop_label IN ('maize', 'potato', 'other', 'unknown')),
    boundary_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS satellite_sample_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    item_id TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    cloud_cover_pct REAL,
    mean_ndvi REAL NOT NULL,
    median_ndvi REAL NOT NULL,
    green_pixels_pct REAL NOT NULL,
    valid_pixels INTEGER NOT NULL,
    field_pixels INTEGER NOT NULL,
    coverage_pct REAL NOT NULL,
    quality TEXT NOT NULL,
    collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (sample_id, item_id),
    FOREIGN KEY (sample_id) REFERENCES satellite_sample_fields(sample_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_satellite_sample_observations_date
    ON satellite_sample_observations(acquired_at);
