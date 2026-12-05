CREATE TABLE IF NOT EXISTS orders(id serial PRIMARY KEY, total numeric(10,2) NOT NULL, created_at timestamptz DEFAULT now());
INSERT INTO orders(total) SELECT (random()*100)::numeric(10,2) FROM generate_series(1,20);
