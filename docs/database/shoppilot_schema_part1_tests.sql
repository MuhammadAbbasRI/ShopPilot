-- =====================================================================
-- Tests for ShopPilot schema PART 1.
-- Run AFTER shoppilot_schema_part1.sql:
--   psql -d shoppilot_dev -f shoppilot_schema_part1_tests.sql
-- Run on a FRESH database built from the schema file (tests use demo shop ids 1 and 2).
-- Every test prints "PASS ...". Any failure stops with "TEST FAILED".
-- Everything runs inside a transaction that is rolled back at the end,
-- so the tests leave no changes behind.
-- =====================================================================
\set ON_ERROR_STOP on
BEGIN;

-- T1. The same brand + model + variant twice in one shop is refused.
DO $$ BEGIN
  BEGIN
    INSERT INTO products (shop_id, category_id, brand_id, model, variant, display_name, retail_price)
    SELECT 1, category_id, brand_id, model, variant, 'duplicate', 1000 FROM products WHERE model = 'AC-18INV';
    RAISE EXCEPTION 'TEST FAILED: duplicate product accepted';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS T1: duplicate product refused';
  END;
END $$;

-- T2. The same model in ANOTHER shop is allowed (each shop has its own catalogue).
DO $$ BEGIN
  INSERT INTO products (shop_id, category_id, brand_id, model, variant, display_name, retail_price)
  SELECT 2, category_id, brand_id, model, variant, display_name, retail_price FROM products WHERE model = 'AC-18INV';
  RAISE NOTICE 'PASS T2: same model allowed in a second shop';
END $$;

-- T3. Three WM-100 rows exist side by side because their variant differs.
DO $$ BEGIN
  IF (SELECT count(*) FROM products WHERE shop_id = 1 AND model = 'WM-100') <> 3 THEN
    RAISE EXCEPTION 'TEST FAILED: expected 3 WM-100 rows';
  END IF;
  RAISE NOTICE 'PASS T3: 3 different WM-100 products in one shop';
END $$;

-- T4. A price of 0 is refused.
DO $$ BEGIN
  BEGIN
    UPDATE products SET retail_price = 0 WHERE model = 'TV-43Q';
    RAISE EXCEPTION 'TEST FAILED: price 0 accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T4: price 0 refused';
  END;
END $$;

-- T5. A tax rate of 150% is refused.
DO $$ BEGIN
  BEGIN
    UPDATE products SET tax_rate_pct = 150 WHERE model = 'TV-43Q';
    RAISE EXCEPTION 'TEST FAILED: tax 150 accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T5: tax 150%% refused';
  END;
END $$;

-- T6. A service item with stock is refused.
DO $$ BEGIN
  BEGIN
    UPDATE products SET stock_qty = 5 WHERE item_type = 'service';
    RAISE EXCEPTION 'TEST FAILED: service with stock accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T6: service item cannot have stock';
  END;
END $$;

-- T7. A wholesale price above the retail price is refused.
DO $$ BEGIN
  BEGIN
    UPDATE products SET wholesale_price = retail_price + 1 WHERE model = 'TV-43Q';
    RAISE EXCEPTION 'TEST FAILED: wholesale above retail accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T7: wholesale above retail refused';
  END;
END $$;

-- T8. specs must be an object like {"capacity_ton": 1.5}, not a list.
DO $$ BEGIN
  BEGIN
    UPDATE products SET specs = '[1,2]' WHERE model = 'TV-43Q';
    RAISE EXCEPTION 'TEST FAILED: specs list accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T8: specs must be an object';
  END;
END $$;

-- T9. Shop 2 cannot attach an alias to shop 1's product.
DO $$ BEGIN
  BEGIN
    INSERT INTO product_aliases (shop_id, product_id, alias)
    SELECT 2, id, 'stolen alias' FROM products WHERE shop_id = 1 AND model = 'TV-43Q';
    RAISE EXCEPTION 'TEST FAILED: cross-shop alias accepted';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS T9: alias cannot cross shops';
  END;
END $$;

-- T10. Unknown stock (NULL) stays unknown after a sale; it never turns into a fake number.
DO $$ DECLARE q INTEGER; BEGIN
  UPDATE products SET stock_qty = stock_qty - 1 WHERE model = 'TV-43Q' RETURNING stock_qty INTO q;
  IF q IS NOT NULL THEN RAISE EXCEPTION 'TEST FAILED: unknown stock became %', q; END IF;
  RAISE NOTICE 'PASS T10: unknown stock stays unknown after a sale';
END $$;

-- T11. Counted stock goes down; selling past 0 is recorded as negative (a warning, not a refusal).
DO $$ DECLARE q INTEGER; BEGIN
  UPDATE products SET stock_qty = stock_qty - 1
  WHERE model = 'WM-100' AND variant = '10 kg' RETURNING stock_qty INTO q;
  IF q <> -1 THEN RAISE EXCEPTION 'TEST FAILED: expected -1, got %', q; END IF;
  RAISE NOTICE 'PASS T11: stock 0 - 1 = -1 (shown as a warning)';
END $$;

-- T12. The low-stock list finds counted items at or below their alert level, and skips unknown stock.
DO $$ DECLARE n INTEGER; BEGIN
  SELECT count(*) INTO n FROM products
  WHERE shop_id = 1 AND stock_qty IS NOT NULL AND low_stock_threshold IS NOT NULL
    AND stock_qty <= low_stock_threshold;
  -- WM-100 Lite (1<=1), WM-140A Black (1<=1), WM-100 10 kg (-1<=1 after T11). Not the Gamma TV (NULL).
  IF n <> 3 THEN RAISE EXCEPTION 'TEST FAILED: expected 3 low-stock items, got %', n; END IF;
  RAISE NOTICE 'PASS T12: low-stock list = 3 items, unknown stock skipped';
END $$;

-- T13. The trigger really sets updated_at: try to write an old date, the trigger replaces it.
DO $$ DECLARE ts TIMESTAMPTZ; BEGIN
  UPDATE products SET updated_at = '2000-01-01' WHERE model = 'FN-100' RETURNING updated_at INTO ts;
  IF ts = '2000-01-01'::timestamptz THEN RAISE EXCEPTION 'TEST FAILED: trigger did not run'; END IF;
  RAISE NOTICE 'PASS T13: updated_at is set by the trigger';
END $$;

-- T14. Search with the trigram index finds "dedh ton" through the alias table.
DO $$ DECLARE m TEXT; BEGIN
  SELECT p.model INTO m FROM product_aliases a JOIN products p ON p.id = a.product_id
  WHERE a.shop_id = 1 AND lower(a.alias) LIKE '%dedh ton%';
  IF m <> 'AC-18INV' THEN RAISE EXCEPTION 'TEST FAILED: alias search returned %', m; END IF;
  RAISE NOTICE 'PASS T14: "dedh ton" finds AC-18INV';
END $$;

-- T15. Brand names are unique without caring about capital letters.
DO $$ BEGIN
  BEGIN
    INSERT INTO brands (name) VALUES ('SIGMA');
    RAISE EXCEPTION 'TEST FAILED: SIGMA accepted next to Sigma';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS T15: "SIGMA" refused because "Sigma" exists';
  END;
END $$;

-- T16. The same model typed in small letters is still a duplicate.
DO $$ BEGIN
  BEGIN
    INSERT INTO products (shop_id, category_id, brand_id, model, display_name, retail_price)
    SELECT shop_id, category_id, brand_id, lower(model), 'lowercase copy', 1000
    FROM products WHERE model = 'AC-18INV' AND shop_id = 1;
    RAISE EXCEPTION 'TEST FAILED: lowercase duplicate accepted';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS T16: "ac-18inv" refused as a duplicate';
  END;
END $$;

-- T17. A model with a space at the end is refused (it would look like a new product).
DO $$ BEGIN
  BEGIN
    INSERT INTO products (shop_id, category_id, brand_id, model, display_name, retail_price)
    SELECT shop_id, category_id, brand_id, model || ' ', 'space copy', 1000
    FROM products WHERE model = 'AC-18INV' AND shop_id = 1;
    RAISE EXCEPTION 'TEST FAILED: model with trailing space accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T17: model with extra space refused';
  END;
END $$;

-- T18. An empty model or empty display name is refused.
DO $$ BEGIN
  BEGIN
    INSERT INTO products (shop_id, category_id, model, display_name, retail_price)
    SELECT 1, id, '', '', 1000 FROM categories WHERE name = 'Accessory';
    RAISE EXCEPTION 'TEST FAILED: empty model accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T18: empty model refused';
  END;
END $$;

-- T19. An Alpha AC cannot be linked to a Beta washing-machine warranty.
DO $$ BEGIN
  BEGIN
    UPDATE products SET warranty_policy_id = (SELECT id FROM warranty_policies WHERE name = 'Spinner')
    WHERE model = 'AC-18INV' AND shop_id = 1;
    RAISE EXCEPTION 'TEST FAILED: wrong-brand warranty accepted';
  EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'PASS T19: warranty must match brand and category';
  END;
END $$;

-- T20. An alias that differs only in capital letters is a duplicate.
DO $$ BEGIN
  BEGIN
    INSERT INTO product_aliases (shop_id, product_id, alias)
    SELECT shop_id, id, 'DEDH TON ALPHA' FROM products WHERE model = 'AC-18INV' AND shop_id = 1;
    RAISE EXCEPTION 'TEST FAILED: alias case duplicate accepted';
  EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS T20: "DEDH TON ALPHA" refused, "dedh ton alpha" exists';
  END;
END $$;

-- ===== v1.2 tests: spec types and stock status =====

-- T21. A spec with the wrong kind of value is refused ("dedh" is not a number).
DO $$ BEGIN
  BEGIN
    UPDATE products SET specs = '{"capacity_ton": "dedh"}' WHERE model = 'AC-18INV';
    RAISE EXCEPTION 'TEST FAILED: text accepted for a number spec';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T21: capacity_ton must be a number';
  END;
END $$;

-- T22. A spec the category does not use is refused (a typo cannot sneak in).
DO $$ BEGIN
  BEGIN
    UPDATE products SET specs = '{"capacity_tonn": 1.5}' WHERE model = 'AC-18INV';
    RAISE EXCEPTION 'TEST FAILED: unknown spec accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T22: unknown spec "capacity_tonn" refused';
  END;
END $$;

-- T23. Numbers must be more than 0; true/false specs must be true or false; text must not be empty.
DO $$ DECLARE n INTEGER := 0; BEGIN
  BEGIN UPDATE products SET specs = '{"capacity_ton": 0}'    WHERE model = 'AC-18INV'; EXCEPTION WHEN check_violation THEN n := n + 1; END;
  BEGIN UPDATE products SET specs = '{"inverter": "yes"}'    WHERE model = 'AC-18INV'; EXCEPTION WHEN check_violation THEN n := n + 1; END;
  BEGIN UPDATE products SET specs = '{"type": " "}'          WHERE model = 'AC-18INV'; EXCEPTION WHEN check_violation THEN n := n + 1; END;
  IF n <> 3 THEN RAISE EXCEPTION 'TEST FAILED: only % of 3 refused', n; END IF;
  UPDATE products SET specs = '{"capacity_ton": 1.5, "type": "split", "inverter": true, "t3": false}' WHERE model = 'AC-18INV';
  RAISE NOTICE 'PASS T23: 0, "yes" and empty text refused; correct specs accepted';
END $$;

-- T24. A category must give a type for every spec it lists.
DO $$ BEGIN
  BEGIN
    INSERT INTO categories (name, spec_keys, spec_types) VALUES ('Test Category', '{weight_kg}', '{}');
    RAISE EXCEPTION 'TEST FAILED: spec without a type accepted';
  EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS T24: every spec key needs a type';
  END;
END $$;

-- T25. One stock status for everyone: ok, low, out, unknown (never counted), not_tracked (service).
DO $$ DECLARE r TEXT; BEGIN
  SELECT string_agg(p.model || coalesce('/' || nullif(p.variant, ''), '') || '=' || s.stock_status, ', ' ORDER BY p.id) INTO r
  FROM product_stock_status s JOIN products p ON p.id = s.product_id
  WHERE p.shop_id = (SELECT id FROM shops WHERE name = 'ABC Traders (DEMO)')
    AND (p.model IN ('AC-18INV', 'TV-43Q', 'SERVICE-AC-INSTALL') OR (p.model = 'WM-100' AND p.variant IN ('10 kg', 'Lite 8 kg')));
  IF r IS DISTINCT FROM 'AC-18INV=ok, WM-100/10 kg=out, WM-100/Lite 8 kg=low, TV-43Q=unknown, SERVICE-AC-INSTALL=not_tracked' THEN
    RAISE EXCEPTION 'TEST FAILED: %', r; END IF;
  RAISE NOTICE 'PASS T25: %', r;
END $$;

ROLLBACK;
