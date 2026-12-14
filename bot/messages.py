"""
bot/messages.py - every message the ShopPilot WhatsApp bot sends, in one place.
Owner: Sarab (WBS task "Bot messages", Week 1). Language: short Roman Urdu.

HOW TO USE IN CODE
    from messages import msg, rs, BUTTONS, TEMPLATES
    text = msg("PAYMENT_CONFIRMED", amount=rs(22560), bill_no=2, shop="ABC Traders", balance=rs(0))

THE TWO KINDS OF MESSAGES
1. REPLIES   - normal text. Allowed only within 24 hours after that person last wrote to the bot.
               Free for the first 1,000 a month on our number, then billed.
2. TEMPLATES - pre-approved messages. Needed when the person has NOT written in the last 24 hours.
               Always billed (about Rs 4.2 each). Meta must approve them first (task "Invoice templates").
               {{1}}, {{2}} ... are Meta's blanks, filled in order from the "params" list.

RULES FOR ANYONE EDITING THIS FILE (run  py test_messages.py  after every edit)
- Change only the words inside the quotes. Never change {names} or {{numbers}}.
- Customers see the shared ShopPilot number, not the shop's, so name the shop in messages to customers.
- Short and clear. One idea per message. No emojis.
- Reply buttons: max 3, each label max 20 characters.
- List menus: button label max 20 characters, each row title max 24, max 10 rows.
- Template body: max 1024 characters, no line breaks, must not start or end with {{n}},
  two {{n}} must never sit next to each other. Template footer: max 60 characters, no {{n}}.
- Never put real customer names or phone numbers here. Examples use demo data only.
- Do not send a reply to every message: stickers, reactions and unknown numbers cost money and
  annoy people. Each entry below says WHEN it is sent.
"""

import re
import unicodedata

# ---------------------------------------------------------------------------
# WhatsApp limits (checked by test_messages.py)
# ---------------------------------------------------------------------------
LIMITS = {
    "text": 4096,             # normal reply
    "button": 20,             # reply-button label
    "list_button": 20,        # the button that opens a list menu
    "list_row_title": 24,     # each choice in a list menu
    "list_row_description": 72,
    "list_rows": 10,          # choices in one list menu, all sections together
    "template_body": 1024,
    "template_footer": 60,
}

# ---------------------------------------------------------------------------
# Timings and counts used with these messages (the team can change the numbers)
# ---------------------------------------------------------------------------
SETTINGS = {
    "NAME_WAIT_SECONDS": 15,        # after a forwarded order, wait this long for the name before asking
    "ORDER_TIMEOUT_MINUTES": 30,    # an order with no customer name is dropped after this
    "INVOICE_VALID_HOURS": 24,      # an invoice must be confirmed within this time
    "MAX_CHANGES": 2,               # a customer can ask for changes this many times per invoice
    "PIN_TRIES": 3,                 # wrong PINs allowed before a lock
    "PIN_LOCK_MINUTES": 30,
    "VOICE_MAX_SECONDS": 120,       # longer voice notes are not transcribed (costs money)
    "UNKNOWN_SENDER_REPLY_HOURS": 24,  # reply to an unknown number at most once in this time
    "LOW_STOCK_HOUR": 20,           # daily low-stock alert at 8 pm (Asia/Karachi)
    "PLAN_WARN_PERCENT": 90,
    "BUDGET_WARN_PERCENT": 80,
    "REMINDER_GAP_DAYS": 7,         # bot reminder (if switched on): once per bill per 7 days
}

# ---------------------------------------------------------------------------
# Words people type (lower case, compared after cleaning; Urdu script included)
# ---------------------------------------------------------------------------
STOP_WORDS = {"stop", "band", "band karo", "band karein", "unsubscribe", "بند"}
START_WORDS = {"start", "shuru", "chalu", "dobara shuru", "شروع"}
HELP_WORDS = {"help", "madad", "menu", "مدد"}
YES_WORDS = {"haan", "han", "ha", "ji", "jee", "ji haan", "yes", "ok", "theek", "ہاں", "جی"}
NO_WORDS = {"nahi", "nahin", "na", "no", "نہیں"}
CANCEL_WORDS = {"cancel", "rehne do", "chhoro", "chhor do", "chor do", "khatam", "ختم"}

# ---------------------------------------------------------------------------
# Reply-button labels (max 20 characters, unique)
# ---------------------------------------------------------------------------
BUTTONS = {
    "CONFIRM": "Confirm",
    "CHANGE": "Change",
    "PAID": "Paid",
    "NOT_PAID": "Not paid",
    "YES": "Haan",
    "NO": "Nahi",
    "CANCEL": "Cancel",
}

# Label of the button that opens a list menu (max 20 characters)
LIST_BUTTONS = {
    "CUSTOMER": "Customer chunein",
    "ITEM": "Item chunein",
    "SHOP": "Dukaan chunein",
}

# ---------------------------------------------------------------------------
# REPLIES (normal text, inside the 24-hour window)
# ---------------------------------------------------------------------------
REPLIES = {
    # =====================================================================
    # SHOPKEEPER - help and identity
    # =====================================================================
    # When: shopkeeper writes "help", "madad" or "menu".
    "HELP_SHOPKEEPER": (
        "ShopPilot ye kaam karta hai:\n"
        "1. Order forward karein aur customer ka naam likhein. Bill ban kar customer ko chala jayega.\n"
        "2. 'Ali ka khata' likhein: baqi raqam.\n"
        "3. 'Type-C cable ka stock' likhein: stock.\n"
        "4. 'Ali ka order deliver' likhein: delivered.\n"
        "5. Customers ke contact card share karein: save ho jayenge."
    ),
    # When: a number that is not a shopkeeper or a customer writes. Send at most once a day per number.
    "UNKNOWN_SENDER":
        "Assalam o Alaikum! Ye ShopPilot ka number hai, jo dukaanon ke bill bhejta hai. Aap ka number "
        "kisi dukaan ke saath save nahi. Agar aap dukaan wale hain to apni dukaan ka PIN likhein.",
    # When: the PIN is right; this number is now linked to the shop.
    "PIN_OK":
        "Shukriya, ye number {shop} ke saath jur gaya. Ab order forward kar sakte hain.",
    # When: the PIN is wrong.
    "PIN_WRONG":
        "PIN ghalat hai. {tries_left} koshish baqi hain.",
    # When: too many wrong PINs.
    "PIN_LOCKED":
        "Bohat dafa ghalat PIN likha gaya. {minutes} minute baad dobara koshish karein.",

    # =====================================================================
    # SHOPKEEPER - taking an order
    # =====================================================================
    # When: an order arrived and no customer name came with it or within 15 seconds after it.
    "ORDER_RECEIVED_ASK_NAME":
        "Order mil gaya. Ye kis customer ka hai? Naam likhein, jaise: Bilal Model Town",
    # When: the message has no items the parser could find.
    "ORDER_NO_ITEMS":
        "Is message mein koi item nahi mila. Order dobara bhejein, jaise: '2 Type-C cable, 1 Samsung 25W charger'.",
    # When: a new order arrives while the previous one still waits for a customer name.
    "ORDER_STILL_WAITING":
        "Pichle order ka customer naam abhi baqi hai. Pehle us ka naam likhein, ya 'cancel' likh kar chhor dein.",
    # When: the shopkeeper writes "cancel" while an order waits.
    "ORDER_CANCELLED":
        "Theek hai, ye order chhor diya.",
    # When: an order waited too long for a customer name and was dropped.
    "ORDER_TIMED_OUT":
        "Pichla order {minutes} minute tak customer ke naam ke baghair para raha, is liye band kar diya. "
        "Zaroorat ho to dobara forward karein.",
    # When: two or more saved customers match the typed name (sent with a list menu).
    "CUSTOMER_PICK":
        "'{name}' naam ke {count} customer hain. Sahi wala chunein:",
    # When: no saved customer matches the typed name.
    "CUSTOMER_NOT_FOUND":
        "'{name}' naam ka koi customer save nahi. Uska contact card yahan share karein ya dashboard pe add karein.",
    # When: the customer has no WhatsApp number saved, or never agreed to get bills (PDF goes to shopkeeper).
    "NO_PHONE_OR_CONSENT":
        "{customer} ka WhatsApp number ya ijazat save nahi, is liye invoice aap ko bhej raha hoon. "
        "Aap khud forward kar dein.",
    # When: the customer replied STOP earlier (PDF goes to shopkeeper instead).
    "CUSTOMER_OPTED_OUT":
        "{customer} ne ShopPilot ke messages band kiye hue hain, is liye invoice aap ko bhej raha hoon. "
        "Aap khud forward kar dein.",
    # When: an item could not be matched (sent with a list menu of likely products).
    "ITEM_NOT_UNDERSTOOD":
        "Ye item samajh nahi aaya: '{text}'. Sahi item chunein ya naam dobara likhein.",
    # When: a matched product has no price saved.
    "ITEM_NO_PRICE":
        "'{item}' ki qeemat save nahi. Dashboard pe qeemat daal kar order dobara bhejein.",
    # When: the order asks for more than the counted stock. The bill is still made.
    "STOCK_SHORT_WARNING":
        "Dhyan dein: {item} ka stock sirf {qty} hai aur order mein {ordered} hain. Bill phir bhi ban raha hai.",
    # When: the voice note could not be turned into text.
    "VOICE_NOT_CLEAR":
        "Voice note samajh nahi aaya. Dobara bolein ya likh kar bhej dein.",
    # When: the voice note is longer than the allowed time.
    "VOICE_TOO_LONG":
        "Voice note bohat lamba hai. {seconds} second se chhota bhejein ya likh kar bhej dein.",
    # When: the shopkeeper sends a photo that is not a payment screenshot (photo orders are Phase 2).
    "PHOTO_NOT_SUPPORTED":
        "Abhi tasveer se order nahi parh sakta. Order likh kar ya voice note mein bhejein.",
    # When: the shopkeeper sends a sticker, location, video or file the bot cannot use.
    "UNSUPPORTED_MESSAGE":
        "Is qisam ka message abhi samajh nahi sakta. Order likh kar ya voice note mein bhejein.",
    # When: the shopkeeper's text is not an order, a name, a command or a known word.
    "UNKNOWN_MESSAGE":
        "Ye message samajh nahi aaya. Order forward karein aur customer ka naam likhein, ya madad ke liye 'help' likhein.",
    # When: the invoice went to the customer.
    "INVOICE_SENT":
        "Invoice {customer} ko bhej diya. Total Rs {total}. Woh Confirm karein to aap ko bata dunga.",
    # When: WhatsApp could not deliver the invoice (for example the number is not on WhatsApp).
    "INVOICE_NOT_DELIVERED":
        "{customer} ko invoice nahi pohncha, shayad ye number WhatsApp pe nahi. PDF yahan bhej raha hoon, aap khud bhej dein.",
    # When: the shop has used 90% of this month's bills on its plan.
    "PLAN_LIMIT_NEAR":
        "Is mahine {limit} mein se {used} bill ban chuke hain.",
    # When: the shop has used all of this month's bills on its plan.
    "PLAN_LIMIT_REACHED":
        "Is mahine ke {limit} bill poore ho gaye. Mazeed bill ke liye plan upgrade karein.",
    # When: the shop's WhatsApp spending reaches 80% of its monthly budget.
    "BUDGET_NEAR":
        "Is mahine WhatsApp ka kharch Rs {spent} ho gaya hai. Aap ka budget Rs {budget} hai.",
    # When: the budget is used up. New invoices come to the shopkeeper as PDF instead.
    "BUDGET_REACHED":
        "Is mahine ka WhatsApp budget (Rs {budget}) poora ho gaya. Naye invoice ab aap ko aayenge, customer ko khud bhej dein.",

    # =====================================================================
    # SHOPKEEPER - saving customers from shared contact cards
    # =====================================================================
    # When: contact cards arrive (sent with Haan / Nahi buttons).
    "CONTACTS_CONSENT_ASK":
        "{count} contact mil gaye. Kya in customers ne WhatsApp pe bill lene ki ijazat di hai?",
    # When: the shopkeeper taps Haan.
    "CONTACTS_SAVED":
        "{saved} naye customer save ho gaye, {skipped} pehle se save the. Ab order forward kar ke sirf naam likhein.",
    # When: the shopkeeper taps Nahi.
    "CONTACTS_NOT_SAVED":
        "Theek hai, ye contact save nahi kiye. Customer se ijazat le kar dobara share karein.",
    # When: a contact card has no phone number.
    "CONTACT_NO_NUMBER":
        "'{name}' ke contact card mein number nahi, is liye save nahi hua.",

    # =====================================================================
    # SHOPKEEPER - after the customer acts
    # =====================================================================
    # When: the customer tapped Confirm.
    "CUSTOMER_CONFIRMED":
        "{customer} ne bill #{bill_no} confirm kar diya. Total Rs {total}.",
    # When: the customer wrote what to change.
    "CHANGE_FORWARD":
        "{customer} ne invoice mein change maanga hai: '{text}'. Bill theek kar ke dobara bhejein (change {n} of 2).",
    # When: the customer asked for a third change.
    "CHANGE_LIMIT_SHOPKEEPER":
        "{customer} teesri dafa change chahte hain. Unse seedha baat kar lein.",
    # When: an invoice was not confirmed within 24 hours.
    "INVOICE_EXPIRED_SHOPKEEPER":
        "{customer} ka invoice expire ho gaya. Naya bhejna ho to order dobara forward karein.",
    # When: the shopkeeper tapped Paid.
    "PAYMENT_MARKED_PAID":
        "Theek hai, {customer} ki Rs {amount} payment record ho gayi. Ab deliver kar dein.",
    # When: the shopkeeper tapped Paid but less than the bill came; correct the amount on the dashboard.
    "PAYMENT_PARTIAL_HINT":
        "Agar kam raqam aayi hai to dashboard pe sahi amount likh dein.",
    # When: the shopkeeper tapped Not paid.
    "PAYMENT_MARKED_NOT_PAID":
        "Theek hai, ye payment record nahi hui. {customer} ko bata diya hai.",
    # When: the shopkeeper taps Paid or Not paid again on the same screenshot.
    "PAYMENT_ALREADY_CHECKED":
        "Ye payment pehle hi check ho chuki hai.",
    # When: the shopkeeper marks an order delivered (dashboard or chat command).
    "DELIVERED":
        "Bill #{bill_no} ({customer}) delivered mark ho gaya.",
    # When: the bill is not confirmed yet, so it cannot be delivered.
    "DELIVER_NOT_CONFIRMED":
        "Bill #{bill_no} abhi confirm nahi hua, is liye deliver mark nahi ho sakta.",
    # When: the bill was already marked delivered.
    "DELIVER_ALREADY":
        "Bill #{bill_no} pehle hi delivered hai.",
    # When: a chat command names a bill or customer that cannot be found.
    "BILL_NOT_FOUND":
        "'{text}' se koi bill nahi mila. Customer ka naam ya bill number likhein.",
    # When: an action is tried on a cancelled bill.
    "BILL_ALREADY_CANCELLED":
        "Bill #{bill_no} cancel ho chuka hai, is liye ye kaam nahi ho sakta.",
    # When: the shopkeeper cancels a bill.
    "BILL_CANCELLED":
        "Bill #{bill_no} cancel ho gaya. Stock aur khata pehle jaisa kar diya.",

    # =====================================================================
    # SHOPKEEPER - chat commands (Abbas's "Chat commands" task)
    # =====================================================================
    # When: "Ali ka khata" and the customer owes money.
    "KHATA_REPLY":
        "{customer} ka baqi: Rs {balance}. Aakhri bill #{bill_no} ({date}).",
    # When: "Ali ka khata" and nothing is owed.
    "KHATA_CLEAR":
        "{customer} ka koi baqi nahi.",
    # When: "Type-C cable ka stock" and the stock is counted.
    "STOCK_REPLY":
        "{item}: stock {qty} {unit}.",
    # When: the stock of that item was never counted.
    "STOCK_NOT_COUNTED":
        "{item} ka stock abhi count nahi hua. Dashboard pe ginti daal dein.",
    # When: no product matches the name in the command.
    "ITEM_NOT_FOUND":
        "'{text}' naam ka koi item nahi mila. Model ya naam dobara likhein.",

    # =====================================================================
    # CUSTOMER
    # =====================================================================
    # When: the customer tapped Confirm.
    "CONFIRMED_THANKS":
        "Shukriya! {shop} ka bill #{bill_no} confirm ho gaya. Payment ke baad screenshot isi chat mein bhej dein.",
    # When: the customer sent a payment screenshot before tapping Confirm; the bill is confirmed for them.
    "CONFIRMED_BY_PAYMENT":
        "Shukriya! Payment ke saath aap ka order bhi confirm ho gaya (bill #{bill_no}). {shop} payment check kar ke batayega.",
    # When: the customer taps Confirm again on a bill that is already confirmed.
    "ALREADY_CONFIRMED":
        "Ye bill pehle hi confirm ho chuka hai. Payment ke baad screenshot isi chat mein bhej dein.",
    # When: the customer tapped Change.
    "CHANGE_ASK":
        "Bataiye kya change karna hai? Jaise: 'fan hata dein' ya '2 ki jagah 1 AC'.",
    # When: the customer wrote what to change.
    "CHANGE_RECEIVED":
        "Theek hai, {shop} ko bata diya. Woh naya invoice bhejenge.",
    # When: the customer asked for a third change.
    "CHANGE_LIMIT_REACHED":
        "Is invoice mein 2 dafa change ho chuka hai. Mazeed change ke liye seedha {shop} se baat karein.",
    # When: the customer tapped a button on an older invoice after a new one was sent.
    "OLD_INVOICE_TAPPED":
        "{shop} ne naya invoice bheja hai. Baraye meherbani naye invoice pe Confirm dabayein.",
    # When: the customer tapped Confirm after 24 hours.
    "INVOICE_EXPIRED_CUSTOMER":
        "Ye invoice expire ho gaya hai. {shop} aap ko naya invoice bhej dega.",
    # When: the customer tapped a button on an invoice the shop cancelled.
    "INVOICE_CANCELLED_CUSTOMER":
        "Ye invoice {shop} ne cancel kar diya hai. Sawal ho to dukaan se rabta karein.",
    # When: the shop cancelled a bill the customer had already confirmed.
    "BILL_CANCELLED_CUSTOMER":
        "{shop} ne bill #{bill_no} cancel kar diya hai. Sawal ho to dukaan se rabta karein.",
    # When: a screenshot arrived. OFF by default to save messages (team decision).
    "SCREENSHOT_RECEIVED":
        "Screenshot mil gaya. {shop} check kar ke batayega.",
    # When: the customer sends another screenshot for a bill that is already being checked.
    "SCREENSHOT_ALREADY_SENT":
        "Is bill ka screenshot pehle hi {shop} ko bhej diya hai. Woh check kar rahe hain.",
    # When: a screenshot arrived but the customer has no unpaid bill; it still goes to the shopkeeper.
    "NO_UNPAID_BILL":
        "Shukriya! Screenshot {shop} ko bhej diya hai, woh check kar ke batayenge.",
    # When: the customer's number is saved by two or more shops and the bot cannot tell which one
    #       (sent with a list menu of shop names).
    "SHOP_PICK":
        "Ye kis dukaan ke liye hai? Chunein:",
    # When: the shopkeeper tapped Paid and the full bill is paid.
    "PAYMENT_CONFIRMED":
        "Payment mil gayi: Rs {amount}, bill #{bill_no}. Shukriya! {shop} mein aap ka baqi: Rs {balance}.",
    # When: less than the bill was paid.
    "PAYMENT_PARTIAL":
        "Rs {amount} mil gaye, bill #{bill_no}. Is bill pe abhi Rs {due} baqi hain. Shukriya!",
    # When: the shopkeeper tapped Not paid.
    "PAYMENT_NOT_RECEIVED":
        "{shop} ko ye payment abhi nahi mili. Baraye meherbani dukaan se rabta karein.",
    # When: the order is marked delivered. OFF by default to save messages.
    "DELIVERED_CUSTOMER":
        "{shop}: aap ka order (bill #{bill_no}) deliver ho gaya. Shukriya!",
    # When: the customer writes or sends a voice note the bot does not handle (for example a question).
    #       The text goes to the shopkeeper with CUSTOMER_MESSAGE_FORWARD.
    "CUSTOMER_MESSAGE_RECEIVED":
        "Aap ka message {shop} ko bhej diya hai. Woh jald jawab denge.",
    # When: (to the SHOPKEEPER) passing on the customer's message.
    "CUSTOMER_MESSAGE_FORWARD":
        "{customer} ka message: '{text}'. Jawab apne number se de dein.",
    # When: the customer writes STOP (stops messages from every shop on ShopPilot).
    "STOP_CONFIRMED":
        "Theek hai, ab aap ko ShopPilot number se koi message nahi aayega. Dobara shuru karne ke liye START likhein.",
    # When: the customer writes START after STOP.
    "START_CONFIRMED":
        "Khush aamdeed! Ab aap ko dukaan ke bills aur yaad dehani dobara milengi.",

    # =====================================================================
    # ANYONE
    # =====================================================================
    # When: something broke on our side (server, database, WhatsApp error).
    "ERROR_GENERIC":
        "Maaf kijiye, kuch masla ho gaya. Thori dair baad dobara koshish karein.",
}

# Stickers, reactions, emoji-only texts and "ok / shukriya" from customers get NO reply (saves money).
NO_REPLY_TYPES = {"sticker", "reaction", "unsupported", "system", "ephemeral"}
NO_REPLY_TEXTS = {"ok", "okay", "theek", "theek hai", "shukriya", "thanks", "thank you", "jazakallah", "👍"}

# ---------------------------------------------------------------------------
# One-tap reminder link text (FREE: the shopkeeper sends it from his own WhatsApp
# through a wa.me link; Ali's GET /customers/{id}/reminder-link uses this text).
# ---------------------------------------------------------------------------
REMINDER_LINK_TEXT = (
    "Assalam o Alaikum {name}, {shop} ki taraf se yaad dehani: aap ke khate mein Rs {balance} baqi hain "
    "(pehla baqi bill #{bill_no}, {date}). Payment ho jaye to bata dein. Shukriya!"
)

# ---------------------------------------------------------------------------
# TEMPLATES - submitted to Meta (category UTILITY, language Urdu "ur").
# "week" says when the WBS needs it approved. "optional" ones are only for messages that would
# fall outside the 24-hour window; submit them after the required ones.
# ---------------------------------------------------------------------------
TEMPLATES = {
    "invoice_pdf": {
        "week": "W2 (Invoice templates)",
        "to": "customer",
        "when": "The invoice goes to the customer (new invoice, or again after a change).",
        "header": "DOCUMENT (the invoice PDF)",
        "body": (
            "Assalam o Alaikum {{1}}, {{2}} ne aap ka invoice bheja hai. Total: Rs {{3}}. "
            "Payment: {{4}}. Ye invoice {{5}} tak valid hai. "
            "Theek hai to Confirm dabayein, kuch badalna ho to Change."
        ),
        "footer": "ShopPilot | Band karne ke liye STOP likhein",
        "buttons": ["CONFIRM", "CHANGE"],
        "params": ["customer name", "shop name", "total", "payment details", "expiry date and time"],
        "example": ["Sana Iqbal", "ABC Traders", "110,400", "DEMO Bank 0000-0000 / JazzCash 0300-0000000",
                    "8 Dec, 6:12 pm"],
    },
    "payment_check": {
        "week": "W2 (Invoice templates)",
        "to": "shopkeeper",
        "when": "A customer sent a payment screenshot.",
        "header": "IMAGE (the payment screenshot)",
        "body": (
            "Payment check: {{1}} ne {{2}} ke liye Rs {{3}} ka screenshot bheja hai. "
            "Apne bank ya JazzCash app mein check kar ke batayein."
        ),
        "footer": "ShopPilot",
        "buttons": ["PAID", "NOT_PAID"],
        "params": ["customer name", "'bill #3', or 'khata' when no bill matched", "amount"],
        "example": ["Usman Raza", "bill #2", "22,560"],
    },
    "low_stock_daily": {
        "week": "W3 (Live number)",
        "to": "shopkeeper",
        "when": "Once a day at 8 pm, only if an item newly became low or out. Never-counted items are skipped.",
        "header": None,
        "body": (
            "Stock alert: {{1}} ({{2}}) mein {{3}} item kam aur {{4}} khatam hain. "
            "Kam: {{5}}. Khatam: {{6}}. Maal aaye to dashboard pe purchase entry kar dein."
        ),
        "footer": "ShopPilot",
        "buttons": [],
        "params": ["shop name", "date", "low count", "out count", "low items (max 5, then '+N aur')",
                   "out items (max 5, or 'koi nahi')"],
        "example": ["ABC Traders", "7 Dec", "2", "2", "AC-18INV (2 set), WM-140A Black (1)",
                    "WM-100 10 kg, WM-100 Lite 8 kg"],
    },
    "weekly_summary": {
        "week": "W3 (Live number)",
        "to": "shopkeeper",
        "when": "Once a week, only for shops with the weekly summary switched on.",
        "header": None,
        "body": (
            "Haftawar hisaab: {{1}} ({{2}}). Bill: {{3}}, sale Rs {{4}}, wusooli Rs {{5}}, "
            "sab customers ka baqi Rs {{6}}. Tafseel dashboard pe dekhein."
        ),
        "footer": "ShopPilot",
        "buttons": [],
        "params": ["shop name", "week dates", "bills confirmed", "sales total", "money received", "unpaid total"],
        "example": ["ABC Traders", "1-7 Dec", "2", "310,560", "288,000", "22,560"],
    },
    "payment_reminder": {
        "week": "optional",
        "to": "customer",
        "when": "OFF by default. Opted-in customers with a balance, at most once per bill every 7 days.",
        "header": None,
        "body": (
            "Assalam o Alaikum {{1}}, {{2}} ka bill #{{3}} ({{4}}) ka Rs {{5}} abhi baqi hai. "
            "Payment kar ke screenshot isi chat mein bhej dein. Shukriya."
        ),
        "footer": "Messages band karne ke liye STOP likhein",
        "buttons": [],
        "params": ["customer name", "shop name", "bill number", "bill date", "amount due"],
        "example": ["Usman Raza", "ABC Traders", "2", "7 Dec", "22,560"],
    },
    "payment_received": {
        "week": "optional",
        "to": "customer",
        "when": "The shopkeeper tapped Paid more than 24 hours after the customer's last message.",
        "header": None,
        "body": (
            "Payment receipt: {{1}} ne aap ki Rs {{2}} ki payment ({{3}}) wusool kar li hai. "
            "Aap ka baqi: Rs {{4}}. Shukriya."
        ),
        "footer": "ShopPilot",
        "buttons": [],
        "params": ["shop name", "amount", "'bill #3' or 'khata'", "balance"],
        "example": ["ABC Traders", "22,560", "bill #2", "0"],
    },
    "invoice_expired_shop": {
        "week": "optional",
        "to": "shopkeeper",
        "when": "An invoice expired more than 24 hours after the shopkeeper's last message.",
        "header": None,
        "body": (
            "Invoice expire: {{1}} ka Rs {{2}} wala invoice 24 ghante mein confirm nahi hua. "
            "Naya bhejna ho to order dobara forward karein."
        ),
        "footer": "ShopPilot",
        "buttons": [],
        "params": ["customer name", "total"],
        "example": ["Sana Iqbal", "96,000"],
    },
    "order_confirmed_shop": {
        "week": "optional",
        "to": "shopkeeper",
        "when": "A customer confirmed more than 24 hours after the shopkeeper's last message.",
        "header": None,
        "body": (
            "Order confirm: {{1}} ne bill #{{2}} confirm kar diya. Total Rs {{3}}, "
            "ab payment ka intezar hai."
        ),
        "footer": "ShopPilot",
        "buttons": [],
        "params": ["customer name", "bill number", "total"],
        "example": ["Sana Iqbal", "3", "96,000"],
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def msg(key: str, **values) -> str:
    """Return a reply with its {placeholders} filled in. A missing value raises KeyError on purpose."""
    return REPLIES[key].format(**values)


def rs(amount: float) -> str:
    """Rupees for messages: 22560 -> '22,560', 14644.07 -> '14,644.07'."""
    return f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.2f}"


def fit(text: str, limit: int) -> str:
    """Shorten text to fit a WhatsApp limit, e.g. a list row title (24): 'Beta WM-140A Automatic 14 kg' -> 'Beta WM-140A Automatic…'."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def clean(text: str) -> str:
    """Lower case, no extra spaces or punctuation at the ends, so 'STOP!!' and ' Stop ' both become 'stop'."""
    text = unicodedata.normalize("NFKC", str(text)).strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .!?,؟۔")


def is_word(text: str, words: set) -> bool:
    """True only if the WHOLE message is one of the words: 'stop' yes, 'stopwatch charger' no."""
    return clean(text) in words
