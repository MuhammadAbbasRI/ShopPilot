-- 0004: a category for motorcycle spare parts (back light complete, head complete, chain kit ...).
-- The bike model (CD70, CG125) is the product's variant, so one part for two bikes is two products.
INSERT INTO categories (name, default_unit, track_serial_default, spec_keys, spec_types) VALUES
 ('Motorcycle Part', 'piece', false, '{bike_model}', '{"bike_model":{"type":"text","examples":["CD70","CG125","YBR125","GS150"]}}');
