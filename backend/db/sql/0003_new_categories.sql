-- 0003: ten categories for small electronics, from Abbas (docs/catalogue/new_categories.csv on abbas/week1).
-- Names, default units, serial setting and spec keys are his; the spec types (number/text/boolean) are added here.
INSERT INTO categories (name, default_unit, track_serial_default, spec_keys, spec_types) VALUES
 ('Charger', 'piece', false, '{watts,port}', '{"watts":{"type":"number","unit":"W"},"port":{"type":"text","examples":["Type-C","Micro USB","USB-A","Lightning"]}}'),
 ('Data Cable', 'piece', false, '{connector,length_m}', '{"connector":{"type":"text","examples":["Type-C","Micro USB","Lightning"]},"length_m":{"type":"number","unit":"m"}}'),
 ('Audio', 'piece', false, '{type,connector}', '{"type":{"type":"text","examples":["handsfree","earbuds","headphones","speaker"]},"connector":{"type":"text","examples":["3.5 mm","Type-C","Bluetooth"]}}'),
 ('Power Bank', 'piece', false, '{capacity_mah,watts}', '{"capacity_mah":{"type":"number","unit":"mAh"},"watts":{"type":"number","unit":"W"}}'),
 ('Lighting', 'piece', false, '{watts,type}', '{"watts":{"type":"number","unit":"W"},"type":{"type":"text","examples":["bulb","tube light","panel","emergency light"]}}'),
 ('Switch & Socket', 'piece', false, '{type,amps}', '{"type":{"type":"text","examples":["switch","socket","switch socket"]},"amps":{"type":"number","unit":"A"}}'),
 ('Extension Board', 'piece', false, '{sockets,usb}', '{"sockets":{"type":"number","unit":"sockets"},"usb":{"type":"boolean"}}'),
 ('Electric Wire', 'metre', false, '{size,core}', '{"size":{"type":"text","examples":["3/29","7/29","7/36"]},"core":{"type":"number","unit":"cores"}}'),
 ('Battery', 'piece', false, '{capacity_ah,type}', '{"capacity_ah":{"type":"number","unit":"Ah"},"type":{"type":"text","examples":["tubular","dry","lithium"]}}'),
 ('UPS & Inverter', 'piece', true, '{capacity_va,type}', '{"capacity_va":{"type":"number","unit":"VA"},"type":{"type":"text","examples":["UPS","inverter","solar inverter"]}}');
