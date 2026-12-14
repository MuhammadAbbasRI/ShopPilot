-- ShopPilot DEMO data (ALL INVENTED). Never load this into a real shop's database.
-- Run after migrations 0001 and 0002. Loaded by: python -m app.seed_demo

-- =====================================================================
-- DEMO DATA (ALL INVENTED: shops, brands, models, prices, warranty rules,
-- discounts and stock. Nothing comes from a real shop's documents.)
-- =====================================================================
INSERT INTO shops (name, city) VALUES
    ('ABC Traders (DEMO)', 'Lahore'),
    ('XYZ Electronics (DEMO)', 'Lahore');


INSERT INTO brands (name) VALUES
    ('Alpha'), ('Beta'), ('Gamma'), ('Delta'), ('Sigma');

-- Warranty rules (INVENTED for the demo). Months, not years: some warranties are 6 or 18 months.
INSERT INTO warranty_policies (brand_id, category_id, name, general_months, part_warranties, source, is_confirmed)
SELECT b.id, c.id, v.name, v.general_months, v.parts::jsonb, v.source, v.confirmed
FROM (VALUES
    ('Beta', 'Washing Machine', 'Automatic washing machine', 12,
     '[{"part":"motor","months":60},{"part":"PCB kit","months":24}]', 'Demo rule (invented)', true),
    ('Beta', 'Washing Machine', 'Washing machine (semi automatic)', 12,
     '[{"part":"wash motor","months":60}]', 'Demo rule (invented)', true),
    ('Beta', 'Washing Machine', 'Spinner', 12,
     '[{"part":"motor","months":36}]', 'Demo rule (invented)', true),
    ('Beta', 'Water Heater', 'Electric water heater', 12,
     '[{"part":"thermostat","months":6}]', 'Demo rule (invented)', true),
    ('Delta', 'Small Appliance', 'Home appliances', 12,
     '[]', 'Demo rule (invented)', true),
    ('Sigma', 'Air Conditioner', 'Air conditioner', 36,
     '[{"part":"compressor","months":120}]', 'Demo rule (invented), not yet checked', false),
    ('Alpha', 'Air Conditioner', 'Split AC', NULL,
     '[{"part":"compressor","months":120}]', 'Demo rule (invented): general period still unknown', false)
) AS v(brand, category, name, general_months, parts, source, confirmed)
JOIN brands b     ON b.name = v.brand
JOIN categories c ON c.name = v.category;

-- Products for demo shop 1. Each row shows one design lesson.
INSERT INTO products (shop_id, category_id, brand_id, model, variant, display_name, unit, colour, specs,
                      retail_price, tax_rate_pct, price_list_date, price_source,
                      stock_qty, low_stock_threshold, track_serial, warranty_policy_id, item_type)
SELECT (SELECT id FROM shops WHERE name = 'ABC Traders (DEMO)'),
       c.id, b.id, v.model, v.variant, v.display_name, v.unit, v.colour, v.specs::jsonb,
       v.price, v.tax, v.list_date::date, v.source, v.stock, v.low_at, v.serial,
       (SELECT w.id FROM warranty_policies w WHERE w.brand_id = b.id AND w.category_id = c.id AND w.name = v.policy),
       v.item_type
FROM (VALUES
  -- Lesson: AC is sold as a "set"; ton comes from specs.
  ('Air Conditioner','Alpha','AC-18INV','', 'Alpha AC-18INV Inverter AC 1.5 Ton','set',NULL,
   '{"capacity_ton":1.5,"type":"split","inverter":true,"heat_and_cool":true}', 150000.00, 18, '2026-11-01','Demo price list (invented)', 4, 2, true, 'Split AC','goods'),
  -- Lesson: the SAME model code WM-100 is three different products -> variant tells them apart.
  ('Washing Machine','Beta','WM-100','Deluxe 10 kg','Beta WM-100 Twin Tub 10 kg (Deluxe)','piece',NULL,
   '{"capacity_kg":10,"type":"washer"}', 30000.00, 18, '2026-11-01','Demo price list (invented)', 2, 1, true, 'Washing machine (semi automatic)','goods'),
  ('Washing Machine','Beta','WM-100','10 kg','Beta WM-100 Twin Tub 10 kg','piece',NULL,
   '{"capacity_kg":10,"type":"washer"}', 28000.00, 18, '2026-11-01','Demo price list (invented)', 0, 1, true, 'Washing machine (semi automatic)','goods'),
  ('Washing Machine','Beta','WM-100','Lite 8 kg','Beta WM-100 Lite 8 kg','piece',NULL,
   '{"capacity_kg":8,"type":"washer"}', 24000.00, 18, '2026-11-01','Demo price list (invented)', 1, 1, true, 'Washing machine (semi automatic)','goods'),
  -- Lesson: colour changes the price -> colour is part of the variant.
  ('Washing Machine','Beta','WM-140A','White','Beta WM-140A Automatic 14 kg (White)','piece','White',
   '{"capacity_kg":14,"type":"fully automatic","inverter":true}', 95000.00, 18, '2026-11-01','Demo price list (invented)', 3, 1, true, 'Automatic washing machine','goods'),
  ('Washing Machine','Beta','WM-140A','Black','Beta WM-140A Automatic 14 kg (Black)','piece','Black',
   '{"capacity_kg":14,"type":"fully automatic","inverter":true}', 100000.00, 18, '2026-11-01','Demo price list (invented)', 1, 1, true, 'Automatic washing machine','goods'),
  -- Lesson: tax is not always 18% (demo: this fan is taxed at 25%).
  ('Electric Fan','Alpha','FN-100','', 'Alpha FN-100 Electric Fan','piece',NULL,
   '{}', 15000.00, 25, '2026-11-01','Demo price list (invented)', 6, 2, false, NULL,'goods'),
  -- Lesson: stock not counted yet = NULL, not 0.
  ('LED TV','Gamma','TV-43Q','', 'Gamma TV-43Q 43 inch QLED TV','piece',NULL,
   '{"screen_inch":43,"resolution":"2K"}', 80000.00, 18, '2026-11-01','Demo price list (invented)', NULL, 1, true, NULL,'goods')
) AS v(category, brand, model, variant, display_name, unit, colour, specs, price, tax, list_date, source,
       stock, low_at, serial, policy, item_type)
JOIN categories c ON c.name = v.category
JOIN brands b     ON b.name = v.brand;

-- Lesson: a service is a bill line with no stock and no brand.
INSERT INTO products (shop_id, category_id, brand_id, model, display_name, unit, item_type, retail_price, tax_rate_pct,
                      tax_on_retail_price)
SELECT (SELECT id FROM shops WHERE name = 'ABC Traders (DEMO)'),
       id, NULL, 'SERVICE-AC-INSTALL', 'AC installation (DEMO price)', 'job', 'service', 5000.00, 0, false
FROM categories WHERE name = 'Service';

-- Names customers use (for the AI product matcher).
INSERT INTO product_aliases (shop_id, product_id, alias)
SELECT p.shop_id, p.id, a.alias
FROM products p
JOIN (VALUES
    ('AC-18INV', 'dedh ton alpha'), ('AC-18INV', '1.5 ton inverter'),
    ('TV-43Q', '43 inch LED'), ('TV-43Q', 'Gamma LED 43'),
    ('FN-100', 'pankha')
) AS a(model, alias) ON a.model = p.model
WHERE p.shop_id = (SELECT id FROM shops WHERE name = 'ABC Traders (DEMO)');

-- Demo stock is loaded the proper way: as a first physical count (an 'opening' stock movement),
-- so every number has a history. Products are inserted as "not counted", then counted.
CREATE TEMP TABLE demo_opening AS SELECT shop_id, id, stock_qty FROM products WHERE stock_qty IS NOT NULL;
UPDATE products SET stock_qty = NULL WHERE id IN (SELECT id FROM demo_opening);
INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, reason)
SELECT shop_id, id, 'opening', stock_qty, 'Opening stock loaded with the catalogue' FROM demo_opening ORDER BY id;
DROP TABLE demo_opening;

-- =====================================================================
-- DEMO DATA (invented people and numbers; safe to share)
-- =====================================================================
UPDATE shops SET
    plan = 'retail', monthly_bill_limit = NULL,
    default_discount_regular_pct = 4, default_discount_shop_pct = 6,
    phone = '+924200000001',
    payment_details = '[{"method": "bank_transfer", "bank_name": "Demo Bank (DEMO)", "account_title": "ABC Traders (DEMO)", "account_number": "DEMO-0000-0001"},
                        {"method": "jazzcash", "account_title": "ABC Traders (DEMO)", "account_number": "DEMO-JC-0001"}]',
    is_demo = true
WHERE name = 'ABC Traders (DEMO)';

UPDATE shops SET is_demo = true WHERE name = 'XYZ Electronics (DEMO)';

INSERT INTO users (shop_id, name, phone, password_hash, role)
SELECT id, 'Demo Owner', '+923000000001', 'DEMO-NOT-A-REAL-HASH', 'owner'
FROM shops WHERE name = 'ABC Traders (DEMO)';

INSERT INTO customers (shop_id, name, customer_type, business_name, phone, area)
SELECT s.id, v.name, v.type, v.business, v.phone, v.area
FROM shops s,
     (VALUES ('Bilal Ahmed (DEMO)',  'regular', NULL,                       '+923000000101', 'Model Town'),
             ('Usman Raza (DEMO)',   'shop',    'Raza Electronics (DEMO)',  '+923000000102', 'Anarkali'),
             ('Sana Iqbal (DEMO)',   'regular', NULL,                       '+923000000103', 'Johar Town'))
     AS v(name, type, business, phone, area)
WHERE s.name = 'ABC Traders (DEMO)';

INSERT INTO whatsapp_consents (shop_id, customer_id, phone, status, method, note)
SELECT shop_id, id, phone, 'opted_in', 'contact_card', 'Shared contact card at the counter (DEMO)'
FROM customers WHERE phone IS NOT NULL;

