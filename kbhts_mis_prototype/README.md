# KBHTS Management Information System (MIS) Prototype
**Course:** BNCT 1212 — Software Architecture (Bugema University, December 2026)  
**Organization:** Kampala Builders Hardware & Timber Supplies Ltd (Plot 48, Ndeeba–Masaka Rd, Kampala, Uganda)

## Architecture Overview (Three-Tier)
1. **Presentation Tier (`frontend/`)**: Responsive single-page application (`index.html`, `styles.css`, `app.js`) with role-based menus, live SVG tactical/strategic charts, printable tax invoices, and CSV export.
2. **Application & API Tier (`backend/server.py`, `backend/services.py`)**: Pure Python 3 HTTP REST JSON server enforcing RBAC, ACID inventory deductions, credit limit validation, tactical reorder/aging logic, and strategic margin/expansion analytics.
3. **Data Access Tier (`backend/database.py`, `kbhts_mis.db`)**: 12 normalized 3NF SQLite tables (`WAL` mode + foreign keys enabled) pre-seeded with realistic Ugandan hardware/timber SKUs, suppliers, contractors, and 6 months of historical sales.

## Quick Start (Defense Demo)
Double-click `start_prototype.bat` **or** run in PowerShell/Terminal:
```bash
cd kbhts_mis_prototype
python run_mis.py
```
Then open `http://127.0.0.1:8080` in your browser.

## Pre-Configured Demo Accounts
| Role | Username | Password | Primary Views |
| :--- | :--- | :--- | :--- |
| Managing Director | `director` | `Director@2026` | Full MIS, Strategic Margins, Expansion, Audit Logs, URA VAT |
| Operations Manager | `manager` | `Manager@2026` | Tactical Reorders, PO Approvals, Credit Overrides, Aging Debtors |
| Sales Clerk (POS) | `sales` | `Sales@2026` | POS Billing, Proforma Quotes, Cash/MoMo Repayments |
| Yard Storekeeper | `store` | `Store@2026` | Yard Stock, GRN Receiving, Stock Adjustments, Dispatch Queue |
| External Contractor | `contractor` | `Client@2026` | Credit Headroom, Invoices, Submit Proforma Quote Request |

## Running Automated Tests
```bash
python -m unittest discover -s tests -v
```
