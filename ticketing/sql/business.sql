CREATE FUNCTION occupied_tickets(p_offer_id bigint, p_at timestamptz)
RETURNS bigint
LANGUAGE sql STABLE
SET search_path = pg_catalog, public, pg_temp
AS $$
    SELECT coalesce(sum(i.quantity), 0)
    FROM order_items i JOIN orders o USING (order_id)
    WHERE i.offer_id = p_offer_id
      AND (o.status = 'paid' OR (o.status = 'pending' AND o.expires_at > p_at))
$$;

CREATE FUNCTION available_tickets(p_offer_id bigint)
RETURNS bigint
LANGUAGE sql STABLE
SET search_path = pg_catalog, public, pg_temp
AS $$
    SELECT f.capacity - occupied_tickets(f.offer_id, statement_timestamp())
    FROM event_ticket_types f
    WHERE f.offer_id = p_offer_id
$$;

CREATE FUNCTION order_total(p_order_id bigint)
RETURNS numeric
LANGUAGE sql STABLE
SET search_path = pg_catalog, public, pg_temp
AS $$
    SELECT coalesce(sum(quantity * unit_price), 0)
    FROM order_items
    WHERE order_id = p_order_id
$$;

-- Each writer that allocates stock locks its offer before reading the number
-- of occupied tickets. The SELECT after the lock uses a fresh snapshot.
CREATE FUNCTION check_item_stock()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    parent orders%ROWTYPE;
    quota integer;
    checked_at timestamptz;
BEGIN
    SELECT * INTO STRICT parent FROM orders WHERE order_id = NEW.order_id FOR UPDATE;
    SELECT capacity INTO STRICT quota FROM event_ticket_types
        WHERE offer_id = NEW.offer_id FOR UPDATE;
    checked_at := clock_timestamp();
    IF (parent.status = 'paid' OR (parent.status = 'pending' AND parent.expires_at > checked_at))
        AND occupied_tickets(NEW.offer_id, checked_at) + NEW.quantity > quota THEN
        RAISE EXCEPTION 'Insufficient quota for offer %', NEW.offer_id USING ERRCODE = 'P1001';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER order_item_stock BEFORE INSERT ON order_items
FOR EACH ROW EXECUTE FUNCTION check_item_stock();

CREATE FUNCTION check_offer_update()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF (NEW.offer_id, NEW.event_id, NEW.category_id)
        IS DISTINCT FROM (OLD.offer_id, OLD.event_id, OLD.category_id) THEN
        RAISE EXCEPTION 'An offer cannot change event or category' USING ERRCODE = '23514';
    END IF;
    IF NEW.capacity < OLD.capacity
        AND NEW.capacity < occupied_tickets(OLD.offer_id, clock_timestamp()) THEN
        RAISE EXCEPTION 'New quota is below occupied capacity' USING ERRCODE = 'P1001';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER offer_quota BEFORE UPDATE ON event_ticket_types
FOR EACH ROW EXECUTE FUNCTION check_offer_update();

CREATE FUNCTION check_order_transition()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF (NEW.order_id, NEW.customer_id, NEW.reference, NEW.created_at, NEW.expires_at)
        IS DISTINCT FROM (OLD.order_id, OLD.customer_id, OLD.reference, OLD.created_at, OLD.expires_at)
        OR (NEW.status = OLD.status AND NEW.paid_at IS DISTINCT FROM OLD.paid_at) THEN
        RAISE EXCEPTION 'Order identity and dates are immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    IF OLD.status <> 'pending' OR NEW.status NOT IN ('paid', 'cancelled', 'expired') THEN
        RAISE EXCEPTION 'Invalid order state transition' USING ERRCODE = 'P1003';
    END IF;
    IF NEW.status = 'expired' AND OLD.expires_at > clock_timestamp() THEN
        RAISE EXCEPTION 'Order has not expired' USING ERRCODE = 'P1003';
    END IF;
    IF NEW.status IN ('paid', 'cancelled') THEN
        -- Hold the same offer locks as a booking until the transition commits.
        PERFORM f.offer_id
        FROM event_ticket_types f
        WHERE EXISTS (
            SELECT 1 FROM order_items i WHERE i.order_id = OLD.order_id AND i.offer_id = f.offer_id
        )
        ORDER BY f.offer_id FOR UPDATE;
        IF OLD.expires_at <= clock_timestamp() THEN
            RAISE EXCEPTION 'Order has expired' USING ERRCODE = 'P1003';
        END IF;
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER order_status_transition BEFORE UPDATE ON orders
FOR EACH ROW EXECUTE FUNCTION check_order_transition();

CREATE FUNCTION prevent_sale_history_edit()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION '% records are immutable', TG_TABLE_NAME USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER order_item_immutable BEFORE UPDATE OR DELETE ON order_items
FOR EACH ROW EXECUTE FUNCTION prevent_sale_history_edit();
CREATE TRIGGER payment_immutable BEFORE UPDATE OR DELETE ON payments
FOR EACH ROW EXECUTE FUNCTION prevent_sale_history_edit();
CREATE TRIGGER ticket_immutable BEFORE UPDATE OR DELETE ON tickets
FOR EACH ROW EXECUTE FUNCTION prevent_sale_history_edit();

-- Validate the final state at COMMIT, after order, payment and tickets have
-- all been written. The same check also covers direct SQL by the owner.
CREATE FUNCTION check_order_fulfillment()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    target_id bigint;
    parent orders%ROWTYPE;
    total numeric;
BEGIN
    IF TG_TABLE_NAME = 'tickets' THEN
        SELECT order_id INTO STRICT target_id FROM order_items WHERE id = NEW.order_item_id;
    ELSE
        target_id := NEW.order_id;
    END IF;
    SELECT * INTO STRICT parent FROM orders WHERE order_id = target_id FOR UPDATE;
    total := order_total(target_id);
    IF parent.status IN ('pending', 'paid') AND total = 0 THEN
        RAISE EXCEPTION 'Order % must have at least one item', target_id USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM payments p WHERE p.order_id = target_id AND p.amount <> total) THEN
        RAISE EXCEPTION 'Payment total does not match order %', target_id USING ERRCODE = '23514';
    END IF;
    IF parent.status = 'paid' THEN
        IF NOT EXISTS (
            SELECT 1 FROM payments p
            WHERE p.order_id = target_id AND p.outcome = 'success' AND p.created_at = parent.paid_at
        ) OR EXISTS (
            SELECT 1 FROM order_items i
            WHERE i.order_id = target_id
              AND i.quantity <> (SELECT count(*) FROM tickets t WHERE t.order_item_id = i.id)
        ) THEN
            RAISE EXCEPTION 'Order % requires its payment and all tickets', target_id
                USING ERRCODE = '23514';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM payments WHERE order_id = target_id AND outcome = 'success')
        OR EXISTS (
            SELECT 1 FROM tickets t
            JOIN order_items i ON i.id = t.order_item_id
            WHERE i.order_id = target_id
        ) THEN
        RAISE EXCEPTION 'Unpaid order % cannot have a successful payment or tickets', target_id
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER order_fulfillment AFTER INSERT OR UPDATE ON orders
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_order_fulfillment();
CREATE CONSTRAINT TRIGGER item_fulfillment AFTER INSERT ON order_items
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_order_fulfillment();
CREATE CONSTRAINT TRIGGER payment_fulfillment AFTER INSERT ON payments
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_order_fulfillment();
CREATE CONSTRAINT TRIGGER ticket_fulfillment AFTER INSERT ON tickets
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_order_fulfillment();
REVOKE EXECUTE ON FUNCTION check_order_fulfillment() FROM PUBLIC;

CREATE FUNCTION audit_change()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    before_row jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
    after_row jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
    key_name text := CASE WHEN TG_TABLE_NAME = 'orders' THEN 'order_id' ELSE 'offer_id' END;
BEGIN
    IF before_row IS DISTINCT FROM after_row THEN
        INSERT INTO audit_log (entity, record_id, operation, changed_at, database_user, old_data, new_data)
        VALUES (
            TG_TABLE_NAME, (coalesce(after_row, before_row)->>key_name)::bigint, TG_OP,
            clock_timestamp(), session_user, before_row, after_row
        );
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER audit_orders AFTER INSERT OR UPDATE OR DELETE ON orders
FOR EACH ROW EXECUTE FUNCTION audit_change();
CREATE TRIGGER audit_offers AFTER INSERT OR UPDATE OR DELETE ON event_ticket_types
FOR EACH ROW EXECUTE FUNCTION audit_change();
REVOKE EXECUTE ON FUNCTION audit_change() FROM PUBLIC;

CREATE FUNCTION reserve_order(p_customer_id bigint, p_items jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    offer_ids bigint[];
    requested integer;
    found_offers integer;
    first_start timestamptz;
    all_published boolean;
    checked_at timestamptz;
    new_order bigint;
BEGIN
    IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' THEN
        RAISE EXCEPTION 'Expected an array of order items' USING ERRCODE = 'P1005';
    END IF;
    requested := jsonb_array_length(p_items);
    IF requested NOT BETWEEN 1 AND 10 OR EXISTS (
        SELECT 1 FROM jsonb_to_recordset(p_items) AS requested_item(offer_id bigint, quantity integer)
        WHERE offer_id IS NULL OR offer_id < 1 OR quantity IS NULL OR quantity NOT BETWEEN 1 AND 20
    ) THEN
        RAISE EXCEPTION 'Invalid order items' USING ERRCODE = 'P1005';
    END IF;
    SELECT array_agg(DISTINCT offer_id) INTO offer_ids
    FROM jsonb_to_recordset(p_items) AS requested_item(offer_id bigint);
    IF cardinality(offer_ids) <> requested THEN
        RAISE EXCEPTION 'Duplicate offer' USING ERRCODE = 'P1005';
    END IF;

    PERFORM e.event_id FROM events e
    WHERE EXISTS (
        SELECT 1 FROM event_ticket_types f
        WHERE f.event_id = e.event_id AND f.offer_id = ANY(offer_ids)
    )
    ORDER BY e.event_id FOR SHARE;
    PERFORM f.offer_id FROM event_ticket_types f
    WHERE f.offer_id = ANY(offer_ids) ORDER BY f.offer_id FOR UPDATE;

    SELECT count(*), min(e.starts_at), bool_and(e.is_published)
    INTO found_offers, first_start, all_published
    FROM event_ticket_types f JOIN events e USING (event_id)
    WHERE f.offer_id = ANY(offer_ids);
    IF found_offers <> requested THEN
        RAISE EXCEPTION 'Offer not found' USING ERRCODE = 'P1002';
    END IF;
    checked_at := clock_timestamp();
    IF NOT all_published OR first_start <= checked_at THEN
        RAISE EXCEPTION 'Sales are closed' USING ERRCODE = 'P1006';
    END IF;

    INSERT INTO orders (customer_id, reference, status, created_at, expires_at)
    VALUES (p_customer_id, gen_random_uuid()::text, 'pending', checked_at,
            least(first_start, checked_at + interval '15 minutes'))
    RETURNING order_id INTO new_order;

    INSERT INTO order_items (order_id, offer_id, quantity, unit_price)
    SELECT new_order, f.offer_id, r.quantity, f.price
    FROM jsonb_to_recordset(p_items) AS r(offer_id bigint, quantity integer)
    JOIN event_ticket_types f USING (offer_id)
    ORDER BY f.offer_id;
    RETURN new_order;
END
$$;

CREATE FUNCTION pay_order(p_customer_id bigint, p_order_id bigint, p_key text, p_outcome text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    parent orders%ROWTYPE;
    previous payments%ROWTYPE;
    amount_due numeric;
    checked_at timestamptz;
    new_payment bigint;
BEGIN
    IF p_key IS NULL OR p_key !~ '^[A-Za-z0-9._-]{1,64}$'
        OR p_outcome IS NULL OR p_outcome NOT IN ('success', 'decline') THEN
        RAISE EXCEPTION 'Invalid payment request' USING ERRCODE = 'P1005';
    END IF;
    SELECT * INTO parent FROM orders
    WHERE order_id = p_order_id AND customer_id = p_customer_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Order not found' USING ERRCODE = 'P1002';
    END IF;
    SELECT * INTO previous FROM payments WHERE order_id = p_order_id AND idempotency_key = p_key;
    IF FOUND THEN
        IF previous.outcome <> p_outcome THEN
            RAISE EXCEPTION 'Idempotency key already used' USING ERRCODE = 'P1004';
        END IF;
        RETURN previous.id;
    END IF;
    IF parent.status <> 'pending' THEN
        RAISE EXCEPTION 'Order cannot be paid' USING ERRCODE = 'P1003';
    END IF;

    PERFORM e.event_id FROM events e
    WHERE EXISTS (
        SELECT 1 FROM order_items i JOIN event_ticket_types f USING (offer_id)
        WHERE i.order_id = p_order_id AND f.event_id = e.event_id
    )
    ORDER BY e.event_id FOR SHARE;
    PERFORM f.offer_id FROM event_ticket_types f
    WHERE EXISTS (
        SELECT 1 FROM order_items i WHERE i.order_id = p_order_id AND i.offer_id = f.offer_id
    )
    ORDER BY f.offer_id FOR UPDATE;
    checked_at := clock_timestamp();
    IF parent.expires_at <= checked_at THEN
        RAISE EXCEPTION 'Order has expired' USING ERRCODE = 'P1003';
    END IF;
    IF EXISTS (
        SELECT 1 FROM order_items i JOIN event_ticket_types f USING (offer_id)
        JOIN events e USING (event_id)
        WHERE i.order_id = p_order_id AND e.starts_at <= checked_at
    ) THEN
        RAISE EXCEPTION 'Event started' USING ERRCODE = 'P1006';
    END IF;
    amount_due := order_total(p_order_id);
    IF amount_due <= 0 THEN
        RAISE EXCEPTION 'Order has no items' USING ERRCODE = 'P1003';
    END IF;

    INSERT INTO payments (order_id, idempotency_key, outcome, amount, created_at)
    VALUES (p_order_id, p_key, p_outcome, amount_due, checked_at)
    RETURNING id INTO new_payment;
    IF p_outcome = 'success' THEN
        INSERT INTO tickets (ticket_code, order_item_id, issued_at)
        SELECT gen_random_uuid()::text, i.id, checked_at
        FROM order_items i CROSS JOIN LATERAL generate_series(1, i.quantity)
        WHERE i.order_id = p_order_id;
        UPDATE orders SET status = 'paid', paid_at = checked_at WHERE order_id = p_order_id;
    END IF;
    RETURN new_payment;
END
$$;

CREATE FUNCTION cancel_order(p_customer_id bigint, p_order_id bigint)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    parent orders%ROWTYPE;
BEGIN
    SELECT * INTO parent FROM orders
    WHERE order_id = p_order_id AND customer_id = p_customer_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Order not found' USING ERRCODE = 'P1002';
    END IF;
    IF parent.status <> 'cancelled' THEN
        UPDATE orders SET status = 'cancelled' WHERE order_id = p_order_id;
    END IF;
    RETURN p_order_id;
END
$$;

REVOKE EXECUTE ON FUNCTION reserve_order(bigint, jsonb) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pay_order(bigint, bigint, text, text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION cancel_order(bigint, bigint) FROM PUBLIC;
