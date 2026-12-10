SELECT order_id, reference, status, created_at, paid_at, customer_id, email, ordered_tickets, total
FROM v_order_details
WHERE (%(customer_id)s::bigint IS NULL OR customer_id = %(customer_id)s)
ORDER BY created_at DESC, order_id DESC
