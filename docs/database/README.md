# Database design v1.3 (Ali, WBS task "Database design", Week 1)

Demo data only (ABC Traders (DEMO), XYZ Electronics (DEMO)). No real shop or customer data.

| File | What it is |
|---|---|
| `ShopPilot_Database_Design_and_API_v1.3.docx` | The full explanation: every table, how they connect, the rules, the API list, decisions (start here) |
| `shoppilot_db_diagram_simple.png` | The main tables and how they connect |
| `shoppilot_db_diagram_full.png` / `.svg` | All 24 tables with every column (open the .svg to zoom) |
| `shoppilot_full_schema.dbml` | The same design as text; paste it into dbdiagram.io to see and move the tables |
| `shoppilot_schema_part1.sql`, `shoppilot_schema_part2.sql` | The tables, rules and functions (PostgreSQL 16) |
| `shoppilot_schema_part1_tests.sql`, `shoppilot_schema_part2_tests.sql` | 25 + 44 database tests |

The running backend builds the same database with migrations (`backend/db/sql/`), plus
migration 0003 with Abbas's 10 small-electronics categories.
