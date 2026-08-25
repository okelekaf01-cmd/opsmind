-- Stage 0 Golden Investigation synthetic warehouse.
-- All monetary values are USD. The data is deterministic and contains no real records.

CREATE OR REPLACE TABLE customers (
    customer_id VARCHAR PRIMARY KEY,
    customer_name VARCHAR NOT NULL,
    region VARCHAR NOT NULL,
    signed_up_at DATE NOT NULL
);

CREATE OR REPLACE TABLE orders (
    order_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR NOT NULL REFERENCES customers(customer_id),
    ordered_at DATE NOT NULL,
    status VARCHAR NOT NULL CHECK (status IN ('paid', 'cancelled')),
    gross_amount DECIMAL(12, 2) NOT NULL CHECK (gross_amount >= 0)
);

CREATE OR REPLACE TABLE refunds (
    refund_id VARCHAR PRIMARY KEY,
    order_id VARCHAR NOT NULL REFERENCES orders(order_id),
    refunded_at DATE NOT NULL,
    refund_amount DECIMAL(12, 2) NOT NULL CHECK (refund_amount >= 0)
);

INSERT INTO customers (customer_id, customer_name, region, signed_up_at) VALUES
    ('C001', 'Acorn Retail', 'north', DATE '2023-12-15'),
    ('C002', 'Birch Supply', 'south', DATE '2024-01-03'),
    ('C003', 'Cedar Studio', 'east', DATE '2024-02-01');

INSERT INTO orders (order_id, customer_id, ordered_at, status, gross_amount) VALUES
    ('O100', 'C001', DATE '2024-01-05', 'paid', 100.00),
    ('O101', 'C001', DATE '2024-01-20', 'paid', 200.00),
    ('O102', 'C002', DATE '2024-01-25', 'cancelled', 150.00),
    ('O103', 'C002', DATE '2024-02-10', 'paid', 120.00),
    ('O104', 'C002', DATE '2024-02-28', 'paid', 80.00),
    ('O105', 'C003', DATE '2024-03-05', 'paid', 50.00),
    ('O106', 'C003', DATE '2024-03-18', 'paid', 300.00),
    ('O107', 'C003', DATE '2024-03-20', 'paid', 40.00);

INSERT INTO refunds (refund_id, order_id, refunded_at, refund_amount) VALUES
    ('R200', 'O100', DATE '2024-01-10', 30.00),
    ('R201', 'O101', DATE '2024-02-02', 50.00),
    ('R202', 'O101', DATE '2024-02-15', 25.00),
    ('R203', 'O102', DATE '2024-01-26', 150.00),
    ('R204', 'O104', DATE '2024-03-03', 80.00),
    ('R205', 'O106', DATE '2024-03-25', 100.00),
    ('R206', 'O106', DATE '2024-04-01', 50.00),
    ('R207', 'O107', DATE '2024-03-22', 0.00);
