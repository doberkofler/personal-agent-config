SELECT customers.id, orders.total
FROM customers
JOIN orders ON orders.customer_id = customers.id;
