CREATE TABLE IF NOT EXISTS farmer_sale_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id TEXT NOT NULL,
    crop_type TEXT NOT NULL CHECK (crop_type IN ('wheat', 'maize', 'rice', 'potato', 'lentil', 'mustard', 'other')),
    crop_season TEXT NOT NULL DEFAULT 'unknown' CHECK (crop_season IN ('rabi', 'kharif', 'summer', 'unknown')),
    crop_year INTEGER NOT NULL CHECK (crop_year BETWEEN 2016 AND 2026),
    sale_date TEXT NOT NULL,
    quantity_quintal REAL NOT NULL CHECK (quantity_quintal > 0 AND quantity_quintal <= 100000),
    price_per_kg REAL NOT NULL CHECK (price_per_kg >= 0 AND price_per_kg <= 1000),
    sale_channel TEXT NOT NULL CHECK (sale_channel IN ('village_buyer', 'mandi', 'fpo', 'processor', 'other')),
    market_name TEXT NOT NULL DEFAULT '',
    stored_before_sale TEXT NOT NULL CHECK (stored_before_sale IN ('yes', 'no', 'unknown')),
    storage_cost_per_quintal REAL CHECK (storage_cost_per_quintal BETWEEN 0 AND 100000),
    transport_cost_per_quintal REAL CHECK (transport_cost_per_quintal BETWEEN 0 AND 100000),
    submitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_farmer_sale_reports_crop_year
    ON farmer_sale_reports(crop_type, crop_year, sale_date);

CREATE INDEX IF NOT EXISTS idx_farmer_sale_reports_sample
    ON farmer_sale_reports(sample_id, id DESC);
