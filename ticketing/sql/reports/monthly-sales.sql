SELECT sales_month, category, paid_orders, sold_tickets, revenue
FROM mv_monthly_sales
ORDER BY sales_month, category_id
