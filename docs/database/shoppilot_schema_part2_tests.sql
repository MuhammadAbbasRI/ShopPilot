-- =====================================================================
-- Tests for ShopPilot schema PART 2.
-- Run on a FRESH database after part 1 and part 2:
--   psql -U postgres -d shoppilot_dev -f shoppilot_schema_part2_tests.sql
-- Every test prints "PASS ...". A failure stops with "TEST FAILED".
-- Everything is rolled back at the end, so you can run it again.
-- =====================================================================
\set ON_ERROR_STOP on
BEGIN;

-- Small helpers that live only during this test run.
CREATE TEMP TABLE ids (k TEXT PRIMARY KEY, v BIGINT);
CREATE FUNCTION pg_temp.id(k TEXT) RETURNS BIGINT LANGUAGE sql AS $$ SELECT v FROM ids WHERE ids.k = $1 $$;
CREATE FUNCTION pg_temp.new_bill(p_shop BIGINT, p_customer BIGINT) RETURNS BIGINT LANGUAGE sql AS $$
    INSERT INTO bills (shop_id, customer_id) VALUES (p_shop, p_customer) RETURNING id $$;
-- Adds a line at the product's retail price with a discount in percent.
CREATE FUNCTION pg_temp.add_line(p_bill BIGINT, p_product BIGINT, p_qty INTEGER, p_disc_pct NUMERIC)
RETURNS VOID LANGUAGE sql AS $$
    INSERT INTO bill_items (shop_id, bill_id, line_no, product_id, description, unit, quantity, unit_price,
                            discount_pct, discount_amount, tax_rate_pct, retail_price, tax_on_retail_price)
    SELECT p.shop_id, p_bill,
           (SELECT COALESCE(max(line_no), 0) + 1 FROM bill_items WHERE bill_id = p_bill),
           p.id, p.display_name, p.unit, p_qty, p.retail_price,
           p_disc_pct, round(p_qty * p.retail_price * p_disc_pct / 100, 2), p.tax_rate_pct,
           p.retail_price, p.tax_on_retail_price
    FROM products p WHERE p.id = p_product $$;
CREATE FUNCTION pg_temp.balance(p_customer BIGINT) RETURNS NUMERIC LANGUAGE sql AS $$
    SELECT balance FROM customer_balances WHERE customer_id = p_customer $$;
CREATE FUNCTION pg_temp.stock(p_product BIGINT) RETURNS INTEGER LANGUAGE sql AS $$
    SELECT stock_qty FROM products WHERE id = p_product $$;

INSERT INTO ids SELECT 'shop1', id FROM shops WHERE name = 'ABC Traders (DEMO)';
INSERT INTO ids SELECT 'shop2', id FROM shops WHERE name = 'XYZ Electronics (DEMO)';
INSERT INTO ids SELECT 'alpha',    id FROM products WHERE model = 'AC-18INV' AND shop_id = pg_temp.id('shop1');
INSERT INTO ids SELECT 'gamma',     id FROM products WHERE model = 'TV-43Q';
INSERT INTO ids SELECT 'lite',   id FROM products WHERE model = 'WM-100' AND variant = 'Lite 8 kg';
INSERT INTO ids SELECT 'service', id FROM products WHERE item_type = 'service';
INSERT INTO ids SELECT 'bilal', id FROM customers WHERE name = 'Bilal Ahmed (DEMO)';
INSERT INTO ids SELECT 'usman', id FROM customers WHERE name = 'Usman Raza (DEMO)';
INSERT INTO ids SELECT 'sana',  id FROM customers WHERE name = 'Sana Iqbal (DEMO)';

-- T1. Bill totals add up by themselves: 2 x 150,000 with 4% off.
DO $$ DECLARE b BIGINT; r RECORD; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  INSERT INTO ids VALUES ('B1', b);
  PERFORM pg_temp.add_line(b, pg_temp.id('alpha'), 2, 4);
  SELECT subtotal, discount_total, total, tax_included INTO r FROM bills WHERE id = b;
  IF r.subtotal <> 300000 OR r.discount_total <> 12000 OR r.total <> 288000 OR r.tax_included <> 45762.71 THEN
    RAISE EXCEPTION 'TEST FAILED: totals %', r;
  END IF;
  RAISE NOTICE 'PASS T1: 300,000 - 12,000 = 288,000; tax inside = 45,762.71 (on the retail price, before discount)';
END $$;

-- T2. Confirm twice: one number, one stock movement, one khata entry.
DO $$ DECLARE n1 INTEGER; n2 INTEGER; BEGIN
  n1 := confirm_bill(pg_temp.id('shop1'), pg_temp.id('B1'));
  n2 := confirm_bill(pg_temp.id('shop1'), pg_temp.id('B1'));
  IF n1 <> 1 OR n2 <> 1 THEN RAISE EXCEPTION 'TEST FAILED: numbers % %', n1, n2; END IF;
  IF pg_temp.stock(pg_temp.id('alpha')) <> 2 THEN RAISE EXCEPTION 'TEST FAILED: stock %', pg_temp.stock(pg_temp.id('alpha')); END IF;
  IF (SELECT count(*) FROM stock_movements m JOIN bill_items i ON i.id = m.bill_item_id
      WHERE i.bill_id = pg_temp.id('B1') AND m.movement_type = 'sale') <> 1 THEN RAISE EXCEPTION 'TEST FAILED: movements'; END IF;
  IF (SELECT count(*) FROM khata_entries WHERE bill_id = pg_temp.id('B1')) <> 1 THEN RAISE EXCEPTION 'TEST FAILED: khata'; END IF;
  IF pg_temp.balance(pg_temp.id('bilal')) <> 288000 THEN RAISE EXCEPTION 'TEST FAILED: balance'; END IF;
  RAISE NOTICE 'PASS T2: confirm tapped twice -> bill 1 once, stock 4 -> 2 once, khata Dr 288,000 once';
END $$;

-- T3. A confirmed bill's lines cannot change.
DO $$ BEGIN
  BEGIN
    UPDATE bill_items SET quantity = 1 WHERE bill_id = pg_temp.id('B1');
    RAISE EXCEPTION 'TEST FAILED: confirmed line changed';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
    RAISE NOTICE 'PASS T3: lines of a confirmed bill are locked';
  END;
END $$;

-- T4. Part payment by bank transfer: customer filled in from the bill, khata credited.
DO $$ DECLARE s RECORD; BEGIN
  INSERT INTO payments (shop_id, bill_id, amount, method, reference)
  VALUES (pg_temp.id('shop1'), pg_temp.id('B1'), 250000, 'bank_transfer', 'DEMO-REF-1');
  SELECT * INTO s FROM bill_payment_status WHERE bill_id = pg_temp.id('B1');
  IF s.payment_status <> 'partial' OR s.due <> 38000 THEN RAISE EXCEPTION 'TEST FAILED: %', s; END IF;
  IF pg_temp.balance(pg_temp.id('bilal')) <> 38000 THEN RAISE EXCEPTION 'TEST FAILED: balance'; END IF;
  RAISE NOTICE 'PASS T4: paid 250,000 -> partial, balance 38,000';
END $$;

-- T5. Second payment in cash finishes it.
DO $$ BEGIN
  INSERT INTO payments (shop_id, bill_id, amount, method) VALUES (pg_temp.id('shop1'), pg_temp.id('B1'), 38000, 'cash');
  IF (SELECT payment_status FROM bill_payment_status WHERE bill_id = pg_temp.id('B1')) <> 'paid' THEN RAISE EXCEPTION 'TEST FAILED'; END IF;
  IF pg_temp.balance(pg_temp.id('bilal')) <> 0 THEN RAISE EXCEPTION 'TEST FAILED: balance'; END IF;
  RAISE NOTICE 'PASS T5: 2 payments -> paid, balance 0';
END $$;

-- T6. Payment check: a screenshot waits; Paid posts it; a reversal puts it back.
DO $$ DECLARE b BIGINT; p BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('usman'));
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 6);           -- shop customer: 6%
  PERFORM confirm_bill(pg_temp.id('shop1'), b);
  IF pg_temp.balance(pg_temp.id('usman')) <> 22560 THEN RAISE EXCEPTION 'TEST FAILED: %', pg_temp.balance(pg_temp.id('usman')); END IF;
  INSERT INTO payments (shop_id, bill_id, amount, method, proof_media_id, status)
  VALUES (pg_temp.id('shop1'), b, 22560, 'bank_transfer', 'DEMO-MEDIA-1', 'pending_check') RETURNING id INTO p;
  IF pg_temp.balance(pg_temp.id('usman')) <> 22560 THEN RAISE EXCEPTION 'TEST FAILED: pending changed khata'; END IF;
  UPDATE payments SET status = 'confirmed', checked_at = now() WHERE id = p;
  IF pg_temp.balance(pg_temp.id('usman')) <> 0 THEN RAISE EXCEPTION 'TEST FAILED: confirm'; END IF;
  UPDATE payments SET status = 'reversed' WHERE id = p;
  IF pg_temp.balance(pg_temp.id('usman')) <> 22560 THEN RAISE EXCEPTION 'TEST FAILED: reversal'; END IF;
  RAISE NOTICE 'PASS T6: pending -> no change; Paid -> balance 0; reversed -> balance 22,560 again';
END $$;

-- T7. Cancel puts stock and khata back exactly; cancelling again does nothing more.
DO $$ DECLARE b BIGINT; s_before INTEGER; m_count INTEGER; BEGIN
  s_before := pg_temp.stock(pg_temp.id('alpha'));
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  PERFORM pg_temp.add_line(b, pg_temp.id('alpha'), 1, 0);
  PERFORM confirm_bill(pg_temp.id('shop1'), b);
  IF pg_temp.stock(pg_temp.id('alpha')) <> s_before - 1 OR pg_temp.balance(pg_temp.id('bilal')) <> 150000 THEN
    RAISE EXCEPTION 'TEST FAILED: confirm'; END IF;
  PERFORM cancel_bill(pg_temp.id('shop1'), b, 'Customer changed mind (DEMO)');
  IF pg_temp.stock(pg_temp.id('alpha')) <> s_before OR pg_temp.balance(pg_temp.id('bilal')) <> 0 THEN
    RAISE EXCEPTION 'TEST FAILED: cancel'; END IF;
  SELECT count(*) INTO m_count FROM stock_movements;
  PERFORM cancel_bill(pg_temp.id('shop1'), b, 'again');
  IF (SELECT count(*) FROM stock_movements) <> m_count THEN RAISE EXCEPTION 'TEST FAILED: second cancel'; END IF;
  IF (SELECT status FROM bills WHERE id = b) <> 'cancelled' THEN RAISE EXCEPTION 'TEST FAILED: status'; END IF;
  RAISE NOTICE 'PASS T7: cancel -> stock and balance back exactly; second cancel changes nothing';
END $$;

-- T8. No payment on a bill that is not confirmed.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  INSERT INTO ids VALUES ('B_draft', b);
  BEGIN
    INSERT INTO payments (shop_id, bill_id, amount, method) VALUES (pg_temp.id('shop1'), b, 1000, 'cash');
    RAISE EXCEPTION 'TEST FAILED: payment on draft';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
    RAISE NOTICE 'PASS T8: payment on a draft bill refused';
  END;
END $$;

-- T9. An unknown item must be flagged, and a flagged bill cannot be confirmed.
DO $$ DECLARE b BIGINT := pg_temp.id('B_draft'); BEGIN
  BEGIN
    INSERT INTO bill_items (shop_id, bill_id, line_no, description, quantity, unit_price)
    VALUES (pg_temp.id('shop1'), b, 1, 'Chinese pedestal fan', 1, 0);
    RAISE EXCEPTION 'TEST FAILED: unflagged unknown line';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  INSERT INTO bill_items (shop_id, bill_id, line_no, description, quantity, unit_price, needs_review)
  VALUES (pg_temp.id('shop1'), b, 1, 'Chinese pedestal fan', 1, 0, true);
  BEGIN
    PERFORM confirm_bill(pg_temp.id('shop1'), b);
    RAISE EXCEPTION 'TEST FAILED: flagged bill confirmed';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
    RAISE NOTICE 'PASS T9: unknown item must be flagged; flagged bill cannot be confirmed';
  END;
END $$;

-- T10. Selling an item whose stock was never counted: recorded, stock stays unknown.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  PERFORM pg_temp.add_line(b, pg_temp.id('gamma'), 1, 4);
  PERFORM confirm_bill(pg_temp.id('shop1'), b);
  IF pg_temp.stock(pg_temp.id('gamma')) IS NOT NULL THEN RAISE EXCEPTION 'TEST FAILED: unknown became a number'; END IF;
  IF NOT EXISTS (SELECT 1 FROM stock_movements m JOIN bill_items i ON i.id = m.bill_item_id WHERE i.bill_id = b) THEN
    RAISE EXCEPTION 'TEST FAILED: no movement'; END IF;
  RAISE NOTICE 'PASS T10: sale recorded; uncounted stock stays unknown';
END $$;

-- T11. Opening count: only once, only on uncounted stock; adjustments only after counting.
DO $$ DECLARE p BIGINT; BEGIN
  INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change)
  VALUES (pg_temp.id('shop1'), pg_temp.id('gamma'), 'opening', 5);
  IF pg_temp.stock(pg_temp.id('gamma')) <> 5 THEN RAISE EXCEPTION 'TEST FAILED: opening'; END IF;
  BEGIN
    INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change)
    VALUES (pg_temp.id('shop1'), pg_temp.id('gamma'), 'opening', 3);
    RAISE EXCEPTION 'TEST FAILED: second opening';
  EXCEPTION WHEN raise_exception OR unique_violation THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
  END;
  INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, reason)
  VALUES (pg_temp.id('shop1'), pg_temp.id('gamma'), 'damaged', -1, 'Screen cracked (DEMO)');
  IF pg_temp.stock(pg_temp.id('gamma')) <> 4 THEN RAISE EXCEPTION 'TEST FAILED: damaged'; END IF;
  INSERT INTO products (shop_id, category_id, model, display_name, retail_price)
  SELECT pg_temp.id('shop1'), id, 'TEST-UNCOUNTED', 'Test item', 1000 FROM categories WHERE name = 'Accessory'
  RETURNING id INTO p;
  BEGIN
    INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change) VALUES (pg_temp.id('shop1'), p, 'adjustment', 2);
    RAISE EXCEPTION 'TEST FAILED: adjustment on uncounted';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
  END;
  INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change) VALUES (pg_temp.id('shop1'), p, 'opening', 0);
  IF pg_temp.stock(p) <> 0 THEN RAISE EXCEPTION 'TEST FAILED: opening 0'; END IF;
  RAISE NOTICE 'PASS T11: opening once (also 0), damaged -1, no adjustment before a count';
END $$;

-- T12. A khata line is either Dr or Cr, never both, never empty.
DO $$ BEGIN
  BEGIN
    INSERT INTO khata_entries (shop_id, customer_id, entry_type, debit, credit)
    VALUES (pg_temp.id('shop1'), pg_temp.id('sana'), 'adjustment', 100, 100);
    RAISE EXCEPTION 'TEST FAILED: both sides';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO khata_entries (shop_id, customer_id, entry_type) VALUES (pg_temp.id('shop1'), pg_temp.id('sana'), 'adjustment');
    RAISE EXCEPTION 'TEST FAILED: empty line';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  RAISE NOTICE 'PASS T12: khata line must be Dr or Cr, not both, not empty';
END $$;

-- T13. A bill in shop 2 cannot use a customer of shop 1.
DO $$ BEGIN
  BEGIN
    INSERT INTO bills (shop_id, customer_id) VALUES (pg_temp.id('shop2'), pg_temp.id('bilal'));
    RAISE EXCEPTION 'TEST FAILED: cross-shop bill';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS T13: shop 2 cannot bill shop 1''s customer';
  END;
END $$;

-- T14. The same WhatsApp message is never stored twice (webhook retries).
DO $$ BEGIN
  INSERT INTO message_log (direction, wa_message_id, counterpart_phone, message_type, status)
  VALUES ('in', 'wamid.DEMO1', '+923000000101', 'text', 'received');
  BEGIN
    INSERT INTO message_log (direction, wa_message_id, counterpart_phone, message_type, status)
    VALUES ('in', 'wamid.DEMO1', '+923000000101', 'text', 'received');
    RAISE EXCEPTION 'TEST FAILED: duplicate message';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS T14: repeated WhatsApp message refused';
  END;
END $$;

-- T15. Only a confirmed bill can be delivered.
DO $$ BEGIN
  BEGIN
    UPDATE bills SET delivered_at = now() WHERE id = pg_temp.id('B_draft');
    RAISE EXCEPTION 'TEST FAILED: delivered draft';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T15: a draft cannot be delivered';
  END;
END $$;

-- T16. Two changes at most.
DO $$ BEGIN
  UPDATE bills SET change_count = 2 WHERE id = pg_temp.id('B_draft');
  BEGIN
    UPDATE bills SET change_count = 3 WHERE id = pg_temp.id('B_draft');
    RAISE EXCEPTION 'TEST FAILED: third change';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T16: a third change is refused';
  END;
END $$;

-- T17. A phone number is unique inside one shop, but another shop may have it.
DO $$ BEGIN
  BEGIN
    INSERT INTO customers (shop_id, name, phone) VALUES (pg_temp.id('shop1'), 'Copy (DEMO)', '+923000000101');
    RAISE EXCEPTION 'TEST FAILED: duplicate phone';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  INSERT INTO customers (shop_id, name, phone) VALUES (pg_temp.id('shop2'), 'Other shop customer (DEMO)', '+923000000101');
  RAISE NOTICE 'PASS T17: phone unique per shop; allowed in another shop';
END $$;

-- T18. Free plan limit, and bill numbers start at 1 in every shop.
DO $$ DECLARE p BIGINT; b1 BIGINT; b2 BIGINT; n INTEGER; BEGIN
  UPDATE shops SET monthly_bill_limit = 1 WHERE id = pg_temp.id('shop2');
  INSERT INTO products (shop_id, category_id, model, display_name, retail_price)
  SELECT pg_temp.id('shop2'), id, 'CABLE-C', 'Type-C cable (DEMO)', 500 FROM categories WHERE name = 'Accessory'
  RETURNING id INTO p;
  b1 := pg_temp.new_bill(pg_temp.id('shop2'), NULL);
  b2 := pg_temp.new_bill(pg_temp.id('shop2'), NULL);
  PERFORM pg_temp.add_line(b1, p, 2, 0);
  PERFORM pg_temp.add_line(b2, p, 1, 0);
  n := confirm_bill(pg_temp.id('shop2'), b1);
  IF n <> 1 THEN RAISE EXCEPTION 'TEST FAILED: shop 2 first number %', n; END IF;
  BEGIN
    PERFORM confirm_bill(pg_temp.id('shop2'), b2);
    RAISE EXCEPTION 'TEST FAILED: limit ignored';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
  END;
  RAISE NOTICE 'PASS T18: shop 2 starts at bill 1; the free plan limit stops bill 2';
END $$;

-- T19. A sale must take stock out (minus), never add it.
DO $$ BEGIN
  BEGIN
    INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, bill_item_id)
    SELECT shop_id, product_id, 'sale', 1, id FROM bill_items WHERE bill_id = pg_temp.id('B1');
    RAISE EXCEPTION 'TEST FAILED: plus sale';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T19: a sale with +1 is refused';
  END;
END $$;

-- T20. History cannot be edited or deleted.
DO $$ BEGIN
  BEGIN
    UPDATE khata_entries SET debit = 1 WHERE bill_id = pg_temp.id('B1');
    RAISE EXCEPTION 'TEST FAILED: khata edited';
  EXCEPTION WHEN raise_exception THEN IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
  END;
  BEGIN
    DELETE FROM stock_movements;
    RAISE EXCEPTION 'TEST FAILED: movements deleted';
  EXCEPTION WHEN raise_exception THEN IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
  END;
  RAISE NOTICE 'PASS T20: khata and stock history are read-only';
END $$;

-- T21. The newest consent row counts.
DO $$ BEGIN
  INSERT INTO whatsapp_consents (shop_id, customer_id, phone, status, method)
  VALUES (pg_temp.id('shop1'), pg_temp.id('bilal'), '+923000000101', 'opted_out', 'whatsapp_reply');
  IF (SELECT status FROM customer_consent_now WHERE customer_id = pg_temp.id('bilal')) <> 'opted_out' THEN
    RAISE EXCEPTION 'TEST FAILED: consent'; END IF;
  RAISE NOTICE 'PASS T21: customer who replied STOP shows opted_out';
END $$;

-- T22. A payment cannot name a different customer than its bill.
DO $$ BEGIN
  BEGIN
    INSERT INTO payments (shop_id, bill_id, customer_id, amount, method)
    VALUES (pg_temp.id('shop1'), pg_temp.id('B1'), pg_temp.id('usman'), 100, 'cash');
    RAISE EXCEPTION 'TEST FAILED: wrong customer';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS T22: payment customer must match the bill';
  END;
END $$;

-- T23. A service line (AC installation) is billed but never touches stock.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 0);
  PERFORM pg_temp.add_line(b, pg_temp.id('service'), 1, 0);
  PERFORM confirm_bill(pg_temp.id('shop1'), b);
  IF (SELECT total FROM bills WHERE id = b) <> 29000 THEN RAISE EXCEPTION 'TEST FAILED: total'; END IF;
  IF (SELECT count(*) FROM stock_movements m JOIN bill_items i ON i.id = m.bill_item_id WHERE i.bill_id = b) <> 1 THEN
    RAISE EXCEPTION 'TEST FAILED: service moved stock'; END IF;
  RAISE NOTICE 'PASS T23: 24,000 + 5,000 installation = 29,000; only the washer leaves stock';
END $$;

-- T24. An invoice older than its expiry time cannot be confirmed.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  PERFORM pg_temp.add_line(b, pg_temp.id('alpha'), 1, 4);
  UPDATE bills SET status = 'sent', sent_at = now() - interval '25 hours', expires_at = now() - interval '1 hour' WHERE id = b;
  BEGIN
    PERFORM confirm_bill(pg_temp.id('shop1'), b);
    RAISE EXCEPTION 'TEST FAILED: expired confirmed';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
    RAISE NOTICE 'PASS T24: invoice past 24 hours cannot be confirmed';
  END;
END $$;

-- T25. Running balance in the khata ledger view (Dr 288,000, Cr 250,000, Cr 38,000...).
DO $$ DECLARE last_bal NUMERIC; BEGIN
  SELECT running_balance INTO last_bal FROM khata_ledger
  WHERE customer_id = pg_temp.id('bilal') ORDER BY entry_at DESC, id DESC LIMIT 1;
  IF last_bal <> pg_temp.balance(pg_temp.id('bilal')) THEN RAISE EXCEPTION 'TEST FAILED: running % vs %', last_bal, pg_temp.balance(pg_temp.id('bilal')); END IF;
  RAISE NOTICE 'PASS T25: last running balance = customer balance (%)', last_bal;
END $$;

-- ===== v0.2 tests: tax on retail price, show tax, input tax, purchase tax =====

-- T26. A product NOT under the Third Schedule: tax is worked out on the price after discount.
DO $$ DECLARE b BIGINT; r RECORD; BEGIN
  UPDATE products SET tax_on_retail_price = false WHERE id = pg_temp.id('alpha');
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  PERFORM pg_temp.add_line(b, pg_temp.id('alpha'), 2, 4);
  SELECT total, tax_included INTO r FROM bills WHERE id = b;
  IF r.total <> 288000 OR r.tax_included <> 43932.20 THEN RAISE EXCEPTION 'TEST FAILED: % %', r.total, r.tax_included; END IF;
  UPDATE products SET tax_on_retail_price = true WHERE id = pg_temp.id('alpha');
  RAISE NOTICE 'PASS T26: not Third Schedule -> tax on 288,000 = 43,932.20 (total unchanged)';
END $$;

-- T27. Sold below the printed price: the line total uses the rate, the tax uses the printed price.
DO $$ DECLARE b BIGINT; r RECORD; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  INSERT INTO bill_items (shop_id, bill_id, line_no, product_id, description, unit, quantity, unit_price,
                          retail_price, tax_rate_pct, tax_on_retail_price)
  VALUES (pg_temp.id('shop1'), b, 1, pg_temp.id('alpha'), 'Alpha AC-18INV', 'set', 1, 140000, 150000, 18, true);
  SELECT line_total, tax_amount INTO r FROM bill_items WHERE bill_id = b;
  IF r.line_total <> 140000 OR r.tax_amount <> 22881.36 THEN RAISE EXCEPTION 'TEST FAILED: % %', r.line_total, r.tax_amount; END IF;
  RAISE NOTICE 'PASS T27: rate 140,000 below MRP 150,000 -> tax inside 22,881.36 (worked out on the MRP)';
END $$;

-- T28. Show tax on the bill: shop default yes; the shop can switch it off; one bill can override.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));
  IF NOT (SELECT show_tax FROM bill_show_tax WHERE bill_id = b) THEN RAISE EXCEPTION 'TEST FAILED: default should show tax'; END IF;
  UPDATE shops SET show_tax_on_bill = false WHERE id = pg_temp.id('shop1');
  IF (SELECT show_tax FROM bill_show_tax WHERE bill_id = b) THEN RAISE EXCEPTION 'TEST FAILED: shop setting ignored'; END IF;
  UPDATE bills SET show_tax = true WHERE id = b;
  IF NOT (SELECT show_tax FROM bill_show_tax WHERE bill_id = b) THEN RAISE EXCEPTION 'TEST FAILED: bill override ignored'; END IF;
  UPDATE shops SET show_tax_on_bill = true WHERE id = pg_temp.id('shop1');
  RAISE NOTICE 'PASS T28: tax shown by default; shop can hide it; one bill can choose for itself';
END $$;

-- T29. Real cost: tax is a cost only when the shop does NOT claim input tax (default).
DO $$ DECLARE c NUMERIC; BEGIN
  UPDATE products SET cost_price = 120000, cost_sales_tax = 27000 WHERE id = pg_temp.id('alpha');
  SELECT effective_cost INTO c FROM product_costs WHERE product_id = pg_temp.id('alpha');
  IF c <> 147000 THEN RAISE EXCEPTION 'TEST FAILED: default cost %', c; END IF;
  UPDATE shops SET claims_input_tax = true WHERE id = pg_temp.id('shop1');
  SELECT effective_cost INTO c FROM product_costs WHERE product_id = pg_temp.id('alpha');
  IF c <> 120000 THEN RAISE EXCEPTION 'TEST FAILED: claiming cost %', c; END IF;
  UPDATE shops SET claims_input_tax = false WHERE id = pg_temp.id('shop1');
  IF (SELECT claims_input_tax FROM shops WHERE id = pg_temp.id('shop2')) THEN RAISE EXCEPTION 'TEST FAILED: default should be NO'; END IF;
  RAISE NOTICE 'PASS T29: default NO -> cost 120,000 + tax 27,000 = 147,000; claiming input tax -> 120,000';
END $$;

-- T30. Purchase invoice: tax and income tax are stored separately from the cost; negative tax refused.
DO $$ DECLARE sup BIGINT; pur BIGINT; r RECORD; BEGIN
  INSERT INTO suppliers (shop_id, name) VALUES (pg_temp.id('shop1'), 'Demo Distributor (DEMO)') RETURNING id INTO sup;
  INSERT INTO purchases (shop_id, supplier_id, supplier_invoice_no, fbr_invoice_no, invoice_date, total, income_tax_withheld)
  VALUES (pg_temp.id('shop1'), sup, 'DEMO-INV-1', 'DEMO-FBR-1', current_date, 44200, 200) RETURNING id INTO pur;
  INSERT INTO purchase_items (shop_id, purchase_id, product_id, quantity, retail_price, trade_discount, unit_cost, sales_tax)
  VALUES (pg_temp.id('shop1'), pur, pg_temp.id('lite'), 2, 24000, 4000, 18338.98, 7322.04);
  SELECT line_total, line_total_with_tax INTO r FROM purchase_items WHERE purchase_id = pur;
  IF r.line_total <> 36677.96 OR r.line_total_with_tax <> 44000.00 THEN RAISE EXCEPTION 'TEST FAILED: % %', r.line_total, r.line_total_with_tax; END IF;
  BEGIN
    UPDATE purchase_items SET sales_tax = -1 WHERE purchase_id = pur;
    RAISE EXCEPTION 'TEST FAILED: negative tax accepted';
  EXCEPTION WHEN check_violation THEN NULL; END;
  RAISE NOTICE 'PASS T30: purchase line 2 x 18,338.98 = 36,677.96 + tax 7,322.04 = 44,000; tax kept separate';
END $$;

-- ===== v1.2 tests: send, expiry job, screenshot = Confirm, plans, payment details, bot sessions =====

-- T31. Send starts a 24-hour clock; sending again after a change restarts it.
DO $$ DECLARE b BIGINT; e TIMESTAMPTZ; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 4);
  e := send_bill(pg_temp.id('shop1'), b);
  IF e <> now() + interval '24 hours' OR (SELECT status FROM bills WHERE id = b) <> 'sent' THEN
    RAISE EXCEPTION 'TEST FAILED: first send %', e; END IF;
  UPDATE bills SET sent_at = now() - interval '20 hours', expires_at = now() + interval '4 hours' WHERE id = b;
  e := send_bill(pg_temp.id('shop1'), b);
  IF (SELECT expires_at FROM bills WHERE id = b) <> now() + interval '24 hours' THEN RAISE EXCEPTION 'TEST FAILED: resend did not restart'; END IF;
  INSERT INTO ids VALUES ('B_sana', b);
  RAISE NOTICE 'PASS T31: send -> expires in 24 hours; send again after 20 hours -> a fresh 24 hours';
END $$;

-- T32. No WhatsApp number, or no "yes" from the customer: the bill cannot be sent.
DO $$ DECLARE c BIGINT; b BIGINT; n INTEGER := 0; BEGIN
  INSERT INTO customers (shop_id, name) VALUES (pg_temp.id('shop1'), 'Walk-in Test (DEMO)') RETURNING id INTO c;
  b := pg_temp.new_bill(pg_temp.id('shop1'), c);
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 0);
  BEGIN PERFORM send_bill(pg_temp.id('shop1'), b); EXCEPTION WHEN raise_exception THEN n := n + 1; END;
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('bilal'));      -- Bilal replied STOP in T21
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 4);
  BEGIN PERFORM send_bill(pg_temp.id('shop1'), b); EXCEPTION WHEN raise_exception THEN n := n + 1; END;
  IF n <> 2 THEN RAISE EXCEPTION 'TEST FAILED: only % of 2 refused', n; END IF;
  RAISE NOTICE 'PASS T32: no phone -> not sent; customer said STOP -> not sent';
END $$;

-- T33. A bill with an unknown item cannot be sent.
DO $$ DECLARE b BIGINT; BEGIN
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  INSERT INTO bill_items (shop_id, bill_id, line_no, description, quantity, unit_price, needs_review)
  VALUES (pg_temp.id('shop1'), b, 1, 'pedestal pankha', 1, 0, true);
  BEGIN
    PERFORM send_bill(pg_temp.id('shop1'), b);
    RAISE EXCEPTION 'TEST FAILED: unknown item sent';
  EXCEPTION WHEN raise_exception THEN
    IF SQLERRM LIKE 'TEST FAILED%' THEN RAISE; END IF;
    RAISE NOTICE 'PASS T33: unknown item -> cannot be sent';
  END;
END $$;

-- T34. The expiry job: late sent bills become expired; others are not touched.
DO $$ DECLARE late BIGINT; n INTEGER; BEGIN
  late := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  PERFORM pg_temp.add_line(late, pg_temp.id('lite'), 1, 4);
  UPDATE bills SET status = 'sent', sent_at = now() - interval '25 hours', expires_at = now() - interval '1 hour' WHERE id = late;
  n := expire_old_bills();
  IF (SELECT status FROM bills WHERE id = late) <> 'expired' THEN RAISE EXCEPTION 'TEST FAILED: late bill not expired'; END IF;
  IF (SELECT status FROM bills WHERE id = pg_temp.id('B_sana')) <> 'sent' THEN RAISE EXCEPTION 'TEST FAILED: bill in time was expired'; END IF;
  IF (SELECT status FROM bills WHERE id = pg_temp.id('B1')) <> 'confirmed' THEN RAISE EXCEPTION 'TEST FAILED: confirmed bill touched'; END IF;
  IF expire_old_bills() <> 0 THEN RAISE EXCEPTION 'TEST FAILED: second run changed something'; END IF;
  RAISE NOTICE 'PASS T34: job expired % late bill(s); bills in time and confirmed bills untouched; second run does nothing', n;
END $$;

-- T35. A screenshot before Confirm counts as Confirm; the payment waits, for the full amount due.
DO $$ DECLARE b BIGINT := pg_temp.id('B_sana'); pay BIGINT; bal_before NUMERIC; r RECORD; BEGIN
  bal_before := COALESCE(pg_temp.balance(pg_temp.id('sana')), 0);
  pay := record_screenshot(pg_temp.id('shop1'), b, 'DEMO-MEDIA-77');
  SELECT status, bill_no, total INTO r FROM bills WHERE id = b;
  IF r.status <> 'confirmed' OR r.bill_no IS NULL THEN RAISE EXCEPTION 'TEST FAILED: not confirmed'; END IF;
  IF (SELECT amount FROM payments WHERE id = pay) <> r.total OR (SELECT status FROM payments WHERE id = pay) <> 'pending_check' THEN
    RAISE EXCEPTION 'TEST FAILED: payment'; END IF;
  IF pg_temp.balance(pg_temp.id('sana')) <> bal_before + r.total THEN RAISE EXCEPTION 'TEST FAILED: balance'; END IF;
  INSERT INTO ids VALUES ('pay_sana', pay);
  RAISE NOTICE 'PASS T35: screenshot -> bill % confirmed; payment of % waits for Paid; balance up by % until then', r.bill_no, r.total, r.total;
END $$;

-- T36. The same screenshot twice gives the same payment; a draft or a fully paid bill takes no screenshot.
DO $$ DECLARE d BIGINT; n INTEGER := 0; BEGIN
  IF record_screenshot(pg_temp.id('shop1'), pg_temp.id('B_sana'), 'DEMO-MEDIA-77') <> pg_temp.id('pay_sana') THEN
    RAISE EXCEPTION 'TEST FAILED: second payment made'; END IF;
  IF (SELECT count(*) FROM payments WHERE proof_media_id = 'DEMO-MEDIA-77') <> 1 THEN RAISE EXCEPTION 'TEST FAILED: count'; END IF;
  d := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  PERFORM pg_temp.add_line(d, pg_temp.id('lite'), 1, 4);
  BEGIN PERFORM record_screenshot(pg_temp.id('shop1'), d, 'DEMO-MEDIA-78'); EXCEPTION WHEN raise_exception THEN n := n + 1; END;
  UPDATE payments SET status = 'confirmed', checked_at = now() WHERE id = pg_temp.id('pay_sana');
  BEGIN PERFORM record_screenshot(pg_temp.id('shop1'), pg_temp.id('B_sana'), 'DEMO-MEDIA-79'); EXCEPTION WHEN raise_exception THEN n := n + 1; END;
  IF n <> 2 THEN RAISE EXCEPTION 'TEST FAILED: only % of 2 refused', n; END IF;
  RAISE NOTICE 'PASS T36: same screenshot -> same payment; draft refused; fully paid bill refused';
END $$;

-- T37. Only three plans: free, retail, wholesale.
DO $$ BEGIN
  UPDATE shops SET plan = 'wholesale' WHERE id = pg_temp.id('shop2');
  BEGIN
    UPDATE shops SET plan = 'retail_pro' WHERE id = pg_temp.id('shop2');
    RAISE EXCEPTION 'TEST FAILED: retail_pro accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T37: free, retail, wholesale only (retail_pro refused)';
  END;
END $$;

-- T38. Payment details are a list (bank, JazzCash ...), never a single value.
DO $$ BEGIN
  IF jsonb_array_length((SELECT payment_details FROM shops WHERE id = pg_temp.id('shop1'))) <> 2 THEN RAISE EXCEPTION 'TEST FAILED: demo details'; END IF;
  BEGIN
    UPDATE shops SET payment_details = '"DEMO-0000-0001"' WHERE id = pg_temp.id('shop1');
    RAISE EXCEPTION 'TEST FAILED: text accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T38: demo shop has 2 payment details; a plain text value is refused';
  END;
END $$;

-- T39. Bot sessions: one per WhatsApp number; a bill needs its shop; bill must be of that shop.
DO $$ DECLARE n INTEGER := 0; BEGIN
  INSERT INTO bot_sessions (phone, shop_id, role, state, context, bill_id, expires_at)
  VALUES ('+923000000103', pg_temp.id('shop1'), 'customer', 'waiting_change_text', '{"asked": "what_to_change"}',
          pg_temp.id('B_sana'), now() + interval '30 minutes');
  BEGIN INSERT INTO bot_sessions (phone) VALUES ('+923000000103'); EXCEPTION WHEN unique_violation THEN n := n + 1; END;
  BEGIN INSERT INTO bot_sessions (phone, bill_id) VALUES ('+923000000201', pg_temp.id('B1')); EXCEPTION WHEN check_violation THEN n := n + 1; END;
  BEGIN INSERT INTO bot_sessions (phone, shop_id, bill_id) VALUES ('+923000000202', pg_temp.id('shop2'), pg_temp.id('B1'));
        EXCEPTION WHEN foreign_key_violation THEN n := n + 1; END;
  BEGIN INSERT INTO bot_sessions (phone, state) VALUES ('+923000000203', 'Waiting PIN!'); EXCEPTION WHEN check_violation THEN n := n + 1; END;
  IF n <> 4 THEN RAISE EXCEPTION 'TEST FAILED: only % of 4 refused', n; END IF;
  RAISE NOTICE 'PASS T39: one session per number; bill needs shop; no other shop''s bill; state like waiting_pin';
END $$;

-- ===== v1.3 tests (Hannan): brand and model on lines, payment details copy, shop phone, message costs =====

-- T40. Brand and model are copied onto each line by themselves; picking a product for an unknown item fills them.
DO $$ DECLARE b BIGINT; r RECORD; BEGIN
  SELECT brand, model INTO r FROM bill_items WHERE bill_id = pg_temp.id('B1') AND line_no = 1;
  IF r.brand IS DISTINCT FROM 'Alpha' OR r.model IS DISTINCT FROM 'AC-18INV' THEN RAISE EXCEPTION 'TEST FAILED: % %', r.brand, r.model; END IF;
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('sana'));
  INSERT INTO bill_items (shop_id, bill_id, line_no, description, quantity, unit_price, needs_review)
  VALUES (pg_temp.id('shop1'), b, 1, 'pedestal pankha', 1, 0, true);
  IF (SELECT model FROM bill_items WHERE bill_id = b) IS NOT NULL THEN RAISE EXCEPTION 'TEST FAILED: unknown item has a model'; END IF;
  UPDATE bill_items SET product_id = (SELECT id FROM products WHERE model = 'FN-100' AND shop_id = pg_temp.id('shop1')),
                        unit_price = 15000, needs_review = false WHERE bill_id = b;
  SELECT brand, model INTO r FROM bill_items WHERE bill_id = b;
  IF r.brand IS DISTINCT FROM 'Alpha' OR r.model IS DISTINCT FROM 'FN-100' THEN RAISE EXCEPTION 'TEST FAILED: after pick % %', r.brand, r.model; END IF;
  RAISE NOTICE 'PASS T40: line shows brand Alpha / model AC-18INV; unknown "pedestal pankha" -> FN-100 fills brand and model';
END $$;

-- T41. The bill keeps the accounts it was sent with; a counter bill gets them at Confirm.
DO $$ DECLARE b BIGINT; old_acc JSONB; BEGIN
  old_acc := (SELECT payment_details FROM bills WHERE id = pg_temp.id('B_sana'));
  IF jsonb_array_length(old_acc) <> 2 THEN RAISE EXCEPTION 'TEST FAILED: not copied at send'; END IF;
  UPDATE shops SET payment_details = '[{"method": "easypaisa", "account_title": "ABC Traders (DEMO)", "account_number": "DEMO-EP-0002"}]'
  WHERE id = pg_temp.id('shop1');
  IF (SELECT payment_details FROM bills WHERE id = pg_temp.id('B_sana')) <> old_acc THEN RAISE EXCEPTION 'TEST FAILED: old invoice changed'; END IF;
  b := pg_temp.new_bill(pg_temp.id('shop1'), pg_temp.id('usman'));
  PERFORM pg_temp.add_line(b, pg_temp.id('lite'), 1, 6);
  PERFORM confirm_bill(pg_temp.id('shop1'), b);
  IF (SELECT payment_details -> 0 ->> 'method' FROM bills WHERE id = b) IS DISTINCT FROM 'easypaisa' THEN RAISE EXCEPTION 'TEST FAILED: counter bill'; END IF;
  RAISE NOTICE 'PASS T41: sent invoice keeps its 2 old accounts after the shop changes them; counter bill copies the new one at Confirm';
END $$;

-- T42. The shop's own phone number is checked.
DO $$ BEGIN
  IF (SELECT phone FROM shops WHERE id = pg_temp.id('shop1')) IS DISTINCT FROM '+924200000001' THEN RAISE EXCEPTION 'TEST FAILED: demo phone'; END IF;
  BEGIN
    UPDATE shops SET phone = '0300-1234567' WHERE id = pg_temp.id('shop1');
    RAISE EXCEPTION 'TEST FAILED: bad phone accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T42: shop phone +924200000001; "0300-1234567" refused (use +92...)';
  END;
END $$;

-- T43. Message cost = Meta's USD price x our rupee rate, only when charged AND delivered.
DO $$ DECLARE r RECORD; BEGIN
  INSERT INTO message_log (shop_id, direction, wa_message_id, counterpart_phone, message_type, template_name,
                           pricing_type, pricing_category, status, created_at) VALUES
    (pg_temp.id('shop1'), 'out', 'DEMO-WA-101', '+923000000103', 'template', 'invoice', 'regular', 'utility', 'delivered', '2026-12-07 15:00+05'),
    (pg_temp.id('shop1'), 'out', 'DEMO-WA-102', '+923000000103', 'template', 'invoice', 'regular', 'utility', 'failed',    '2026-12-07 15:01+05'),
    (pg_temp.id('shop1'), 'out', 'DEMO-WA-103', '+923000000103', 'text',     NULL, 'free_customer_service', 'service', 'read', '2026-12-07 15:02+05'),
    (pg_temp.id('shop1'), 'out', 'DEMO-WA-104', '+923000000103', 'template', 'otp', 'regular', 'authentication', 'delivered', '2026-12-07 15:03+05');
  SELECT price_usd, usd_to_pkr, cost_pkr, is_billable INTO r FROM message_log WHERE wa_message_id = 'DEMO-WA-101';
  IF r.price_usd <> 0.0150 OR r.usd_to_pkr <> 280 OR r.cost_pkr <> 4.20 OR NOT r.is_billable THEN RAISE EXCEPTION 'TEST FAILED: delivered %', r; END IF;
  IF (SELECT cost_pkr FROM message_log WHERE wa_message_id = 'DEMO-WA-102') <> 0 THEN RAISE EXCEPTION 'TEST FAILED: failed message charged'; END IF;
  SELECT cost_pkr, is_billable INTO r FROM message_log WHERE wa_message_id = 'DEMO-WA-103';
  IF r.cost_pkr <> 0 OR r.is_billable THEN RAISE EXCEPTION 'TEST FAILED: free reply charged'; END IF;
  -- a new rate from January does not change December's cost
  INSERT INTO whatsapp_rates (valid_from, category, price_usd, usd_to_pkr) VALUES ('2027-01-01', 'utility', 0.0200, 285);
  UPDATE message_log SET pricing_type = 'regular' WHERE wa_message_id = 'DEMO-WA-101';
  IF (SELECT cost_pkr FROM message_log WHERE wa_message_id = 'DEMO-WA-101') <> 4.20 THEN RAISE EXCEPTION 'TEST FAILED: old cost changed'; END IF;
  RAISE NOTICE 'PASS T43: delivered invoice 0.0150 x 280 = Rs 4.20; failed = 0; free reply = 0; January rate does not change December';
END $$;

-- T44. The monthly counter adds up, and shows charged messages that have no rate yet.
DO $$ DECLARE r RECORD; BEGIN
  SELECT * INTO r FROM message_usage_monthly WHERE shop_id = pg_temp.id('shop1') AND month = '2026-12-01';
  IF r.messages_out <> 4 OR r.billable_delivered <> 2 OR r.billable_without_rate <> 1 OR r.cost_pkr <> 4.20 THEN
    RAISE EXCEPTION 'TEST FAILED: %', r; END IF;
  BEGIN
    INSERT INTO whatsapp_rates (valid_from, category, price_usd, usd_to_pkr) VALUES ('2026-10-01', 'utility', 0.0160, 280);
    RAISE EXCEPTION 'TEST FAILED: duplicate rate accepted';
  EXCEPTION WHEN unique_violation THEN NULL; END;
  RAISE NOTICE 'PASS T44: December: 4 sent, 2 charged and delivered, 1 without a rate (authentication), cost Rs 4.20; one rate per category and date';
END $$;

ROLLBACK;
