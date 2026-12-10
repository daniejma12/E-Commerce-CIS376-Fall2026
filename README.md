# Mini E-Commerce Platform

CIS 376 team project (Fall 2026). A server-rendered e-commerce web application built with Flask, SQLAlchemy and Bootstrap. Customers can browse products, register, keep a cart, check out, view orders and use a wishlist. Administrators manage products, customers and orders.

## Features

**Customers**
- Browse, search, filter by category and sort products
- Register, log in, log out, update profile and change password
- Shopping cart and checkout with form validation
- Order history and order details (customers see only their own orders)
- Wishlist: add, remove and view saved products

**Administrators**
- Inventory: create, edit and delete products and categories
- Customers: search, create, edit, enable/disable and delete accounts
- Orders: list, filter by status, view details, and update status

**Order status workflow:** Confirmed → Processing → Completed. An order can be Cancelled from Confirmed or Processing. Other changes are rejected.

## Technology

- Python 3.11 or newer
- Flask, SQLAlchemy 2, Pydantic 2 (form validation), pwdlib with Argon2 (password hashing)
- Bootstrap 5 (loaded from a CDN)
- SQLite by default; MySQL supported through `DATABASE_URL`
- pytest for automated tests

## Setup

1. Get the code and open the project folder.
   ```bash
   git clone https://github.com/daniejma12/E-Commerce-CIS376-Fall2026.git
   cd E-Commerce-CIS376-Fall2026
   ```

2. Create a virtual environment and install the dependencies.

   Windows (PowerShell):
   ```powershell
   python -m venv .venv
   Set-ExecutionPolicy -Scope Process Bypass
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   macOS / Linux:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. (Optional) Copy `.env.example` to `.env` and set `SECRET_KEY`. Leave `DATABASE_URL` unset to use SQLite.

4. Create the database and sample data.
   ```bash
   python seed.py
   ```
   If you have an older `instance/mini_shop.db`, delete it first so the new tables are created.

5. Start the application.
   ```bash
   python app.py
   ```
   Open http://127.0.0.1:8000 in your browser.

## Default accounts

| Role | Login |
|------|-------|
| Administrator (`/admin/login`) | username `admin`, password `changeme` |
| Customer | Register a new account at `/register` |

Change the admin password before using the application outside local development.

## Running the tests

```bash
python -m pytest
```

Tests use a temporary database, so they never touch your real data.

## Using MySQL (optional)

Create a database, then set `DATABASE_URL` in `.env`:

```
DATABASE_URL=mysql+pymysql://mini_shop:password@localhost/mini_shop
```

Run `python seed.py` again to create the tables.

## Project structure

```
app.py              Development entry point
seed.py             Creates tables and sample data
mini_shop/
  main.py           Flask routes (customer and admin)
  models.py         Database models
  schemas.py        Form validation
  services.py       Catalog query and order status rules
  database.py       Database connection
templates/          Jinja2 pages (admin pages in templates/admin)
static/             Stylesheet
tests/              Automated tests
```

## Security notes

- Every form submission is protected with a CSRF token.
- Passwords are hashed with Argon2 and never stored in plain text.
- Admin pages require an administrator login.
- Set `SECRET_KEY` and `SESSION_COOKIE_SECURE=True` (HTTPS) before any real deployment.

## Known limitations

- Payment is not implemented. Checkout is a mock and collects no payment.
- The shopping cart is stored in the browser session. It survives login but is cleared on logout or after the 30-minute session timeout.
- Tested on SQLite. MySQL has not been fully tested.
- Cross-browser, performance and security-scan testing were not performed.

## Team

Jayden Edulamudi, Angad Dev Kang, Preston Lloyd, Daniel Martin
