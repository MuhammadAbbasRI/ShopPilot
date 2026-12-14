-- =====================================================================
-- ShopPilot database, PART 1: shops (minimal), categories, brands,
-- warranty_policies, products, product_aliases
-- Database: PostgreSQL 16
-- Author: Muhammad Ali Khan (Database and backend), 4 Dec 2026
--
-- How to run: on a NEW, EMPTY database, with psql (not pgAdmin):
--   createdb -U postgres shoppilot_dev
--   psql -U postgres -d shoppilot_dev -f shoppilot_schema_part1.sql
-- Needs PostgreSQL 15 or newer (16 recommended).
-- This file is the DESIGN reference. In the real backend (Week 2) the same
-- tables are created by Alembic migrations.
--
-- All sample rows at the bottom are INVENTED demo data: shops, brands, models,
-- prices and warranty rules. No real customer, invoice or cost data is in this file.
-- Version 0.2 (12 Dec 2026): tax on retail price, cost tax kept separate.
-- =====================================================================

-- pg_trgm lets us search "dedh ton alpha" quickly with ILIKE / similarity.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------------------------------------------------------------------
-- 1. shops  (minimal today; more columns are added in Part 2)
--    One row per shop that uses ShopPilot.
-- ---------------------------------------------------------------------
CREATE TABLE shops (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT        NOT NULL,
    city        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 2. categories  (one shared list for all shops)
--    spec_keys = which extra details products of this category use,
--    so every AC is described with the same words.
-- ---------------------------------------------------------------------
CREATE TABLE categories (
    id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                  TEXT    NOT NULL UNIQUE,
    default_unit          TEXT    NOT NULL DEFAULT 'piece'
                          CHECK (default_unit IN ('piece', 'set', 'pair', 'box', 'dozen', 'metre', 'job')),
    track_serial_default  BOOLEAN NOT NULL DEFAULT false,
    spec_keys             TEXT[]  NOT NULL DEFAULT '{}',
    -- v1.2: the type of each spec, so the dashboard can build the form and bad values are refused.
    -- {"capacity_ton": {"type": "number", "unit": "ton"}, "inverter": {"type": "boolean"},
    --  "type": {"type": "text", "examples": ["split", "window"]}}. "examples" are suggestions only.
    spec_types            JSONB   NOT NULL DEFAULT '{}'
                          CHECK (jsonb_typeof(spec_types) = 'object' AND spec_types ?& spec_keys)
);

-- ---------------------------------------------------------------------
-- 3. brands  (one shared list for all shops)
-- ---------------------------------------------------------------------
CREATE TABLE brands (
    id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name  TEXT NOT NULL
);
-- "Sigma" and "sigma" must not become two brands.
CREATE UNIQUE INDEX brands_name_lower_uq ON brands (lower(name));

-- ---------------------------------------------------------------------
-- 4. warranty_policies  (a brand's warranty for one type of product)
--    general_months NULL = not known yet (not the same as 0 months).
--    part_warranties example: [{"part": "motor", "months": 120}]
-- ---------------------------------------------------------------------
CREATE TABLE warranty_policies (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brand_id         BIGINT  NOT NULL REFERENCES brands (id),
    category_id      BIGINT  NOT NULL REFERENCES categories (id),
    name             TEXT    NOT NULL,
    general_months   INTEGER CHECK (general_months >= 0),
    part_warranties  JSONB   NOT NULL DEFAULT '[]'
                     CHECK (jsonb_typeof(part_warranties) = 'array'),
    source           TEXT    NOT NULL,
    is_confirmed     BOOLEAN NOT NULL DEFAULT false,
    CONSTRAINT warranty_policies_uq UNIQUE (brand_id, category_id, name),
    -- Lets products check that the warranty rule is for the SAME brand and category.
    CONSTRAINT warranty_policies_id_brand_cat_uq UNIQUE (id, brand_id, category_id)
);

-- ---------------------------------------------------------------------
-- 5. products  (each shop's own catalogue, prices and stock)
-- ---------------------------------------------------------------------
CREATE TABLE products (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT        NOT NULL REFERENCES shops (id),
    category_id         BIGINT        NOT NULL REFERENCES categories (id),
    brand_id            BIGINT        REFERENCES brands (id),        -- NULL for services / unbranded
    model               TEXT          NOT NULL                       -- as the company writes it
                        CHECK (model <> '' AND model = btrim(model)),  -- not empty, no spaces at the ends
    variant             TEXT          NOT NULL DEFAULT ''            -- series / size / colour that makes it different
                        CHECK (variant = btrim(variant)),
    display_name        TEXT          NOT NULL                       -- the words printed on the bill
                        CHECK (btrim(display_name) <> ''),
    item_type           TEXT          NOT NULL DEFAULT 'goods'
                        CHECK (item_type IN ('goods', 'service')),
    unit                TEXT          NOT NULL DEFAULT 'piece'
                        CHECK (unit IN ('piece', 'set', 'pair', 'box', 'dozen', 'metre', 'job')),
    colour              TEXT,
    specs               JSONB         NOT NULL DEFAULT '{}'
                        CHECK (jsonb_typeof(specs) = 'object'),

    -- Prices. Selling price and discount are NOT here: they belong to each bill line.
    retail_price        NUMERIC(12,2) NOT NULL CHECK (retail_price > 0),  -- company MRP / retail price
    price_includes_tax  BOOLEAN       NOT NULL DEFAULT true,
    tax_rate_pct        NUMERIC(5,2)  NOT NULL DEFAULT 18
                        CHECK (tax_rate_pct >= 0 AND tax_rate_pct <= 100),
    wholesale_price     NUMERIC(12,2) CHECK (wholesale_price > 0),        -- optional fixed price for shop customers
    -- Third Schedule goods: the company pays sales tax on the printed retail price, so the tax
    -- inside a sale is worked out on the retail price BEFORE any discount. false = on the price paid.
    tax_on_retail_price BOOLEAN       NOT NULL DEFAULT true,
    -- PRIVATE cost, per unit. Tax is kept separate from the cost (v0.2):
    cost_price          NUMERIC(12,2) CHECK (cost_price >= 0),            -- after the company's discount, WITHOUT sales tax
    cost_sales_tax      NUMERIC(12,2) CHECK (cost_sales_tax >= 0),        -- sales tax the shop paid on it
    price_list_date     DATE,
    price_source        TEXT,

    -- Stock. NULL = not counted yet (unknown). 0 = none in the shop.
    -- It may go below 0: the sale really happened, so we record it and show a warning
    -- that a purchase was not entered.
    stock_qty           INTEGER,
    low_stock_threshold INTEGER       CHECK (low_stock_threshold >= 0),
    track_serial        BOOLEAN       NOT NULL DEFAULT false,
    warranty_policy_id  BIGINT        REFERENCES warranty_policies (id),

    is_active           BOOLEAN       NOT NULL DEFAULT true,               -- hide old models, never delete them
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),

    -- Lets other tables point to "this product IN this shop" (keeps shops separate).
    CONSTRAINT products_shop_id_id_uq UNIQUE (shop_id, id),
    -- A service (installation, delivery) has no stock and no serial number.
    CONSTRAINT products_service_has_no_stock
        CHECK (item_type = 'goods' OR (stock_qty IS NULL AND track_serial = false)),
    -- A fixed wholesale price above the retail price is a typing mistake.
    CONSTRAINT products_wholesale_not_above_retail
        CHECK (wholesale_price IS NULL OR wholesale_price <= retail_price),
    -- The warranty rule must be for this product's own brand and category.
    -- (Checked when brand and warranty are both filled; the plain FK above checks the rest.)
    CONSTRAINT products_warranty_matches_fk
        FOREIGN KEY (warranty_policy_id, brand_id, category_id)
        REFERENCES warranty_policies (id, brand_id, category_id)
);

-- One shop cannot have the same brand + model + variant twice.
-- lower(): "AC-18INV" and "ac-18inv" count as the same product.
-- NULLS NOT DISTINCT: two service rows with no brand also count as the same.
CREATE UNIQUE INDEX products_unique_per_shop
    ON products (shop_id, brand_id, lower(model), lower(variant)) NULLS NOT DISTINCT;

-- Indexes = ready-made search lists for the searches we do most.
CREATE INDEX products_shop_category_idx ON products (shop_id, category_id);
CREATE INDEX products_shop_brand_idx    ON products (shop_id, brand_id);
-- Fast search by any part of the name or model ("18pith", "dedh ton").
CREATE INDEX products_search_trgm_idx   ON products
    USING gin (lower(display_name || ' ' || model) gin_trgm_ops);
-- Fast low-stock list: only rows that are counted and at or below their alert level.
CREATE INDEX products_low_stock_idx     ON products (shop_id)
    WHERE stock_qty IS NOT NULL
      AND low_stock_threshold IS NOT NULL
      AND stock_qty <= low_stock_threshold;

-- Keep updated_at correct automatically on every change.
CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER products_set_updated_at
    BEFORE UPDATE ON products
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- v1.2: every spec must be one the category knows, with the right kind of value:
-- number (more than 0), boolean (true/false) or text (not empty).
CREATE FUNCTION products_check_specs() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_types JSONB; k TEXT; v JSONB; t TEXT;
BEGIN
    IF jsonb_typeof(NEW.specs) IS DISTINCT FROM 'object' THEN
        RETURN NEW;                                  -- the table's own CHECK refuses it with a clear error
    END IF;
    SELECT spec_types INTO v_types FROM categories WHERE id = NEW.category_id;
    FOR k, v IN SELECT key, value FROM jsonb_each(NEW.specs) LOOP
        t := v_types -> k ->> 'type';
        IF t IS NULL THEN
            RAISE EXCEPTION 'spec "%" is not used by this category', k USING ERRCODE = 'check_violation';
        ELSIF t = 'number'  AND NOT (jsonb_typeof(v) = 'number' AND v::numeric > 0) THEN
            RAISE EXCEPTION 'spec "%" must be a number more than 0', k USING ERRCODE = 'check_violation';
        ELSIF t = 'boolean' AND jsonb_typeof(v) <> 'boolean' THEN
            RAISE EXCEPTION 'spec "%" must be true or false', k USING ERRCODE = 'check_violation';
        ELSIF t = 'text'    AND NOT (jsonb_typeof(v) = 'string' AND btrim(v #>> '{}') <> '') THEN
            RAISE EXCEPTION 'spec "%" must be text', k USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
    RETURN NEW;
END; $$;
CREATE TRIGGER products_check_specs
    BEFORE INSERT OR UPDATE OF specs, category_id ON products
    FOR EACH ROW EXECUTE FUNCTION products_check_specs();

-- v1.2: one place that decides the stock status shown everywhere (dashboard, bot, API).
-- not_tracked = service; unknown = never counted; out = 0 or less; low = at or below the alert level.
CREATE VIEW product_stock_status AS
SELECT shop_id, id AS product_id,
       CASE WHEN item_type = 'service' THEN 'not_tracked'
            WHEN stock_qty IS NULL     THEN 'unknown'
            WHEN stock_qty <= 0        THEN 'out'
            WHEN low_stock_threshold IS NOT NULL AND stock_qty <= low_stock_threshold THEN 'low'
            ELSE 'ok' END AS stock_status
FROM products;

-- ---------------------------------------------------------------------
-- 6. product_aliases  (other names customers use: "dedh ton", "D/F")
--    The (shop_id, product_id) foreign key makes it impossible to attach
--    one shop's alias to another shop's product.
-- ---------------------------------------------------------------------
CREATE TABLE product_aliases (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id     BIGINT NOT NULL,
    product_id  BIGINT NOT NULL,
    alias       TEXT   NOT NULL CHECK (alias <> '' AND alias = btrim(alias)),
    CONSTRAINT product_aliases_product_fk
        FOREIGN KEY (shop_id, product_id) REFERENCES products (shop_id, id) ON DELETE CASCADE
);
-- "dedh ton" and "Dedh Ton" count as the same alias for one product.
CREATE UNIQUE INDEX product_aliases_uq ON product_aliases (product_id, lower(alias));
CREATE INDEX product_aliases_search_trgm_idx ON product_aliases
    USING gin (lower(alias) gin_trgm_ops);
CREATE INDEX product_aliases_shop_idx ON product_aliases (shop_id);


-- =====================================================================
-- DEMO DATA (ALL INVENTED: shops, brands, models, prices, warranty rules,
-- discounts and stock. Nothing comes from a real shop's documents.)
-- =====================================================================
INSERT INTO shops (name, city) VALUES
    ('ABC Traders (DEMO)', 'Lahore'),
    ('XYZ Electronics (DEMO)', 'Lahore');

INSERT INTO categories (name, default_unit, track_serial_default, spec_keys, spec_types) VALUES
    ('Air Conditioner', 'set', true, '{capacity_ton,type,inverter,t3,heat_and_cool}',
     '{"capacity_ton":{"type":"number","unit":"ton"},"type":{"type":"text","examples":["split","window","portable","floor standing"]},"inverter":{"type":"boolean"},"t3":{"type":"boolean"},"heat_and_cool":{"type":"boolean"}}'),
    ('Refrigerator', 'piece', true, '{capacity_litres,doors,inverter}',
     '{"capacity_litres":{"type":"number","unit":"litre"},"doors":{"type":"number","unit":"doors"},"inverter":{"type":"boolean"}}'),
    ('Deep Freezer', 'piece', true, '{capacity_litres,inverter}',
     '{"capacity_litres":{"type":"number","unit":"litre"},"inverter":{"type":"boolean"}}'),
    ('Washing Machine', 'piece', true, '{capacity_kg,type,inverter}',
     '{"capacity_kg":{"type":"number","unit":"kg"},"type":{"type":"text","examples":["washer","twin tub","semi automatic","fully automatic","spinner"]},"inverter":{"type":"boolean"}}'),
    ('LED TV', 'piece', true, '{screen_inch,resolution,smart}',
     '{"screen_inch":{"type":"number","unit":"inch"},"resolution":{"type":"text","examples":["HD","FHD","2K","4K"]},"smart":{"type":"boolean"}}'),
    ('Microwave Oven', 'piece', true, '{capacity_litres,type}',
     '{"capacity_litres":{"type":"number","unit":"litre"},"type":{"type":"text","examples":["solo","grill","convection"]}}'),
    ('Water Dispenser', 'piece', true, '{type}',
     '{"type":{"type":"text","examples":["2 taps","3 taps","with fridge"]}}'),
    ('Water Heater', 'piece', true, '{capacity_litres,capacity_gallons,fuel}',
     '{"capacity_litres":{"type":"number","unit":"litre"},"capacity_gallons":{"type":"number","unit":"gallon"},"fuel":{"type":"text","examples":["electric","gas","electric and gas"]}}'),
    ('Room Heater', 'piece', false, '{type,power_watts}',
     '{"type":{"type":"text","examples":["halogen","oil","fan","gas"]},"power_watts":{"type":"number","unit":"W"}}'),
    ('Air Cooler', 'piece', true, '{capacity_litres}',
     '{"capacity_litres":{"type":"number","unit":"litre"}}'),
    ('Electric Fan', 'piece', false, '{type,size_inch}',
     '{"type":{"type":"text","examples":["ceiling","pedestal","bracket","table","exhaust"]},"size_inch":{"type":"number","unit":"inch"}}'),
    ('Air Purifier', 'piece', false, '{}',
     '{}'),
    ('Hood', 'piece', true, '{}',
     '{}'),
    ('Hob', 'piece', true, '{burners}',
     '{"burners":{"type":"number","unit":"burners"}}'),
    ('Built-in Oven', 'piece', true, '{}',
     '{}'),
    ('Dishwasher', 'piece', true, '{}',
     '{}'),
    ('Small Appliance', 'piece', false, '{type,power_watts}',
     '{"type":{"type":"text","examples":["juicer","blender","grinder","iron","kettle"]},"power_watts":{"type":"number","unit":"W"}}'),
    ('Accessory', 'piece', false, '{}',
     '{}'),
    ('Service', 'job', false, '{}',
     '{}');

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
