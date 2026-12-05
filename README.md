# Munshi

A small, private helper for a shop that keeps its books in TallyPrime.

**Version 1: dues and reminders.** One page for billing staff that shows every customer who owes money, how much and for how long, with a WhatsApp button that opens a ready reminder message. Staff press Send themselves.

**Version 2: GST check before filing.** Reads a month's sales invoices and lists what would go wrong in GSTR-1, each with the Tally menu path to fix it: wrong or missing GSTIN, GSTIN on the ledger but not on the invoice, IGST vs CGST + SGST for the place of supply (SEZ customers take IGST), tax not matching the item rates (only a warning when freight or other charges are on the invoice), old 12% / 28% rates after GST 2.0 (22 Sep 2025), missing or short HSN, B2B invoices without e-Invoice (IRN), big invoices without e-Way Bill, duplicate and missing invoice numbers, optional vouchers. Problems from one customer or item are shown once with all their invoices.

- **Read only.** Munshi only sends Export requests to Tally; anything else is refused in code before it is sent.
- **Stays in the office.** Runs on an office PC, reads Tally over the office network, no cloud, no AI in version 1.
- **No installs.** Python 3.9 or newer, standard library only.

## Try it with the demo shop

```
python3 -m munshi dues --demo     # dues list in the terminal
python3 -m munshi web --demo      # dues page at http://localhost:8650, GST check at /gst
python3 -m munshi gstcheck --demo # GST check of last month in the terminal (--from / --to yyyy-mm-dd)
```

The demo uses a made up irrigation shop. Its WhatsApp links carry no phone number, so nothing can reach a real person. Each demo month has one of every common GST mistake planted in it, so the check has something to find.

## Use it with TallyPrime

1. In TallyPrime: F1 Help > Settings > Connectivity > Client/Server configuration: TallyPrime acts as Server (or Both), port 9000. The company must be open in Tally.
2. Copy `settings.example.json` to `settings.json` and set `tallyHost` (the PC running Tally), `shopPhone`, and a `pin` if other PCs will open the page.
3. `python3 -m munshi check` should print the number of customers.
4. `python3 -m munshi web`, then open `http://<this PC>:8650` from any office PC.

### Settings

| key | meaning |
|---|---|
| `ageingBasis` | `billDate`: days since the bill date. `dueDate`: Tally's overdue days (bill date + customer credit days) |
| `messageTemplate` | your own message; placeholders `{name} {amount} {date} {days} {shop} {shopPhone}` |
| `webHost` | `127.0.0.1` = this PC only, `0.0.0.0` = every PC on the office network (set a `pin`) |
| `homeState` | the shop's GST state; sales inside it should carry CGST + SGST |
| `hsnDigits` | 6 if last year's turnover was above ₹5 crore, else 4 |
| `eInvoice` | `true` if the shop must make e-Invoices for B2B sales |
| `eWayBillLimit` | invoice value above which an e-Way Bill is expected (₹50,000 in Andhra Pradesh) |

## Privacy

Munshi handles a real shop's customers, amounts and phone numbers, so:

- **Nothing leaves the office network.** Munshi talks only to Tally at the address in `settings.json`. No cloud, no AI, no analytics in versions 1 and 2. WhatsApp opens only when a person clicks the button.
- **Nothing real is saved in git.** `settings.json`, the `data/` folder and any spreadsheet, CSV, XML or PDF export are ignored. The repository holds code and a made up demo shop only.
- **Local files are owner only.** The reminder log (`data/`) is created readable by your user account alone. Keep the computer's disk encryption on.
- **The page is private by default.** It opens on this computer only (`webHost` 127.0.0.1). To open it to the office, a `pin` is required: without one Munshi refuses to start on real data.
- **Tally's port 9000 has no password and no encryption** (Tally's design). Limit it with Windows Firewall to the computers that need it.
- Do not paste real dues lists or GST findings into chats, issues or screenshots.

## Keyboard

↑ ↓ move · Enter send WhatsApp · Space show bills · / search · R read Tally again

## Tests

```
python3 -m unittest discover -s tests -p "test*.py"
```

Tests use a fake Tally that answers in Tally's XML shape, so they run anywhere.

## GST rules used (checked 3 Dec 2026)

- HSN digits by turnover: CBIC notification 78/2020 Central Tax ([GST Council PDF](https://www.gstcouncil.gov.in/sites/default/files/2024-05/notfctn-78-central-tax-english-2020.pdf)).
- GST 2.0 rates from 22 Sep 2025, sprinklers and drip irrigation at 5%: [GST Council FAQ](https://gstcouncil.gov.in/sites/default/files/2025-09/faq.pdf), [PIB](https://www.pib.gov.in/FactsheetDetails.aspx?Id=149269).
- Andhra Pradesh e-Way Bill within the state above ₹50,000: [commercial taxes circular](https://www.taxmanagementindia.com/visitor/detail_circular.asp?ID=57130).
- GSTIN check character: GSTN's base 36 rule, tested against published sample GSTINs.

These change. If a rule changes, edit `munshi/gst.py` (the rules are at the top) and the tests.

## Credits

The Tally request shape (inline report over a collection) and the Ledger and Bill field expressions follow [dhananjay1405/tally-mcp-server](https://github.com/dhananjay1405/tally-mcp-server) (MIT).
