CREATE TABLE IF NOT EXISTS satellite_field_crop_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    boundary_hash TEXT NOT NULL,
    collection TEXT NOT NULL DEFAULT 'sentinel-2-l2a',
    item_id TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    cloud_cover_pct REAL,
    valid_pixels INTEGER NOT NULL,
    field_pixels INTEGER NOT NULL,
    coverage_pct REAL NOT NULL,
    quality TEXT NOT NULL CHECK (quality IN ('good', 'partial', 'low')),
    band_statistics_json TEXT NOT NULL,
    collected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (sample_id, boundary_hash, item_id),
    FOREIGN KEY (sample_id) REFERENCES custom_research_fields(sample_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_satellite_field_crop_observations_date
    ON satellite_field_crop_observations(sample_id, acquired_at);

CREATE TABLE IF NOT EXISTS satellite_field_crop_data_jobs (
    job_id TEXT PRIMARY KEY,
    sample_id TEXT NOT NULL,
    boundary_hash TEXT NOT NULL,
    boundary_json TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
    scenes_found INTEGER NOT NULL DEFAULT 0,
    scenes_processed INTEGER NOT NULL DEFAULT 0,
    scenes_saved INTEGER NOT NULL DEFAULT 0,
    scenes_skipped INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (sample_id) REFERENCES custom_research_fields(sample_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_satellite_field_crop_data_jobs_queue
    ON satellite_field_crop_data_jobs(status, requested_at);
CREATE INDEX IF NOT EXISTS idx_satellite_field_crop_data_jobs_field
    ON satellite_field_crop_data_jobs(sample_id, requested_at DESC);
