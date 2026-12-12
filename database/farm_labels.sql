CREATE TABLE IF NOT EXISTS farm_land_labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL CHECK (label IN ('farm', 'not_farm')),
    boundary_json TEXT NOT NULL,
    area_hectares REAL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_farm_land_labels_created_at
    ON farm_land_labels(created_at);
