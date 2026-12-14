"""
Checks for bot/messages.py.  Run from the bot folder:   py test_messages.py
Every line should start with OK. If one starts with FAIL, it says which message to fix.
"""
import re
import string

from messages import (BUTTONS, CANCEL_WORDS, HELP_WORDS, LIMITS, LIST_BUTTONS, NO_REPLY_TEXTS, NO_WORDS,
                      REMINDER_LINK_TEXT, REPLIES, SETTINGS, START_WORDS, STOP_WORDS, TEMPLATES, YES_WORDS,
                      clean, fit, is_word, msg, rs)

problems = []


def check(ok, text):
    if not ok:
        problems.append(text)


def fields(text):
    """Names inside {curly} brackets."""
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


# 1. Replies: fill in, no leftover brackets, not empty, within the text limit, clear key names.
for key, text in REPLIES.items():
    check(re.fullmatch(r"[A-Z][A-Z0-9_]*", key), f"reply name '{key}' must be UPPER_CASE")
    check(text.strip() != "", f"reply {key} is empty")
    filled = msg(key, **{f: "X" for f in fields(text)})
    check("{" not in filled and "}" not in filled, f"reply {key} has a stray bracket")
    check(len(filled) <= LIMITS["text"], f"reply {key} is too long")
    check("{{" not in text, f"reply {key} uses {{n}}, which is only for templates")
print("OK  " if not problems else "FAIL", f"{len(REPLIES)} replies")

# 2. Reminder link text.
before = len(problems)
filled = REMINDER_LINK_TEXT.format(**{f: "X" for f in fields(REMINDER_LINK_TEXT)})
check("{" not in filled, "reminder link text has a stray bracket")
print("OK  " if len(problems) == before else "FAIL", "reminder link text")

# 3. Buttons and list buttons: within 20 characters and unique.
before = len(problems)
for k, label in BUTTONS.items():
    check(0 < len(label) <= LIMITS["button"], f"button {k} '{label}' is longer than 20")
check(len(set(BUTTONS.values())) == len(BUTTONS), "two buttons have the same label")
for k, label in LIST_BUTTONS.items():
    check(0 < len(label) <= LIMITS["list_button"], f"list button {k} '{label}' is longer than 20")
print("OK  " if len(problems) == before else "FAIL", f"{len(BUTTONS)} buttons and {len(LIST_BUTTONS)} list buttons")

# 4. Templates: Meta's rules.
before = len(problems)
for name, t in TEMPLATES.items():
    body = t["body"]
    check(re.fullmatch(r"[a-z][a-z0-9_]*", name), f"template name '{name}' must be lower_case")
    nums = [int(x) for x in re.findall(r"\{\{(\d+)\}\}", body)]
    check(nums == list(range(1, len(nums) + 1)), f"{name}: blanks must be {{1}}, {{2}} ... in order")
    check(len(nums) == len(t["params"]) == len(t["example"]), f"{name}: blanks, params and example counts differ")
    check(not body.lstrip().startswith("{{"), f"{name}: body starts with a blank")
    check(not body.rstrip().endswith("}}"), f"{name}: body ends with a blank")
    check(not re.search(r"\}\}\s*\{\{", body), f"{name}: two blanks sit next to each other")
    check("\n" not in body and "\t" not in body and "     " not in body, f"{name}: line break, tab or 5 spaces")
    check(len(body) <= LIMITS["template_body"], f"{name}: body longer than 1024")
    words = len(re.sub(r"\{\{\d+\}\}", "", body).split())
    check(words >= 3 * len(nums), f"{name}: too many blanks for its length")
    check(len(t["footer"]) <= LIMITS["template_footer"] and "{{" not in t["footer"], f"{name}: footer problem")
    check(len(t["buttons"]) <= 3 and all(b in BUTTONS for b in t["buttons"]), f"{name}: button problem")
    check(all("\n" not in str(e) and str(e).strip() for e in t["example"]), f"{name}: bad example value")
    check(t["week"] and t["to"] in {"customer", "shopkeeper"} and t["when"], f"{name}: week/to/when missing")
print("OK  " if len(problems) == before else "FAIL", f"{len(TEMPLATES)} templates follow Meta's rules")

# 5. Word lists: whole message only, any case, extra spaces and punctuation ignored.
before = len(problems)
check(is_word("STOP", STOP_WORDS) and is_word("  Stop!! ", STOP_WORDS), "STOP not recognised")
check(not is_word("stopwatch charger", STOP_WORDS), "'stopwatch charger' wrongly read as STOP")
check(is_word("Band karo", STOP_WORDS) and is_word("بند", STOP_WORDS), "Roman/Urdu STOP not recognised")
check(is_word("start", START_WORDS) and is_word("Madad", HELP_WORDS), "START or HELP not recognised")
check(is_word("Ji haan", YES_WORDS) and is_word("nahin", NO_WORDS), "yes/no not recognised")
check(is_word("rehne do", CANCEL_WORDS), "cancel not recognised")
check(clean("Theek hai.") in NO_REPLY_TEXTS, "'Theek hai.' should get no reply")
groups = [STOP_WORDS, START_WORDS, HELP_WORDS, YES_WORDS, NO_WORDS, CANCEL_WORDS]
for i, a in enumerate(groups):
    for b in groups[i + 1:]:
        check(not (a & b), f"word in two lists: {a & b}")
print("OK  " if len(problems) == before else "FAIL", "STOP, START, HELP, yes/no and cancel words")

# 6. Settings and helpers.
before = len(problems)
check(all(isinstance(v, int) and v > 0 for v in SETTINGS.values()), "every setting must be a positive whole number")
check(SETTINGS["NAME_WAIT_SECONDS"] <= 60, "name wait longer than a minute feels slow")
check(rs(22560) == "22,560" and rs(14644.07) == "14,644.07" and rs(0) == "0", "money format wrong")
long_name = "Beta WM-140A Automatic 14 kg (Black)"
check(len(fit(long_name, LIMITS["list_row_title"])) <= 24 and fit("Sana", 24) == "Sana", "fit() wrong")
print("OK  " if len(problems) == before else "FAIL", f"{len(SETTINGS)} settings, money format, list-title shortening")

# Result.
print()
if problems:
    print(f"{len(problems)} problem(s) to fix:")
    for p in problems:
        print("  -", p)
    raise SystemExit(1)
print("All checks passed. Examples:")
print(" ", msg("ORDER_RECEIVED_ASK_NAME"))
print(" ", msg("UNKNOWN_MESSAGE"))
print(" ", msg("PAYMENT_CONFIRMED", amount=rs(22560), bill_no=2, shop="ABC Traders", balance=rs(0)))
body = TEMPLATES["invoice_pdf"]["body"]
for i, v in enumerate(TEMPLATES["invoice_pdf"]["example"], 1):
    body = body.replace("{{%d}}" % i, v)
print(" ", body)
