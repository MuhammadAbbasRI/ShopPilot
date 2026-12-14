# pdf
Owner: Abdul Hannan
Invoice PDF in English and Urdu (WBS task "PDF bill", Week 2).

## Use it
```python
from pdf.invoice import make_invoice_pdf
pdf_bytes = make_invoice_pdf(bill, shop)   # bill = GET /bills/{id}, shop = GET /shop
```
- One PDF for every bill status, as in Ali's design v1.2, section 14:
  - **draft:** DRAFT watermark and "Ref" number, no payment details (only the shopkeeper sees it)
  - **sent:** "Ref" number, "Not confirmed yet", valid-until time, how to pay
  - **confirmed:** bill number, paid and due, payments received, how to pay while money is due
  - **expired** and **cancelled:** stamped across the page
- The "includes sales tax" line prints only when `bill["show_tax"]` is true.
- Payment details come from `GET /shop`. If the bill ever carries its own copy (`bill["shop"]["payment_details"]`), that copy is used.
- Items the AI could not match (`needs_review`) are shown in red, with no price.
- Page size A5, one page for a normal bill, about 30 KB. The Noto fonts in `pdf/fonts` are embedded, so Urdu joins on any phone.
- English and Urdu wording is at the top of `invoice.py`. The layout is in `templates/invoice.html` and `templates/invoice.css`.

## See the samples
- **On the test server:** `https://<test server>/pdf/sample.pdf?status=sent`
  (also `confirmed`, `confirmed_partly_paid`, `sent_no_tax`, `draft`, `expired`, `cancelled`)
- **On your laptop**, from the repo root: `py -m pdf.preview` writes every sample to `pdf/out/` (not pushed).

The samples in `pdf/samples` are copies of Ali's API samples (v1.2). All demo data.

## Windows laptops: install Pango once
WeasyPrint needs the Pango text library. With MSYS2 installed (https://www.msys2.org):
```
C:\msys64\usr\bin\bash.exe -lc "pacman -S --noconfirm mingw-w64-ucrt-x86_64-pango"
```
`invoice.py` finds it in `C:\msys64\ucrt64\bin` by itself. Without Pango the PDF tests are skipped on your
laptop, but they always run on GitHub. The Docker image and GitHub Actions install Pango themselves.

## Tests
`py -m pytest pdf/tests` checks every status, the tax rule, the Urdu words, payment details, that names
typed by shopkeepers cannot break the page, and that every sample is a one-page PDF with the fonts inside.

## Fonts
Noto Sans and Noto Nastaliq Urdu, SIL Open Font License 1.1 (`fonts/OFL.txt`): free to use and share.
