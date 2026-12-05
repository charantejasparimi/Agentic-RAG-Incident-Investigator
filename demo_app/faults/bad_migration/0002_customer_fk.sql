ALTER TABLE orders ADD COLUMN customer_id int;
ALTER TABLE orders ADD CONSTRAINT fk_orders_customer FOREIGN KEY(customer_id) REFERENCES customers(id);
