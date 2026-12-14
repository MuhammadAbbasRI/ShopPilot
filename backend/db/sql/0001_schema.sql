-- ShopPilot database, version 1.3 (Team Apex). Migration 0001: all tables, rules, functions and views (no data).
-- Made from the tested files shoppilot_schema_part1.sql and _part2.sql.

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
-- ShopPilot database, PART 2: shops (rest), users, customers,
-- whatsapp_consents, message_log, orders, bills, bill_items,
-- bill_item_serials, payments, khata_entries, stock_movements,
-- suppliers, purchases, purchase_items, product_price_history, audit_logs
-- + confirm_bill() and cancel_bill()
--
-- Database: PostgreSQL 16. Run AFTER shoppilot_schema_part1.sql, with psql:
--   psql -U postgres -d shoppilot_dev -f shoppilot_schema_part2.sql
-- This file is the DESIGN reference; the backend creates the same tables
-- with Alembic migrations.
-- Author: Muhammad Ali Khan (Database and backend), 4 Dec 2026
--
-- Money rule: every money column is NUMERIC(12,2) (rupees and paisa, exact).
-- Shop rule: every shop-owned table has shop_id, and links between shop-owned
-- tables use (shop_id, id) pairs, so one shop's rows can never point at
-- another shop's rows.
-- All demo rows at the bottom are INVENTED. No real customer data.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. shops: the rest of the settings
-- ---------------------------------------------------------------------
ALTER TABLE shops
    ADD COLUMN address                      TEXT,
    ADD COLUMN phone                        TEXT CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),  -- v1.3: the shop's own number, printed on invoices
    ADD COLUMN whatsapp_pin_hash            TEXT,      -- shop PIN for the shared bot number; stored hashed, never plain
    ADD COLUMN plan                         TEXT NOT NULL DEFAULT 'free'
        CHECK (plan IN ('free', 'retail', 'wholesale')),            -- v1.2: three plans (Sarab)
    ADD COLUMN monthly_bill_limit           INTEGER DEFAULT 100
        CHECK (monthly_bill_limit > 0),                -- NULL = unlimited (paid plans)
    ADD COLUMN default_discount_regular_pct NUMERIC(5,2) NOT NULL DEFAULT 0
        CHECK (default_discount_regular_pct BETWEEN 0 AND 100),
    ADD COLUMN default_discount_shop_pct    NUMERIC(5,2) NOT NULL DEFAULT 0
        CHECK (default_discount_shop_pct BETWEEN 0 AND 100),
    ADD COLUMN invoice_expiry_hours         INTEGER NOT NULL DEFAULT 24
        CHECK (invoice_expiry_hours > 0),
    ADD COLUMN next_bill_no                 INTEGER NOT NULL DEFAULT 1
        CHECK (next_bill_no > 0),                      -- the number the next confirmed bill gets
    ADD COLUMN monthly_message_budget_pkr   NUMERIC(10,2)
        CHECK (monthly_message_budget_pkr >= 0),
    ADD COLUMN weekly_summary_enabled       BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN show_tax_on_bill             BOOLEAN NOT NULL DEFAULT true,   -- v0.2: print the tax line; each bill can override
    ADD COLUMN claims_input_tax             BOOLEAN NOT NULL DEFAULT false,  -- v0.2: files sales tax returns and adjusts tax paid on purchases
    -- v1.2 (Sarab): where customers send money, printed on the invoice and in the bot's payment message.
    -- A list: [{"method": "bank_transfer", "bank_name": "...", "account_title": "...", "account_number": "..."},
    --          {"method": "jazzcash", "account_title": "...", "account_number": "..."}]
    ADD COLUMN payment_details              JSONB   NOT NULL DEFAULT '[]'
        CHECK (jsonb_typeof(payment_details) = 'array'),
    ADD COLUMN is_demo                      BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN is_active                    BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN updated_at                   TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE TRIGGER shops_set_updated_at
    BEFORE UPDATE ON shops FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- ---------------------------------------------------------------------
-- 2. users: people who log in (owner now, munshi later)
-- ---------------------------------------------------------------------
CREATE TABLE users (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id        BIGINT      NOT NULL REFERENCES shops (id),
    name           TEXT        NOT NULL CHECK (btrim(name) <> ''),
    phone          TEXT        NOT NULL UNIQUE
                   CHECK (phone ~ '^\+92[0-9]{10}$'),   -- login + WhatsApp number, e.g. +923001234567
    password_hash  TEXT        NOT NULL,                -- bcrypt hash; the password itself is never stored
    role           TEXT        NOT NULL DEFAULT 'owner' CHECK (role IN ('owner', 'munshi')),
    is_active      BOOLEAN     NOT NULL DEFAULT true,
    last_login_at  TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_shop_id_id_uq UNIQUE (shop_id, id)
);


-- ---------------------------------------------------------------------
-- 3. customers: people and shops who buy
-- ---------------------------------------------------------------------
CREATE TABLE customers (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id        BIGINT        NOT NULL REFERENCES shops (id),
    name           TEXT          NOT NULL CHECK (btrim(name) <> ''),
    customer_type  TEXT          NOT NULL DEFAULT 'regular' CHECK (customer_type IN ('regular', 'shop')),
    business_name  TEXT,                                -- for shop customers
    phone          TEXT          CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),  -- NULL = walk-in, no WhatsApp
    area           TEXT,                                -- "Anarkali", "Johar Town"
    discount_pct   NUMERIC(5,2)  CHECK (discount_pct BETWEEN 0 AND 100),  -- NULL = use the shop default for this type
    credit_limit   NUMERIC(12,2) CHECK (credit_limit >= 0),               -- NULL = no limit set (Later)
    notes          TEXT,
    is_active      BOOLEAN       NOT NULL DEFAULT true,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT customers_shop_id_id_uq UNIQUE (shop_id, id),
    CONSTRAINT customers_phone_per_shop_uq UNIQUE (shop_id, phone)   -- many NULL phones are fine
);
CREATE INDEX customers_search_trgm_idx ON customers
    USING gin (lower(name || ' ' || coalesce(business_name, '') || ' ' || coalesce(area, '')) gin_trgm_ops);
CREATE TRIGGER customers_set_updated_at
    BEFORE UPDATE ON customers FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- ---------------------------------------------------------------------
-- 4. whatsapp_consents: proof a customer agreed (or stopped agreeing)
--    to get bills on WhatsApp. History is kept; the newest row counts.
-- ---------------------------------------------------------------------
CREATE TABLE whatsapp_consents (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id              BIGINT      NOT NULL,
    customer_id          BIGINT      NOT NULL,
    phone                TEXT        NOT NULL CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),
    status               TEXT        NOT NULL CHECK (status IN ('opted_in', 'opted_out')),
    method               TEXT        NOT NULL
                         CHECK (method IN ('contact_card', 'dashboard', 'whatsapp_reply', 'in_person')),
    recorded_by_user_id  BIGINT,
    recorded_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    note                 TEXT,
    CONSTRAINT whatsapp_consents_customer_fk FOREIGN KEY (shop_id, customer_id) REFERENCES customers (shop_id, id),
    CONSTRAINT whatsapp_consents_user_fk     FOREIGN KEY (shop_id, recorded_by_user_id) REFERENCES users (shop_id, id)
);
CREATE INDEX whatsapp_consents_customer_idx ON whatsapp_consents (shop_id, customer_id, recorded_at DESC, id DESC);

CREATE VIEW customer_consent_now AS
SELECT DISTINCT ON (customer_id) shop_id, customer_id, phone, status, method, recorded_at
FROM whatsapp_consents
ORDER BY customer_id, recorded_at DESC, id DESC;


-- ---------------------------------------------------------------------
-- 5. message_log: every WhatsApp message in or out. No message text is
--    stored here (privacy); orders keep the order text they need.
-- ---------------------------------------------------------------------
-- v1.3 (Hannan): Meta's prices, kept as data, never typed into code. Meta changes them on the 1st of a
-- quarter: add one row per category with the new valid_from date. Global (Meta bills our one number).
CREATE TABLE whatsapp_rates (
    id          BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    valid_from  DATE          NOT NULL,
    category    TEXT          NOT NULL CHECK (category IN ('marketing', 'utility', 'authentication', 'service')),
    price_usd   NUMERIC(10,4) NOT NULL CHECK (price_usd >= 0),     -- Meta's price per delivered message, in US dollars
    usd_to_pkr  NUMERIC(10,2) NOT NULL CHECK (usd_to_pkr > 0),     -- dollar-to-rupee rate we use
    note        TEXT,
    created_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    UNIQUE (valid_from, category)
);

CREATE TABLE message_log (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id            BIGINT       REFERENCES shops (id),     -- NULL until the sender is matched to a shop
    direction          TEXT         NOT NULL CHECK (direction IN ('in', 'out')),
    wa_message_id      TEXT         NOT NULL UNIQUE,           -- WhatsApp's own id: a repeated webhook is ignored
    counterpart_phone  TEXT         NOT NULL,
    message_type       TEXT         NOT NULL
                       CHECK (message_type IN ('text', 'audio', 'image', 'document', 'contacts',
                                               'interactive', 'template', 'other')),
    template_name      TEXT,
    bill_id            BIGINT,                                 -- link added after bills (below)
    -- v1.3: copied from the "pricing" part of Meta's status webhook. Meta says to use type + category
    -- (its "billable" field will be removed): type "regular" = charged; free_customer_service and
    -- free_entry_point = free.
    pricing_type       TEXT         CHECK (pricing_type ~ '^[a-z_]+$'),
    pricing_category   TEXT         CHECK (pricing_category ~ '^[a-z_]+$'),
    is_billable        BOOLEAN      GENERATED ALWAYS AS (COALESCE(pricing_type = 'regular', false)) STORED,
    price_usd          NUMERIC(10,4) CHECK (price_usd >= 0),        -- filled from whatsapp_rates (trigger below)
    usd_to_pkr         NUMERIC(10,2) CHECK (usd_to_pkr > 0),
    -- Meta charges only when the message is delivered; a failed message costs nothing.
    cost_pkr           NUMERIC(8,2) GENERATED ALWAYS AS
                       (CASE WHEN pricing_type = 'regular' AND status IN ('delivered', 'read')
                             THEN round(COALESCE(price_usd, 0) * COALESCE(usd_to_pkr, 0), 2) ELSE 0 END) STORED,
    status             TEXT         NOT NULL
                       CHECK (status IN ('received', 'sent', 'delivered', 'read', 'failed')),
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX message_log_shop_time_idx ON message_log (shop_id, created_at);

-- v1.3: when Meta says a message is charged, copy the rate valid on that day (Pakistan time),
-- so old costs never change when the rate table gets a new row.
CREATE FUNCTION message_log_fill_price() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.pricing_type = 'regular' AND NEW.pricing_category IS NOT NULL AND NEW.price_usd IS NULL THEN
        SELECT r.price_usd, r.usd_to_pkr INTO NEW.price_usd, NEW.usd_to_pkr
        FROM whatsapp_rates r
        WHERE r.category = NEW.pricing_category
          AND r.valid_from <= (NEW.created_at AT TIME ZONE 'Asia/Karachi')::date
        ORDER BY r.valid_from DESC LIMIT 1;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER message_log_fill_price
    BEFORE INSERT OR UPDATE OF pricing_type, pricing_category ON message_log
    FOR EACH ROW EXECUTE FUNCTION message_log_fill_price();


-- ---------------------------------------------------------------------
-- 6. orders: an order before it becomes a bill (forwarded text,
--    voice note transcript, or a counter sale typed by the shopkeeper)
-- ---------------------------------------------------------------------
CREATE TABLE orders (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id              BIGINT      NOT NULL REFERENCES shops (id),
    source               TEXT        NOT NULL
                         CHECK (source IN ('whatsapp_text', 'whatsapp_voice', 'counter', 'dashboard')),
    message_id           BIGINT      REFERENCES message_log (id),
    created_by_user_id   BIGINT,
    customer_name_typed  TEXT,                              -- what the shopkeeper typed: "Ali bhai"
    customer_id          BIGINT,                            -- filled when the customer finder matches
    order_text           TEXT        NOT NULL CHECK (btrim(order_text) <> ''),  -- text, or voice transcript (audio deleted)
    parsed               JSONB       CHECK (parsed IS NULL OR jsonb_typeof(parsed) = 'object'),  -- the AI's answer
    parse_status         TEXT        NOT NULL DEFAULT 'pending'
                         CHECK (parse_status IN ('pending', 'parsed', 'needs_review', 'failed')),
    status               TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'billed', 'cancelled')),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT orders_shop_id_id_uq   UNIQUE (shop_id, id),
    CONSTRAINT orders_customer_fk     FOREIGN KEY (shop_id, customer_id) REFERENCES customers (shop_id, id),
    CONSTRAINT orders_user_fk         FOREIGN KEY (shop_id, created_by_user_id) REFERENCES users (shop_id, id)
);
CREATE INDEX orders_shop_time_idx ON orders (shop_id, created_at);


-- ---------------------------------------------------------------------
-- 7. bills: the invoice. A bill gets its number only when the customer
--    confirms. Paid / unpaid is worked out from payments (view below),
--    delivered = delivered_at is filled.
-- ---------------------------------------------------------------------
CREATE TABLE bills (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT        NOT NULL REFERENCES shops (id),
    bill_no             INTEGER       CHECK (bill_no > 0),
    order_id            BIGINT,
    customer_id         BIGINT,                             -- NULL = walk-in cash sale, no khata
    status              TEXT          NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'sent', 'confirmed', 'cancelled', 'expired')),
    change_count        INTEGER       NOT NULL DEFAULT 0 CHECK (change_count BETWEEN 0 AND 2),  -- WBS: two changes at most
    subtotal            NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (subtotal >= 0),        -- sum of qty x rate
    discount_total      NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_total >= 0),
    total               NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (total >= 0),
    tax_included        NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (tax_included >= 0),    -- tax inside the total
    show_tax            BOOLEAN,                            -- v0.2: NULL = follow the shop setting; true/false = this bill only
    payment_details     JSONB CHECK (payment_details IS NULL OR jsonb_typeof(payment_details) = 'array'),
                        -- v1.3: copy of the shop's accounts when sent (or at Confirm), so old invoices never change
    sent_at             TIMESTAMPTZ,
    expires_at          TIMESTAMPTZ,
    confirmed_at        TIMESTAMPTZ,
    delivered_at        TIMESTAMPTZ,
    cancelled_at        TIMESTAMPTZ,
    cancel_reason       TEXT,
    pdf_url             TEXT,
    created_by_user_id  BIGINT,
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT bills_shop_id_id_uq          UNIQUE (shop_id, id),
    CONSTRAINT bills_shop_id_id_customer_uq UNIQUE (shop_id, id, customer_id),  -- lets payments check the customer
    CONSTRAINT bills_no_per_shop_uq         UNIQUE (shop_id, bill_no),
    CONSTRAINT bills_order_fk    FOREIGN KEY (shop_id, order_id)           REFERENCES orders (shop_id, id),
    CONSTRAINT bills_customer_fk FOREIGN KEY (shop_id, customer_id)        REFERENCES customers (shop_id, id),
    CONSTRAINT bills_user_fk     FOREIGN KEY (shop_id, created_by_user_id) REFERENCES users (shop_id, id),
    CONSTRAINT bills_total_adds_up        CHECK (total = subtotal - discount_total),
    CONSTRAINT bills_confirmed_has_number CHECK (status <> 'confirmed' OR bill_no IS NOT NULL),
    CONSTRAINT bills_draft_has_no_number  CHECK (status NOT IN ('draft', 'sent', 'expired') OR bill_no IS NULL),
    CONSTRAINT bills_deliver_after_confirm CHECK (delivered_at IS NULL OR bill_no IS NOT NULL),
    CONSTRAINT bills_cancel_has_time      CHECK (status <> 'cancelled' OR cancelled_at IS NOT NULL)
);
CREATE INDEX bills_shop_status_idx   ON bills (shop_id, status, created_at);
CREATE INDEX bills_shop_customer_idx ON bills (shop_id, customer_id);
CREATE TRIGGER bills_set_updated_at
    BEFORE UPDATE ON bills FOR EACH ROW EXECUTE FUNCTION set_updated_at();

ALTER TABLE message_log
    ADD CONSTRAINT message_log_bill_fk FOREIGN KEY (shop_id, bill_id) REFERENCES bills (shop_id, id);


-- ---------------------------------------------------------------------
-- 8. bill_items: each line. Price, discount, tax and warranty are COPIED
--    here at the time of sale, so old bills never change.
--    All bill prices include tax (like the MRP); tax_amount = the tax inside.
--    v0.2: for Third Schedule goods (tax_on_retail_price = true) the tax inside is worked out on the
--    printed retail price before discount, because the company already paid tax on that price.
-- ---------------------------------------------------------------------
CREATE TABLE bill_items (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id           BIGINT        NOT NULL,
    bill_id           BIGINT        NOT NULL,
    line_no           INTEGER       NOT NULL CHECK (line_no > 0),
    product_id        BIGINT,                               -- NULL = the matcher could not find it (flagged)
    description       TEXT          NOT NULL CHECK (btrim(description) <> ''),
    unit              TEXT          NOT NULL DEFAULT 'piece',
    quantity          INTEGER       NOT NULL CHECK (quantity > 0),
    unit_price        NUMERIC(12,2) NOT NULL CHECK (unit_price >= 0),   -- the rate: actual selling price for one unit
    retail_price      NUMERIC(12,2) CHECK (retail_price > 0),            -- v0.2: printed retail price (MRP) at the time; NULL = same as rate
    tax_on_retail_price BOOLEAN     NOT NULL DEFAULT true,               -- v0.2: copied from the product
    brand             TEXT,                                              -- v1.3: copied from the product (for the PDF)
    model             TEXT,                                              -- v1.3: copied from the product (for the PDF)
    discount_pct      NUMERIC(5,2)  CHECK (discount_pct BETWEEN 0 AND 100),  -- shown on the bill; NULL = typed amount
    discount_amount   NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
    line_total        NUMERIC(12,2) GENERATED ALWAYS AS (quantity * unit_price - discount_amount) STORED,
    tax_rate_pct      NUMERIC(5,2)  NOT NULL DEFAULT 18 CHECK (tax_rate_pct BETWEEN 0 AND 100),
    tax_amount        NUMERIC(12,2) GENERATED ALWAYS AS
                      (round(CASE WHEN tax_on_retail_price THEN quantity * COALESCE(retail_price, unit_price)
                                  ELSE quantity * unit_price - discount_amount END
                             * tax_rate_pct / (100 + tax_rate_pct), 2)) STORED,
    warranty_text     TEXT,                                 -- printed on the PDF bill
    match_confidence  NUMERIC(4,3)  CHECK (match_confidence BETWEEN 0 AND 1),
    needs_review      BOOLEAN       NOT NULL DEFAULT false,
    CONSTRAINT bill_items_shop_id_id_uq   UNIQUE (shop_id, id),
    CONSTRAINT bill_items_line_uq         UNIQUE (bill_id, line_no),
    CONSTRAINT bill_items_bill_fk         FOREIGN KEY (shop_id, bill_id)    REFERENCES bills (shop_id, id),
    CONSTRAINT bill_items_product_fk      FOREIGN KEY (shop_id, product_id) REFERENCES products (shop_id, id),
    CONSTRAINT bill_items_discount_ok     CHECK (discount_amount <= quantity * unit_price),
    CONSTRAINT bill_items_unknown_flagged CHECK (product_id IS NOT NULL OR needs_review)
);
CREATE INDEX bill_items_product_idx ON bill_items (shop_id, product_id);

-- A confirmed, cancelled or expired bill's lines can never change.
CREATE FUNCTION bill_items_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status TEXT;
BEGIN
    SELECT status INTO v_status FROM bills WHERE id = COALESCE(NEW.bill_id, OLD.bill_id);
    IF v_status NOT IN ('draft', 'sent') THEN
        RAISE EXCEPTION 'bill lines cannot change: the bill is %', v_status;
    END IF;
    RETURN COALESCE(NEW, OLD);
END; $$;
CREATE TRIGGER bill_items_guard_trg
    BEFORE INSERT OR UPDATE OR DELETE ON bill_items FOR EACH ROW EXECUTE FUNCTION bill_items_guard();

-- v1.3: brand and model are copied from the product when a line is added, and again when the
-- shopkeeper picks a product for an unknown item, so the PDF always has them and old bills never change.
CREATE FUNCTION bill_items_copy_product() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.product_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.product_id IS DISTINCT FROM OLD.product_id) THEN
        SELECT b.name, p.model INTO NEW.brand, NEW.model
        FROM products p LEFT JOIN brands b ON b.id = p.brand_id
        WHERE p.id = NEW.product_id;
    ELSIF NEW.product_id IS NULL AND TG_OP = 'UPDATE' AND OLD.product_id IS NOT NULL THEN
        NEW.brand := NULL; NEW.model := NULL;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER bill_items_copy_product
    BEFORE INSERT OR UPDATE OF product_id ON bill_items FOR EACH ROW EXECUTE FUNCTION bill_items_copy_product();

-- Keep the bill's totals equal to the sum of its lines, always.
CREATE FUNCTION bill_totals_refresh() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE bills b SET
        subtotal       = s.subtotal,
        discount_total = s.discount_total,
        total          = s.subtotal - s.discount_total,
        tax_included   = s.tax_included
    FROM (SELECT COALESCE(sum(quantity * unit_price), 0) AS subtotal,
                 COALESCE(sum(discount_amount), 0)       AS discount_total,
                 COALESCE(sum(tax_amount), 0)            AS tax_included
          FROM bill_items WHERE bill_id = COALESCE(NEW.bill_id, OLD.bill_id)) s
    WHERE b.id = COALESCE(NEW.bill_id, OLD.bill_id);
    RETURN NULL;
END; $$;
CREATE TRIGGER bill_totals_refresh_trg
    AFTER INSERT OR UPDATE OR DELETE ON bill_items FOR EACH ROW EXECUTE FUNCTION bill_totals_refresh();


-- ---------------------------------------------------------------------
-- 9. bill_item_serials (Later): the serial number of each piece sold
-- ---------------------------------------------------------------------
CREATE TABLE bill_item_serials (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id       BIGINT NOT NULL,
    bill_item_id  BIGINT NOT NULL,
    serial_no     TEXT   NOT NULL CHECK (serial_no <> '' AND serial_no = btrim(serial_no)),
    CONSTRAINT bill_item_serials_item_fk FOREIGN KEY (shop_id, bill_item_id) REFERENCES bill_items (shop_id, id),
    CONSTRAINT bill_item_serials_uq UNIQUE (bill_item_id, serial_no)
);


-- ---------------------------------------------------------------------
-- 10. payments: each payment. One bill can have many payments, and a
--     customer can also pay towards the khata with no bill.
-- ---------------------------------------------------------------------
CREATE TABLE payments (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT        NOT NULL REFERENCES shops (id),
    customer_id         BIGINT,
    bill_id             BIGINT,
    amount              NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    method              TEXT          NOT NULL
                        CHECK (method IN ('cash', 'bank_transfer', 'jazzcash', 'easypaisa', 'cheque', 'card', 'other')),
    reference           TEXT,                                -- bank / cheque reference
    proof_media_id      TEXT,                                -- WhatsApp id of the payment screenshot
    status              TEXT          NOT NULL DEFAULT 'confirmed'
                        CHECK (status IN ('pending_check', 'confirmed', 'rejected', 'reversed')),
    received_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    checked_by_user_id  BIGINT,
    checked_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT payments_shop_id_id_uq  UNIQUE (shop_id, id),
    CONSTRAINT payments_customer_fk    FOREIGN KEY (shop_id, customer_id) REFERENCES customers (shop_id, id),
    CONSTRAINT payments_bill_fk        FOREIGN KEY (shop_id, bill_id)     REFERENCES bills (shop_id, id),
    CONSTRAINT payments_bill_customer_fk
        FOREIGN KEY (shop_id, bill_id, customer_id) REFERENCES bills (shop_id, id, customer_id),
    CONSTRAINT payments_user_fk        FOREIGN KEY (shop_id, checked_by_user_id) REFERENCES users (shop_id, id),
    CONSTRAINT payments_has_target     CHECK (customer_id IS NOT NULL OR bill_id IS NOT NULL)
);
CREATE INDEX payments_bill_idx     ON payments (shop_id, bill_id);
CREATE INDEX payments_customer_idx ON payments (shop_id, customer_id);


-- ---------------------------------------------------------------------
-- 11. khata_entries: the customer ledger.
--     debit  (Dr) = customer owes MORE  (sale on udhaar, opening balance)
--     credit (Cr) = customer owes LESS  (payment, cancelled sale)
--     balance = sum(debit - credit); above 0 = customer owes the shop.
--     The running balance is calculated, never typed, so it cannot be wrong.
-- ---------------------------------------------------------------------
CREATE TABLE khata_entries (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT        NOT NULL,
    customer_id         BIGINT        NOT NULL,
    entry_type          TEXT          NOT NULL
                        CHECK (entry_type IN ('opening_balance', 'sale', 'payment', 'sale_cancel',
                                              'payment_reversal', 'adjustment')),
    debit               NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
    credit              NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
    bill_id             BIGINT,
    payment_id          BIGINT,
    description         TEXT,
    entry_at            TIMESTAMPTZ   NOT NULL DEFAULT now(),
    created_by_user_id  BIGINT,
    CONSTRAINT khata_customer_fk FOREIGN KEY (shop_id, customer_id)        REFERENCES customers (shop_id, id),
    CONSTRAINT khata_bill_fk     FOREIGN KEY (shop_id, bill_id)            REFERENCES bills (shop_id, id),
    CONSTRAINT khata_payment_fk  FOREIGN KEY (shop_id, payment_id)         REFERENCES payments (shop_id, id),
    CONSTRAINT khata_user_fk     FOREIGN KEY (shop_id, created_by_user_id) REFERENCES users (shop_id, id),
    CONSTRAINT khata_one_side    CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)),
    CONSTRAINT khata_sale_side   CHECK (entry_type NOT IN ('sale', 'payment_reversal') OR debit > 0),
    CONSTRAINT khata_credit_side CHECK (entry_type NOT IN ('payment', 'sale_cancel') OR credit > 0),
    CONSTRAINT khata_bill_needed CHECK (entry_type NOT IN ('sale', 'sale_cancel') OR bill_id IS NOT NULL),
    CONSTRAINT khata_pay_needed  CHECK (entry_type NOT IN ('payment', 'payment_reversal') OR payment_id IS NOT NULL)
);
-- "Exactly once" rules: a bill is posted once, cancelled once; a payment is posted once, reversed once.
CREATE UNIQUE INDEX khata_one_sale_per_bill      ON khata_entries (bill_id)    WHERE entry_type = 'sale';
CREATE UNIQUE INDEX khata_one_cancel_per_bill    ON khata_entries (bill_id)    WHERE entry_type = 'sale_cancel';
CREATE UNIQUE INDEX khata_one_entry_per_payment  ON khata_entries (payment_id) WHERE entry_type = 'payment';
CREATE UNIQUE INDEX khata_one_reversal_per_pay   ON khata_entries (payment_id) WHERE entry_type = 'payment_reversal';
CREATE INDEX khata_customer_time_idx ON khata_entries (shop_id, customer_id, entry_at, id);

CREATE VIEW khata_ledger AS
SELECT k.*,
       sum(k.debit - k.credit) OVER (PARTITION BY k.customer_id ORDER BY k.entry_at, k.id) AS running_balance
FROM khata_entries k;

CREATE VIEW customer_balances AS
SELECT c.shop_id, c.id AS customer_id, c.name,
       COALESCE(sum(k.debit - k.credit), 0) AS balance
FROM customers c
LEFT JOIN khata_entries k ON k.customer_id = c.id AND k.shop_id = c.shop_id
GROUP BY c.shop_id, c.id, c.name;

CREATE VIEW bill_payment_status AS
SELECT b.shop_id, b.id AS bill_id, b.bill_no, b.total,
       COALESCE(sum(p.amount) FILTER (WHERE p.status = 'confirmed'), 0)           AS paid,
       b.total - COALESCE(sum(p.amount) FILTER (WHERE p.status = 'confirmed'), 0) AS due,
       CASE WHEN b.status <> 'confirmed' THEN NULL
            WHEN COALESCE(sum(p.amount) FILTER (WHERE p.status = 'confirmed'), 0) >= b.total THEN 'paid'
            WHEN COALESCE(sum(p.amount) FILTER (WHERE p.status = 'confirmed'), 0) > 0       THEN 'partial'
            ELSE 'unpaid' END                                                     AS payment_status
FROM bills b
LEFT JOIN payments p ON p.bill_id = b.id AND p.shop_id = b.shop_id
GROUP BY b.shop_id, b.id, b.bill_no, b.total, b.status;

-- v0.2: should the bill PDF show the tax line? The bill's own choice wins; otherwise the shop setting.
CREATE VIEW bill_show_tax AS
SELECT b.shop_id, b.id AS bill_id, COALESCE(b.show_tax, s.show_tax_on_bill) AS show_tax
FROM bills b JOIN shops s ON s.id = b.shop_id;

-- v0.2: PRIVATE. The shop's real cost of one unit. If the shop claims input tax, the sales tax it
-- paid comes back to it, so it is not a cost; otherwise the tax is part of the cost.
CREATE VIEW product_costs AS
SELECT p.shop_id, p.id AS product_id, p.cost_price, p.cost_sales_tax, s.claims_input_tax,
       CASE WHEN p.cost_price IS NULL THEN NULL
            WHEN s.claims_input_tax THEN p.cost_price
            ELSE p.cost_price + COALESCE(p.cost_sales_tax, 0) END AS effective_cost
FROM products p JOIN shops s ON s.id = p.shop_id;

-- Payments fill in the customer from the bill, may only be for a confirmed bill,
-- and post to the khata by themselves when they are confirmed or reversed.
CREATE FUNCTION payments_before() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status TEXT; v_customer BIGINT;
BEGIN
    IF NEW.bill_id IS NOT NULL THEN
        SELECT status, customer_id INTO v_status, v_customer
        FROM bills WHERE id = NEW.bill_id AND shop_id = NEW.shop_id;
        IF v_status IS DISTINCT FROM 'confirmed' THEN
            RAISE EXCEPTION 'payment refused: bill % is %, not confirmed', NEW.bill_id, v_status;
        END IF;
        IF NEW.customer_id IS NULL THEN NEW.customer_id := v_customer; END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER payments_before_trg
    BEFORE INSERT OR UPDATE OF bill_id, customer_id ON payments FOR EACH ROW EXECUTE FUNCTION payments_before();

CREATE FUNCTION payments_to_khata() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.customer_id IS NULL THEN RETURN NULL; END IF;          -- walk-in cash sale: no khata
    IF NEW.status = 'confirmed' AND (TG_OP = 'INSERT' OR OLD.status <> 'confirmed') THEN
        INSERT INTO khata_entries (shop_id, customer_id, entry_type, credit, bill_id, payment_id, description, created_by_user_id)
        VALUES (NEW.shop_id, NEW.customer_id, 'payment', NEW.amount, NEW.bill_id, NEW.id,
                'Payment by ' || NEW.method, NEW.checked_by_user_id);
    ELSIF TG_OP = 'UPDATE' AND OLD.status = 'confirmed' AND NEW.status = 'reversed' THEN
        INSERT INTO khata_entries (shop_id, customer_id, entry_type, debit, bill_id, payment_id, description, created_by_user_id)
        VALUES (NEW.shop_id, NEW.customer_id, 'payment_reversal', NEW.amount, NEW.bill_id, NEW.id,
                'Payment reversed', NEW.checked_by_user_id);
    END IF;
    RETURN NULL;
END; $$;
CREATE TRIGGER payments_to_khata_trg
    AFTER INSERT OR UPDATE OF status ON payments FOR EACH ROW EXECUTE FUNCTION payments_to_khata();


-- ---------------------------------------------------------------------
-- 12. suppliers, purchases, purchase_items (Later). PRIVATE business data.
-- ---------------------------------------------------------------------
CREATE TABLE suppliers (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id     BIGINT      NOT NULL REFERENCES shops (id),
    name        TEXT        NOT NULL CHECK (btrim(name) <> ''),
    phone       TEXT,
    notes       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT suppliers_shop_id_id_uq UNIQUE (shop_id, id)
);

CREATE TABLE purchases (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id              BIGINT        NOT NULL,
    supplier_id          BIGINT        NOT NULL,
    supplier_invoice_no  TEXT          NOT NULL,
    fbr_invoice_no       TEXT,                                -- v0.2: FBR number printed on the supplier invoice
    invoice_date         DATE          NOT NULL,
    total                NUMERIC(12,2) NOT NULL CHECK (total >= 0),
    income_tax_withheld  NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (income_tax_withheld >= 0),  -- v0.2: advance tax, NOT part of cost
    created_by_user_id   BIGINT,
    created_at           TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT purchases_shop_id_id_uq UNIQUE (shop_id, id),
    CONSTRAINT purchases_supplier_fk FOREIGN KEY (shop_id, supplier_id) REFERENCES suppliers (shop_id, id),
    CONSTRAINT purchases_user_fk     FOREIGN KEY (shop_id, created_by_user_id) REFERENCES users (shop_id, id),
    CONSTRAINT purchases_invoice_uq  UNIQUE (shop_id, supplier_id, supplier_invoice_no)  -- same invoice never entered twice
);

CREATE TABLE purchase_items (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id      BIGINT        NOT NULL,
    purchase_id  BIGINT        NOT NULL,
    product_id   BIGINT        NOT NULL,
    quantity     INTEGER       NOT NULL CHECK (quantity > 0),
    retail_price   NUMERIC(12,2) CHECK (retail_price > 0),          -- v0.2: MRP per unit printed on the invoice
    trade_discount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (trade_discount >= 0),  -- v0.2: company's discount, whole line
    unit_cost    NUMERIC(12,2) NOT NULL CHECK (unit_cost >= 0),     -- after trade discount, WITHOUT sales tax
    sales_tax    NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (sales_tax >= 0),  -- v0.2: sales tax paid, whole line (kept separate)
    line_total   NUMERIC(12,2) GENERATED ALWAYS AS (quantity * unit_cost) STORED,
    line_total_with_tax NUMERIC(12,2) GENERATED ALWAYS AS (quantity * unit_cost + sales_tax) STORED,
    CONSTRAINT purchase_items_shop_id_id_uq UNIQUE (shop_id, id),
    CONSTRAINT purchase_items_purchase_fk FOREIGN KEY (shop_id, purchase_id) REFERENCES purchases (shop_id, id),
    CONSTRAINT purchase_items_product_fk  FOREIGN KEY (shop_id, product_id)  REFERENCES products (shop_id, id)
);


-- ---------------------------------------------------------------------
-- 13. stock_movements: every change to stock. This is the true history;
--     products.stock_qty is a shortcut kept in step by the trigger below.
--     RULE: never UPDATE products.stock_qty by hand. Insert a movement.
-- ---------------------------------------------------------------------
CREATE TABLE stock_movements (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT      NOT NULL,
    product_id          BIGINT      NOT NULL,
    movement_type       TEXT        NOT NULL
                        CHECK (movement_type IN ('opening', 'purchase', 'sale', 'sale_return', 'sale_cancel',
                                                 'purchase_return', 'damaged', 'adjustment')),
    quantity_change     INTEGER     NOT NULL,                                 -- + in, - out
    bill_item_id        BIGINT,
    purchase_item_id    BIGINT,
    reason              TEXT,
    created_by_user_id  BIGINT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT stock_product_fk   FOREIGN KEY (shop_id, product_id)         REFERENCES products (shop_id, id),
    CONSTRAINT stock_bill_item_fk FOREIGN KEY (shop_id, bill_item_id)       REFERENCES bill_items (shop_id, id),
    CONSTRAINT stock_purchase_fk  FOREIGN KEY (shop_id, purchase_item_id)   REFERENCES purchase_items (shop_id, id),
    CONSTRAINT stock_user_fk      FOREIGN KEY (shop_id, created_by_user_id) REFERENCES users (shop_id, id),
    CONSTRAINT stock_sign_matches_type CHECK (
           (movement_type = 'opening' AND quantity_change >= 0)                 -- a count of 0 is a real count
        OR (movement_type IN ('purchase', 'sale_return', 'sale_cancel') AND quantity_change > 0)
        OR (movement_type IN ('sale', 'purchase_return', 'damaged') AND quantity_change < 0)
        OR (movement_type = 'adjustment' AND quantity_change <> 0)),
    CONSTRAINT stock_sale_has_line CHECK (movement_type NOT IN ('sale', 'sale_cancel', 'sale_return') OR bill_item_id IS NOT NULL)
);
CREATE UNIQUE INDEX stock_one_opening_per_product ON stock_movements (product_id)   WHERE movement_type = 'opening';
CREATE UNIQUE INDEX stock_one_sale_per_line       ON stock_movements (bill_item_id) WHERE movement_type = 'sale';
CREATE UNIQUE INDEX stock_one_cancel_per_line     ON stock_movements (bill_item_id) WHERE movement_type = 'sale_cancel';
CREATE INDEX stock_product_time_idx ON stock_movements (shop_id, product_id, created_at);


-- Apply each movement to products.stock_qty:
--   opening    : only when stock is unknown (NULL); sets the first counted number
--   adjustment : only when stock is already counted
--   other      : added to the count; unknown (NULL) stays unknown
--   services   : no stock, refused
CREATE FUNCTION stock_movements_apply() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_type TEXT; v_qty INTEGER;
BEGIN
    SELECT item_type, stock_qty INTO v_type, v_qty
    FROM products WHERE id = NEW.product_id AND shop_id = NEW.shop_id FOR UPDATE;
    IF v_type = 'service' THEN
        RAISE EXCEPTION 'stock refused: product % is a service', NEW.product_id;
    END IF;
    IF NEW.movement_type = 'opening' THEN
        IF v_qty IS NOT NULL THEN
            RAISE EXCEPTION 'opening refused: product % is already counted (%); use an adjustment', NEW.product_id, v_qty;
        END IF;
        UPDATE products SET stock_qty = NEW.quantity_change WHERE id = NEW.product_id;
    ELSIF NEW.movement_type = 'adjustment' AND v_qty IS NULL THEN
        RAISE EXCEPTION 'adjustment refused: product % was never counted; record an opening count first', NEW.product_id;
    ELSE
        UPDATE products SET stock_qty = stock_qty + NEW.quantity_change WHERE id = NEW.product_id;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER stock_movements_apply_trg
    BEFORE INSERT ON stock_movements FOR EACH ROW EXECUTE FUNCTION stock_movements_apply();

-- Movements are history: they are never edited or deleted. Mistakes get a new adjustment.
CREATE FUNCTION history_is_read_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are history and cannot be changed or deleted; add a correcting row instead', TG_TABLE_NAME;
END; $$;
CREATE TRIGGER stock_movements_read_only
    BEFORE UPDATE OR DELETE ON stock_movements FOR EACH ROW EXECUTE FUNCTION history_is_read_only();
CREATE TRIGGER khata_entries_read_only
    BEFORE UPDATE OR DELETE ON khata_entries FOR EACH ROW EXECUTE FUNCTION history_is_read_only();


-- ---------------------------------------------------------------------
-- 14. product_price_history and audit_logs (Later)
-- ---------------------------------------------------------------------
CREATE TABLE product_price_history (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id             BIGINT        NOT NULL,
    product_id          BIGINT        NOT NULL,
    retail_price        NUMERIC(12,2) NOT NULL CHECK (retail_price > 0),
    price_list_date     DATE,
    changed_at          TIMESTAMPTZ   NOT NULL DEFAULT now(),
    changed_by_user_id  BIGINT,
    CONSTRAINT price_history_product_fk FOREIGN KEY (shop_id, product_id) REFERENCES products (shop_id, id),
    CONSTRAINT price_history_user_fk    FOREIGN KEY (shop_id, changed_by_user_id) REFERENCES users (shop_id, id)
);

CREATE TABLE audit_logs (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shop_id     BIGINT      REFERENCES shops (id),
    user_id     BIGINT      REFERENCES users (id),
    action      TEXT        NOT NULL,          -- 'product.price_changed', 'bill.cancelled'
    table_name  TEXT        NOT NULL,
    row_id      BIGINT,
    old_values  JSONB,
    new_values  JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_logs_shop_time_idx ON audit_logs (shop_id, created_at);


-- =====================================================================
-- 15. confirm_bill: the customer taps Confirm.
--     Exactly once: a second tap returns the same number and changes nothing.
--     In ONE transaction: number the bill, take stock out, add to khata.
-- =====================================================================
CREATE FUNCTION confirm_bill(p_shop_id BIGINT, p_bill_id BIGINT, p_user_id BIGINT DEFAULT NULL)
RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE
    b      bills%ROWTYPE;
    v_no   INTEGER;
    v_lim  INTEGER;
    v_used INTEGER;
BEGIN
    -- Lock the bill: a second tap at the same moment waits here, then sees "confirmed".
    SELECT * INTO b FROM bills WHERE id = p_bill_id AND shop_id = p_shop_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'bill % not found in shop %', p_bill_id, p_shop_id;
    END IF;
    IF b.status = 'confirmed' THEN
        RETURN b.bill_no;                                   -- second tap: same number, nothing else
    END IF;
    IF b.status NOT IN ('draft', 'sent') THEN
        RAISE EXCEPTION 'bill % is %; it cannot be confirmed', p_bill_id, b.status;
    END IF;
    IF b.expires_at IS NOT NULL AND b.expires_at < now() THEN
        RAISE EXCEPTION 'bill % expired at %; send a new invoice', p_bill_id, b.expires_at;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM bill_items WHERE bill_id = b.id) THEN
        RAISE EXCEPTION 'bill % has no lines', p_bill_id;
    END IF;
    IF EXISTS (SELECT 1 FROM bill_items
               WHERE bill_id = b.id AND (needs_review OR product_id IS NULL OR unit_price = 0)) THEN
        RAISE EXCEPTION 'bill % has lines the shopkeeper must check first', p_bill_id;
    END IF;

    -- Free plan: at most monthly_bill_limit confirmed bills this month (Pakistan time).
    -- Locking the shop row also makes bill numbers unique and in order.
    SELECT monthly_bill_limit INTO v_lim FROM shops WHERE id = p_shop_id FOR UPDATE;
    IF v_lim IS NOT NULL THEN
        SELECT count(*) INTO v_used FROM bills
        WHERE shop_id = p_shop_id AND bill_no IS NOT NULL
          AND confirmed_at >= (date_trunc('month', now() AT TIME ZONE 'Asia/Karachi') AT TIME ZONE 'Asia/Karachi');
        IF v_used >= v_lim THEN
            RAISE EXCEPTION 'monthly bill limit reached (% of %)', v_used, v_lim;
        END IF;
    END IF;

    UPDATE shops SET next_bill_no = next_bill_no + 1 WHERE id = p_shop_id
    RETURNING next_bill_no - 1 INTO v_no;

    UPDATE bills SET status = 'confirmed', bill_no = v_no, confirmed_at = now(),
                     payment_details = COALESCE(payment_details,                       -- v1.3: counter bills never sent
                                                (SELECT payment_details FROM shops WHERE id = b.shop_id))
    WHERE id = b.id;

    INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, bill_item_id, reason, created_by_user_id)
    SELECT i.shop_id, i.product_id, 'sale', -i.quantity, i.id, 'Bill ' || v_no, p_user_id
    FROM bill_items i JOIN products p ON p.id = i.product_id
    WHERE i.bill_id = b.id AND p.item_type = 'goods';

    IF b.customer_id IS NOT NULL AND b.total > 0 THEN
        INSERT INTO khata_entries (shop_id, customer_id, entry_type, debit, bill_id, description, created_by_user_id)
        VALUES (p_shop_id, b.customer_id, 'sale', b.total, b.id, 'Bill ' || v_no, p_user_id);
    END IF;

    RETURN v_no;
END; $$;


-- =====================================================================
-- 16. cancel_bill: puts stock and khata back exactly as the bill took them.
--     Payments already received stay recorded; the customer's khata then
--     shows money the shop owes back (a refund is a payment reversal).
-- =====================================================================
CREATE FUNCTION cancel_bill(p_shop_id BIGINT, p_bill_id BIGINT, p_reason TEXT, p_user_id BIGINT DEFAULT NULL)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE b bills%ROWTYPE;
BEGIN
    SELECT * INTO b FROM bills WHERE id = p_bill_id AND shop_id = p_shop_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'bill % not found in shop %', p_bill_id, p_shop_id;
    END IF;
    IF b.status = 'cancelled' THEN
        RETURN;                                             -- already cancelled: nothing to do
    END IF;

    IF b.status = 'confirmed' THEN
        -- Stock back: reverse exactly the sale movements this bill made.
        INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, bill_item_id, reason, created_by_user_id)
        SELECT m.shop_id, m.product_id, 'sale_cancel', -m.quantity_change, m.bill_item_id,
               'Bill ' || b.bill_no || ' cancelled', p_user_id
        FROM stock_movements m JOIN bill_items i ON i.id = m.bill_item_id
        WHERE i.bill_id = b.id AND m.movement_type = 'sale';

        -- Khata back: credit exactly what the sale debited.
        INSERT INTO khata_entries (shop_id, customer_id, entry_type, credit, bill_id, description, created_by_user_id)
        SELECT k.shop_id, k.customer_id, 'sale_cancel', k.debit, k.bill_id,
               'Bill ' || b.bill_no || ' cancelled', p_user_id
        FROM khata_entries k WHERE k.bill_id = b.id AND k.entry_type = 'sale';
    END IF;

    UPDATE bills SET status = 'cancelled', cancelled_at = now(), cancel_reason = p_reason WHERE id = b.id;
END; $$;


-- =====================================================================
-- 17. send_bill (v1.2): send the invoice, or send it again after a change.
--     Every send restarts the expiry clock (24 hours by default).
--     A bill can only go to a customer with a WhatsApp number who agreed.
-- =====================================================================
CREATE FUNCTION send_bill(p_shop_id BIGINT, p_bill_id BIGINT)
RETURNS TIMESTAMPTZ LANGUAGE plpgsql AS $$
DECLARE
    b         bills%ROWTYPE;
    v_phone   TEXT;
    v_consent TEXT;
    v_hours   INTEGER;
    v_expires TIMESTAMPTZ;
BEGIN
    SELECT * INTO b FROM bills WHERE id = p_bill_id AND shop_id = p_shop_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'bill % not found in shop %', p_bill_id, p_shop_id;
    END IF;
    IF b.status NOT IN ('draft', 'sent') THEN
        RAISE EXCEPTION 'bill % is %; it cannot be sent', p_bill_id, b.status;
    END IF;
    IF b.customer_id IS NULL THEN
        RAISE EXCEPTION 'bill % has no customer; choose one before sending', p_bill_id;
    END IF;
    SELECT phone INTO v_phone FROM customers WHERE id = b.customer_id;
    IF v_phone IS NULL THEN
        RAISE EXCEPTION 'customer of bill % has no WhatsApp number; print the bill instead', p_bill_id;
    END IF;
    SELECT status INTO v_consent FROM customer_consent_now WHERE customer_id = b.customer_id;
    IF v_consent IS DISTINCT FROM 'opted_in' THEN
        RAISE EXCEPTION 'customer of bill % has not agreed to get bills on WhatsApp', p_bill_id;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM bill_items WHERE bill_id = b.id) THEN
        RAISE EXCEPTION 'bill % has no lines', p_bill_id;
    END IF;
    IF EXISTS (SELECT 1 FROM bill_items
               WHERE bill_id = b.id AND (needs_review OR product_id IS NULL OR unit_price = 0)) THEN
        RAISE EXCEPTION 'bill % has lines the shopkeeper must check first', p_bill_id;
    END IF;
    SELECT invoice_expiry_hours INTO v_hours FROM shops WHERE id = p_shop_id;
    v_expires := now() + make_interval(hours => v_hours);
    UPDATE bills SET status = 'sent', sent_at = now(), expires_at = v_expires,
                     payment_details = (SELECT payment_details FROM shops WHERE id = p_shop_id)   -- v1.3: copy
    WHERE id = b.id;
    RETURN v_expires;
END; $$;

-- =====================================================================
-- 18. expire_old_bills (v1.2): a job runs this every few minutes.
--     Sent invoices that were not confirmed in time become 'expired'.
--     Safe with Confirm: both lock the bill, and Confirm also checks the time itself.
-- =====================================================================
CREATE FUNCTION expire_old_bills(p_now TIMESTAMPTZ DEFAULT now())
RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE n INTEGER;
BEGIN
    UPDATE bills SET status = 'expired'
    WHERE status = 'sent' AND expires_at IS NOT NULL AND expires_at <= p_now;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END; $$;

-- =====================================================================
-- 19. record_screenshot (v1.2, Sarab): the customer sends a payment screenshot.
--     Before Confirm it counts as Confirm. The payment waits for the shopkeeper's
--     Paid / Not paid, and its amount is the full amount still due.
--     The same screenshot twice gives the same payment, never two.
-- =====================================================================
CREATE UNIQUE INDEX payments_proof_once ON payments (shop_id, proof_media_id)
    WHERE proof_media_id IS NOT NULL;

CREATE FUNCTION record_screenshot(p_shop_id BIGINT, p_bill_id BIGINT, p_media_id TEXT,
                                  p_method TEXT DEFAULT 'bank_transfer', p_user_id BIGINT DEFAULT NULL)
RETURNS BIGINT LANGUAGE plpgsql AS $$
DECLARE
    b      bills%ROWTYPE;
    v_pay  BIGINT;
    v_due  NUMERIC(12,2);
BEGIN
    IF p_media_id IS NULL OR btrim(p_media_id) = '' THEN
        RAISE EXCEPTION 'screenshot id is missing';
    END IF;
    SELECT * INTO b FROM bills WHERE id = p_bill_id AND shop_id = p_shop_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'bill % not found in shop %', p_bill_id, p_shop_id;
    END IF;
    SELECT id INTO v_pay FROM payments WHERE shop_id = p_shop_id AND proof_media_id = p_media_id;
    IF FOUND THEN
        RETURN v_pay;                                       -- same screenshot again: nothing new
    END IF;
    IF b.status = 'sent' THEN
        PERFORM confirm_bill(p_shop_id, p_bill_id, p_user_id);   -- screenshot before Confirm = Confirm
        SELECT * INTO b FROM bills WHERE id = p_bill_id;
    END IF;
    IF b.status <> 'confirmed' THEN
        RAISE EXCEPTION 'bill % is %; a payment cannot be recorded', p_bill_id, b.status;
    END IF;
    SELECT due INTO v_due FROM bill_payment_status WHERE bill_id = b.id;
    IF v_due <= 0 THEN
        RAISE EXCEPTION 'bill % is already paid', p_bill_id;
    END IF;
    INSERT INTO payments (shop_id, bill_id, amount, method, proof_media_id, status)
    VALUES (p_shop_id, b.id, v_due, p_method, p_media_id, 'pending_check')
    RETURNING id INTO v_pay;
    RETURN v_pay;
END; $$;

-- =====================================================================
-- 20. bot_sessions (v1.2, Sarab): what the bot is waiting for in each
--     WhatsApp chat, so it remembers what it asked ("Which customer?",
--     "What should change?", "Enter PIN"). Ids and short choices only,
--     never message text. One row per WhatsApp number.
-- =====================================================================
CREATE TABLE bot_sessions (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    phone       TEXT        NOT NULL UNIQUE CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),
    shop_id     BIGINT      REFERENCES shops (id),            -- NULL until we know which shop
    role        TEXT        NOT NULL DEFAULT 'unknown'
                CHECK (role IN ('shopkeeper', 'customer', 'unknown')),
    state       TEXT        NOT NULL DEFAULT 'idle' CHECK (state ~ '^[a-z_]+$'),   -- e.g. waiting_customer_name
    context     JSONB       NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(context) = 'object'),
    bill_id     BIGINT,                                       -- the bill being talked about
    expires_at  TIMESTAMPTZ,                                  -- after this the question is forgotten
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT bot_sessions_bill_fk FOREIGN KEY (shop_id, bill_id) REFERENCES bills (shop_id, id),
    CONSTRAINT bot_sessions_bill_needs_shop CHECK (bill_id IS NULL OR shop_id IS NOT NULL)
);
CREATE TRIGGER bot_sessions_set_updated_at
    BEFORE UPDATE ON bot_sessions FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- =====================================================================
-- 21. message_usage_monthly (v1.3): the message counter for each shop and month
--     (Pakistan time). billable_without_rate > 0 means a rate row is missing.
-- =====================================================================
CREATE VIEW message_usage_monthly AS
SELECT shop_id,
       date_trunc('month', created_at AT TIME ZONE 'Asia/Karachi')::date AS month,
       count(*) FILTER (WHERE direction = 'in')                                     AS messages_in,
       count(*) FILTER (WHERE direction = 'out')                                    AS messages_out,
       count(*) FILTER (WHERE is_billable AND status IN ('delivered', 'read'))      AS billable_delivered,
       count(*) FILTER (WHERE is_billable AND price_usd IS NULL)                    AS billable_without_rate,
       COALESCE(sum(cost_pkr), 0)                                                    AS cost_pkr
FROM message_log
GROUP BY shop_id, date_trunc('month', created_at AT TIME ZONE 'Asia/Karachi');


