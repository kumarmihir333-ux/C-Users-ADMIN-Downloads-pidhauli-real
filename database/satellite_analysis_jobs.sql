CREATE TABLE IF NOT EXISTS satellite_analysis_jobs (
    job_id TEXT PRIMARY KEY,
    area_key TEXT NOT NULL,
    sample_id TEXT NOT NULL,
    boundary_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
    result_json TEXT,
    error_message TEXT,
    requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_satellite_analysis_jobs_area_status
    ON satellite_analysis_jobs(area_key, status, requested_at DESC);

CREATE INDEX IF NOT EXISTS idx_satellite_analysis_jobs_queue
    ON satellite_analysis_jobs(status, requested_at);
