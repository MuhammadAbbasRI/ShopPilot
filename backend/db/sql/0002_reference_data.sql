-- ShopPilot database, version 1.3 (Team Apex). Migration 0002: data every shop needs: product categories and WhatsApp prices.
-- Made from the tested files shoppilot_schema_part1.sql and _part2.sql.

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

-- Meta prices for Pakistan from 1 Oct 2026 (from Hannan, 12 Dec 2026; being confirmed in WhatsApp
-- Manager). Not shop data. Rate 280 rupees per dollar is our setting.
INSERT INTO whatsapp_rates (valid_from, category, price_usd, usd_to_pkr, note) VALUES
    ('2026-10-01', 'utility',   0.0150, 280, 'Invoice and payment-check templates; to confirm in WhatsApp Manager'),
    ('2026-10-01', 'service',   0.0150, 280, 'Normal replies after the free 1,000 a month; to confirm'),
    ('2026-10-01', 'marketing', 0.0473, 280, 'We send none');

