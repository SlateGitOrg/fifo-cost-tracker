-- Input tables. Quantities are INTEGER, unit prices and costs DECIMAL(18,6),
-- amounts DECIMAL(18,2). The loader fills these before the layers run.
CREATE OR REPLACE TABLE skus (
    sku VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    unit_weight_kg DECIMAL(9, 3) NOT NULL
);

CREATE OR REPLACE TABLE receipts (
    receipt_id VARCHAR NOT NULL,
    po_id VARCHAR NOT NULL,
    sku VARCHAR NOT NULL,
    receipt_ts TIMESTAMP NOT NULL,
    qty INTEGER NOT NULL,
    unit_price DECIMAL(18, 6) NOT NULL
);

CREATE OR REPLACE TABLE issues (
    issue_id VARCHAR NOT NULL,
    sku VARCHAR NOT NULL,
    issue_ts TIMESTAMP NOT NULL,
    qty INTEGER NOT NULL,
    kind VARCHAR NOT NULL
);

CREATE OR REPLACE TABLE count_gains (
    gain_id VARCHAR NOT NULL,
    sku VARCHAR NOT NULL,
    ts TIMESTAMP NOT NULL,
    qty INTEGER NOT NULL
);

CREATE OR REPLACE TABLE landed_bills (
    bill_id VARCHAR NOT NULL,
    bill_type VARCHAR NOT NULL,
    posted_date DATE NOT NULL,
    amount DECIMAL(18, 2) NOT NULL,
    basis VARCHAR NOT NULL
);

CREATE OR REPLACE TABLE landed_bill_receipts (
    bill_id VARCHAR NOT NULL,
    receipt_id VARCHAR NOT NULL
);
