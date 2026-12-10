"""Flask routes for the server-rendered customer and admin pages."""

import os
import secrets
from datetime import timedelta
from decimal import Decimal
from .services import ORDER_STATUSES, can_transition, catalog_query

from flask import (
    Flask,
    abort,
    flash,
    g,
    get_flashed_messages,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from pydantic import ValidationError
from sqlalchemy import func, select, update

from .database import SessionLocal
from .models import (
    Admin,
    Category,
    Cart,
    CartItem,
    Customer,
    Order,
    OrderItem,
    Product,
    Wishlist,
    WishlistItem,
)
from .schemas import (
    AdminCustomerForm,
    CheckoutForm,
    ProductForm,
    ProfileForm,
    RegisterForm,
)


app = Flask(
    __name__,
    template_folder="../templates",
    static_folder="../static",
)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,  # Change to True when deployed with HTTPS.
)


def get_db():
    """Open one database session for the current web request."""
    if "database" not in g:
        g.database = SessionLocal()
    return g.database


@app.teardown_appcontext
def close_db(error=None):
    database = g.pop("database", None)
    if database is not None:
        database.close()


@app.before_request
def prepare_session():
    session.permanent = True
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)


@app.context_processor
def shared_page_values():
    messages = [
        {"category": category, "text": text}
        for category, text in get_flashed_messages(with_categories=True)
    ]
    return {
        "csrf_token": session.get("csrf_token", ""),
        "messages": messages,
        "cart_count": sum(session.get("cart", {}).values()),
        "current_admin": session.get("admin_username"),
        "current_customer": current_customer(),
    }


def check_csrf():
    saved_token = session.get("csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    if not saved_token or not secrets.compare_digest(saved_token, submitted_token):
        abort(400, description="Invalid form security token")


def require_admin():
    if "admin_id" not in session:
        flash("Please log in as an administrator.", "danger")
        return redirect(url_for("admin_login"), code=303)
    return None


def find_or_404(model, item_id):
    item = get_db().get(model, item_id)
    if item is None:
        abort(404)
    return item


def cart_rows():
    saved_cart = session.get("cart", {})
    product_ids = [int(product_id) for product_id in saved_cart]
    products = (
        get_db().scalars(select(Product).where(Product.id.in_(product_ids))).all()
        if product_ids
        else []
    )
    rows = []
    for product in products:
        quantity = int(saved_cart.get(str(product.id), 0))
        if quantity > 0:
            rows.append(
                {
                    "product": product,
                    "quantity": quantity,
                    "line_total": product.price * quantity,
                }
            )
    return rows


def persist_customer_cart(customer_id, cart):
    if customer_id is None:
        return

    database = get_db()
    saved_cart = database.scalar(select(Cart).where(Cart.customer_id == customer_id))
    if saved_cart is None:
        saved_cart = Cart(customer_id=customer_id)
        database.add(saved_cart)
        database.flush()

    saved_cart.items.clear()
    database.flush()
    for product_id, quantity in cart.items():
        quantity = int(quantity)
        if quantity > 0:
            saved_cart.items.append(
                CartItem(product_id=int(product_id), quantity=min(quantity, 99))
            )
    database.commit()


def restore_customer_cart(customer_id, guest_cart=None):
    database = get_db()
    saved_cart = database.scalar(select(Cart).where(Cart.customer_id == customer_id))
    saved = {
        str(item.product_id): item.quantity
        for item in (saved_cart.items if saved_cart else [])
    }
    merged = dict(saved)
    for product_id, quantity in (guest_cart or {}).items():
        merged[str(product_id)] = min(
            99,
            int(merged.get(str(product_id), 0)) + int(quantity),
        )
    persist_customer_cart(customer_id, merged)
    return merged

def parse_quantity(quantity_str):
    text = str(quantity_str or "").strip()
    if not text.isdigit():
        return None
    quantity_int = int(text)
    if quantity_int < 1 or quantity_int > 99:
        return None
    return quantity_int


@app.route("/api/health")
def health_check():
    return {"status": "ok"}


@app.route("/")
def catalog():
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "name_asc")
    category_raw = request.args.get("category", "")
    category_id = int(category_raw) if category_raw.isdigit() else None
    products = get_db().scalars(catalog_query(search, category_id, sort)).all()
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return render_template("catalog.html", products=products, categories=categories,
                           search=search, sort=sort, selected_category=category_id)

@app.route("/products/<int:product_id>")
def product_detail(product_id):
    product = find_or_404(Product, product_id)
    if not product.is_active:
        abort(404)
    customer = current_customer()
    in_wishlist = bool(
        customer
        and customer.wishlist
        and any(i.product_id == product.id for i in customer.wishlist.items)
    )
    return render_template("product_detail.html", product=product, in_wishlist=in_wishlist)


@app.route("/cart/items/<int:product_id>", methods=["POST"])
def add_to_cart(product_id):
    check_csrf()
    product = find_or_404(Product, product_id)
    if not product.is_active:
        abort(404)

    quantity_str = request.form.get("quantity", "1").strip()
    quantity_int = parse_quantity(quantity_str)
    if quantity_int is None:
        flash("Invalid quantity", "danger")
        return redirect(request.referrer or url_for("catalog"), code=303)
    
    cart = session.get("cart", {})
    key = str(product.id)
    updated_quantity = int(cart.get(key, 0)) + quantity_int
    if updated_quantity > 99:
        flash("Maximum quantity is 99", "danger")
        return redirect(request.referrer or url_for("catalog"), code=303)

    cart[key] = updated_quantity
    session["cart"] = cart
    persist_customer_cart(current_customer().id if current_customer() else None, cart)
    flash(f"Added {product.name} to your cart.", "success")
    return redirect(request.referrer or url_for("catalog"), code=303)


@app.route("/cart")
def view_cart():
    rows = cart_rows()
    total = sum((row["line_total"] for row in rows), Decimal("0.00"))
    return render_template("cart.html", rows=rows, total=total)


@app.route("/cart/items/<int:product_id>/remove", methods=["POST"])
def remove_from_cart(product_id):
    check_csrf()
    cart = session.get("cart", {})
    cart.pop(str(product_id), None)
    session["cart"] = cart
    persist_customer_cart(current_customer().id if current_customer() else None, cart)
    flash("Item removed from the cart.", "success")
    return redirect(url_for("view_cart"), code=303)


@app.route("/cart/items/<int:product_id>/quantity", methods=["POST"])
def update_cart_quantity(product_id):
    check_csrf()
    cart = session.get("cart", {})
    key = str(product_id)
    if key not in cart:
        flash("That item is not in your cart.", "danger")
        return redirect(url_for("view_cart"), code=303)

    quantity = parse_quantity(request.form.get("quantity", "").strip())
    if quantity is None:
        flash("Quantity must be between 1 and 99.", "danger")
        return redirect(url_for("view_cart"), code=303)

    cart[key] = quantity
    session["cart"] = cart
    persist_customer_cart(current_customer().id if current_customer() else None, cart)
    flash("Cart quantity updated.", "success")
    return redirect(url_for("view_cart"), code=303)


@app.route("/checkout")
def checkout_page():
    rows = cart_rows()
    if not rows:
        flash("Your cart is empty.", "danger")
        return redirect(url_for("view_cart"), code=303)
    total = sum((row["line_total"] for row in rows), Decimal("0.00"))
    return render_template("checkout.html", rows=rows, total=total, form=(
            {"name": current_customer().full_name, "email": current_customer().email}
            if current_customer()
            else {}
        ), errors=[])


@app.route("/checkout", methods=["POST"])
def submit_checkout():
    check_csrf()
    rows = cart_rows()
    if not rows:
        flash("Your cart is empty.", "danger")
        return redirect(url_for("view_cart"), code=303)

    total = sum((row["line_total"] for row in rows), Decimal("0.00"))
    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "address": request.form.get("address", ""),
    }
    try:
        form = CheckoutForm(**values)
    except ValidationError as error:
        return (
            render_template(
                "checkout.html",
                rows=rows,
                total=total,
                form=values,
                errors=[item["msg"] for item in error.errors()],
            ),
            422,
        )

    customer = current_customer()
    order = Order(
        customer_id=customer.id if customer else None,
        customer_name=form.name,
        email=str(form.email),
        address=form.address,
        total=total,
    )
    for row in rows:
        product = row["product"]
        order.items.append(
            OrderItem(
                product_id=product.id,
                product_name=product.name,
                quantity=row["quantity"],
                price_at_purchase=product.price,
            )
        )
    database = get_db()
    database.add(order)
    database.commit()
    database.refresh(order)
    session["cart"] = {}
    persist_customer_cart(customer.id if customer else None, {})
    session["order_ids"] = session.get("order_ids", []) + [order.id]
    return redirect(url_for("order_confirmation", order_id=order.id), code=303)


@app.route("/orders/<int:order_id>/confirmation")
def order_confirmation(order_id):
    order = find_or_404(Order, order_id)
    customer = current_customer()
    owner = customer is not None and order.customer_id == customer.id
    if order_id not in session.get("order_ids", []) and not owner:
        abort(404)
    return render_template("confirmation.html", order=order)


@app.route("/admin/login")
def admin_login_page():
    return render_template("admin/login.html")


@app.route("/admin/login", methods=["POST"])
def admin_login():
    check_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    admin = get_db().scalar(select(Admin).where(Admin.username == username))
    if admin and admin.check_password(password):
        session.clear()
        session["admin_id"] = admin.id
        session["admin_username"] = admin.username
        flash("Welcome to the admin area.", "success")
        return redirect(url_for("admin_dashboard"), code=303)
    flash("Invalid username or password.", "danger")
    return redirect(url_for("admin_login_page"), code=303)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog"), code=303)


@app.route("/admin")
def admin_dashboard():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    products = get_db().scalars(select(Product).order_by(Product.name)).all()
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return render_template(
        "admin/dashboard.html",
        products=products,
        categories=categories,
    )


def product_form_page(product=None, values=None, errors=None):
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return (
        render_template(
            "admin/product_form.html",
            product=product,
            categories=categories,
            form=values or {},
            errors=errors or [],
        ),
        422 if errors else 200,
    )


def validate_product(values):
    try:
        return ProductForm(**values), []
    except ValidationError as error:
        return None, [item["msg"] for item in error.errors()]


def product_form_values():
    return {
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "price": request.form.get("price", ""),
        "image_url": request.form.get("image_url", ""),
        "category_id": request.form.get("category_id", ""),
        "is_active": request.form.get("is_active") == "on",
    }


def category_is_valid(category_id):
    return category_id.isdigit() and get_db().get(Category, int(category_id)) is not None


@app.route("/admin/products/new")
def admin_product_new_page():
    return require_admin() or product_form_page()


@app.route("/admin/products/new", methods=["POST"])
def admin_product_new():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category.")
    if errors:
        return product_form_page(values=values, errors=errors)
    get_db().add(Product(**form.model_dump()))
    get_db().commit()
    flash("Product created.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/products/<int:product_id>/edit")
def admin_product_edit_page(product_id):
    return require_admin() or product_form_page(product=find_or_404(Product, product_id))


@app.route("/admin/products/<int:product_id>/edit", methods=["POST"])
def admin_product_edit(product_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    product = find_or_404(Product, product_id)
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category.")
    if errors:
        return product_form_page(product=product, values=values, errors=errors)
    for field, value in form.model_dump().items():
        setattr(product, field, value)
    get_db().commit()
    flash("Product updated.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/products/<int:product_id>/delete", methods=["POST"])
def admin_product_delete(product_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    get_db().delete(find_or_404(Product, product_id))
    get_db().commit()
    flash("Product deleted.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories", methods=["POST"])
def admin_category_new():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    clean_name = request.form.get("name", "").strip()
    existing = get_db().scalar(select(Category).where(Category.name == clean_name))
    if not clean_name:
        flash("Category name is required.", "danger")
    elif existing:
        flash("That category already exists.", "danger")
    else:
        get_db().add(Category(name=clean_name))
        get_db().commit()
        flash("Category created.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories/<int:category_id>/rename", methods=["POST"])
def admin_category_rename(category_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    category = find_or_404(Category, category_id)
    clean_name = request.form.get("name", "").strip()
    duplicate = get_db().scalar(
        select(Category).where(Category.name == clean_name, Category.id != category.id)
    )
    if not clean_name or duplicate:
        flash("Enter a unique category name.", "danger")
    else:
        category.name = clean_name
        get_db().commit()
        flash("Category renamed.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories/<int:category_id>/delete", methods=["POST"])
def admin_category_delete(category_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    category = find_or_404(Category, category_id)
    if category.products:
        flash("Move or delete this category's products first.", "danger")
    else:
        get_db().delete(category)
        get_db().commit()
        flash("Category deleted.", "success")
    return redirect(url_for("admin_dashboard"), code=303)

def current_customer():
    """Return the logged-in, active customer (or None), cached per request."""
    if "customer" not in g:
        customer = None
        customer_id = session.get("customer_id")
        if customer_id:
            customer = get_db().get(Customer, customer_id)
            if customer is None or not customer.is_active:
                session.pop("customer_id", None)
                customer = None
        g.customer = customer
    return g.customer


def safe_next(target):
    """Allow only same-site relative paths as post-login destinations."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("catalog")


def require_customer():
    if current_customer() is None:
        flash("Please log in to continue.", "danger")
        return redirect(url_for("login_page", next=request.full_path.rstrip("?")), code=303)
    return None


def back_or(endpoint, **values):
    referrer = request.referrer or ""
    if referrer.startswith(request.host_url):
        return redirect(referrer, code=303)
    return redirect(url_for(endpoint, **values), code=303)


# ---- customer accounts --------------------------------------------------------

@app.route("/register")
def register_page():
    return render_template("register.html", form={}, errors=[])


@app.route("/register", methods=["POST"])
def register():
    check_csrf()
    values = {
        "first_name": request.form.get("first_name", ""),
        "last_name": request.form.get("last_name", ""),
        "phone_number": request.form.get("phone_number", ""),
        "email": request.form.get("email", ""),
        "password": request.form.get("password", ""),
        "confirm_password": request.form.get("confirm_password", ""),
    }
    errors = []
    form = None
    try:
        form = RegisterForm(**values)
    except ValidationError as error:
        errors = [item["msg"] for item in error.errors()]
    if form is not None:
        if not form.passwords_match():
            errors.append("Passwords do not match.")
        email = str(form.email).lower()
        if get_db().scalar(select(Customer).where(func.lower(Customer.email) == email)):
            errors.append("That email address is already in use.")
    if errors:
        values.pop("password"), values.pop("confirm_password")
        return render_template("register.html", form=values, errors=errors), 422
    customer = Customer(
        email=email,
        first_name=form.first_name,
        last_name=form.last_name,
        phone_number=form.phone_number,
    )
    customer.set_password(form.password)
    get_db().add(customer)
    get_db().commit()
    guest_cart = dict(session.get("cart", {}))
    session.clear()
    session["customer_id"] = customer.id
    session["cart"] = restore_customer_cart(customer.id, guest_cart)
    g.pop("customer", None)
    flash("Welcome! Your account has been created.", "success")
    return redirect(url_for("catalog"), code=303)


@app.route("/login")
def login_page():
    return render_template("login.html", next=request.args.get("next", ""))


@app.route("/login", methods=["POST"])
def login():
    check_csrf()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    next_url = request.form.get("next", "")
    customer = get_db().scalar(select(Customer).where(func.lower(Customer.email) == email))
    if customer is None or not customer.check_password(password):
        flash("Incorrect email or password.", "danger")
        return redirect(url_for("login_page", next=next_url), code=303)
    if not customer.is_active:
        flash("This account has been disabled. Please contact an administrator.", "danger")
        return redirect(url_for("login_page"), code=303)
    guest_cart = dict(session.get("cart", {}))
    session.clear()
    session["customer_id"] = customer.id
    session["cart"] = restore_customer_cart(customer.id, guest_cart)
    g.pop("customer", None)
    flash("You are now logged in.", "success")
    return redirect(safe_next(next_url), code=303)


@app.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog"), code=303)


@app.route("/profile")
def profile_page():
    return require_customer() or render_template("profile.html", form={}, errors=[])


@app.route("/profile", methods=["POST"])
def profile_update():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    customer = current_customer()
    values = {
        "first_name": request.form.get("first_name", ""),
        "last_name": request.form.get("last_name", ""),
        "phone_number": request.form.get("phone_number", ""),
        "email": request.form.get("email", ""),
    }
    errors = []
    form = None
    try:
        form = ProfileForm(**values)
    except ValidationError as error:
        errors = [item["msg"] for item in error.errors()]
    new_password = request.form.get("new_password", "")
    if form is not None:
        email = str(form.email).lower()
        duplicate = get_db().scalar(
            select(Customer).where(func.lower(Customer.email) == email, Customer.id != customer.id)
        )
        if duplicate:
            errors.append("That email address is already in use.")
    if new_password:
        if not customer.check_password(request.form.get("current_password", "")):
            errors.append("Current password is incorrect.")
        elif len(new_password) < 8:
            errors.append("New password must be at least 8 characters.")
    if errors:
        return render_template("profile.html", form=values, errors=errors), 422
    customer.first_name, customer.last_name = form.first_name, form.last_name
    customer.phone_number, customer.email = form.phone_number, email
    if new_password:
        customer.set_password(new_password)
    get_db().commit()
    flash("Profile updated.", "success")
    return redirect(url_for("profile_page"), code=303)


def own_order_or_404(order_id):
    order = find_or_404(Order, order_id)
    customer = current_customer()
    if customer is None or order.customer_id != customer.id:
        abort(404)
    return order


@app.route("/orders")
def order_history():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    orders = get_db().scalars(
        select(Order)
        .where(Order.customer_id == current_customer().id)
        .order_by(Order.created_at.desc(), Order.id.desc())
    ).all()
    return render_template("orders.html", orders=orders)


@app.route("/orders/<int:order_id>")
def order_detail(order_id):
    return require_customer() or render_template("order_detail.html", order=own_order_or_404(order_id))


# ---- wishlist ---------------------------------------------------------------

def wishlist_for(customer):
    if customer.wishlist is None:
        wishlist = Wishlist(customer=customer)
        get_db().add(wishlist)
        get_db().flush()
    return customer.wishlist


@app.route("/wishlist")
def wishlist_page():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    wishlist = current_customer().wishlist
    items = [i for i in (wishlist.items if wishlist else []) if i.product.is_active]
    return render_template("wishlist.html", items=items)


@app.route("/wishlist/items/<int:product_id>", methods=["POST"])
def wishlist_add(product_id):
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    product = find_or_404(Product, product_id)
    if not product.is_active:
        abort(404)
    wishlist = wishlist_for(current_customer())
    if any(i.product_id == product.id for i in wishlist.items):
        flash(f"{product.name} is already in your wishlist.", "success")
    else:
        wishlist.items.append(WishlistItem(product_id=product.id))
        get_db().commit()
        flash(f"Saved {product.name} to your wishlist.", "success")
    return back_or("wishlist_page")


@app.route("/wishlist/items/<int:product_id>/remove", methods=["POST"])
def wishlist_remove(product_id):
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    wishlist = current_customer().wishlist
    line = next((i for i in (wishlist.items if wishlist else []) if i.product_id == product_id), None)
    if line is not None:
        wishlist.items.remove(line)
        get_db().commit()
    flash("Removed from your wishlist.", "success")
    return redirect(url_for("wishlist_page"), code=303)


# ---- administrator: customers -------------------------------------------------

def admin_customer_form_page(customer=None, values=None, errors=None):
    return (
        render_template(
            "admin/customer_form.html",
            customer=customer,
            form=values or {},
            errors=errors or [],
        ),
        422 if errors else 200,
    )


def customer_form_values():
    return {
        "first_name": request.form.get("first_name", ""),
        "last_name": request.form.get("last_name", ""),
        "phone_number": request.form.get("phone_number", ""),
        "email": request.form.get("email", ""),
    }


def validate_customer_form(values, customer, password):
    errors, form = [], None
    try:
        form = AdminCustomerForm(**values)
    except ValidationError as error:
        errors = [item["msg"] for item in error.errors()]
    if form is not None:
        duplicate = get_db().scalar(
            select(Customer).where(
                func.lower(Customer.email) == str(form.email).lower(),
                Customer.id != (customer.id if customer else 0),
            )
        )
        if duplicate:
            errors.append("That email address is already in use.")
    if password and len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if customer is None and not password:
        errors.append("A password is required for a new account.")
    return form, errors


@app.route("/admin/customers")
def admin_customers():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    search = request.args.get("q", "").strip()
    query = select(Customer).order_by(Customer.last_name, Customer.first_name)
    if search:
        pattern = f"%{search.lower()}%"
        query = query.where(
            func.lower(Customer.email).like(pattern)
            | func.lower(Customer.first_name).like(pattern)
            | func.lower(Customer.last_name).like(pattern)
        )
    return render_template(
        "admin/customers.html", customers=get_db().scalars(query).all(), search=search
    )


@app.route("/admin/customers/new")
def admin_customer_new_page():
    return require_admin() or admin_customer_form_page()


@app.route("/admin/customers/new", methods=["POST"])
def admin_customer_new():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    values = customer_form_values()
    password = request.form.get("password", "")
    form, errors = validate_customer_form(values, None, password)
    if errors:
        return admin_customer_form_page(values=values, errors=errors)
    customer = Customer(
        email=str(form.email).lower(),
        first_name=form.first_name,
        last_name=form.last_name,
        phone_number=form.phone_number,
    )
    customer.set_password(password)
    get_db().add(customer)
    get_db().commit()
    flash("Customer account created.", "success")
    return redirect(url_for("admin_customers"), code=303)


@app.route("/admin/customers/<int:customer_id>/edit")
def admin_customer_edit_page(customer_id):
    return require_admin() or admin_customer_form_page(customer=find_or_404(Customer, customer_id))


@app.route("/admin/customers/<int:customer_id>/edit", methods=["POST"])
def admin_customer_edit(customer_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    values = customer_form_values()
    password = request.form.get("password", "")
    form, errors = validate_customer_form(values, customer, password)
    if errors:
        return admin_customer_form_page(customer=customer, values=values, errors=errors)
    customer.first_name, customer.last_name = form.first_name, form.last_name
    customer.phone_number, customer.email = form.phone_number, str(form.email).lower()
    if password:
        customer.set_password(password)
    get_db().commit()
    flash("Customer updated.", "success")
    return redirect(url_for("admin_customers"), code=303)


@app.route("/admin/customers/<int:customer_id>/toggle", methods=["POST"])
def admin_customer_toggle(customer_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    customer.is_active = not customer.is_active
    get_db().commit()
    flash(f"Account {'enabled' if customer.is_active else 'disabled'}.", "success")
    return redirect(url_for("admin_customers"), code=303)


@app.route("/admin/customers/<int:customer_id>/delete", methods=["POST"])
def admin_customer_delete(customer_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    # Keep order records for the business; detach them from the deleted account.
    get_db().execute(update(Order).where(Order.customer_id == customer.id).values(customer_id=None))
    get_db().delete(customer)
    get_db().commit()
    flash("Customer account deleted. Past orders were kept.", "success")
    return redirect(url_for("admin_customers"), code=303)


# ---- administrator: orders ---------------------------------------------------

@app.route("/admin/orders")
def admin_orders():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    status = request.args.get("status", "")
    query = select(Order).order_by(Order.created_at.desc(), Order.id.desc())
    if status in ORDER_STATUSES:
        query = query.where(Order.status == status)
    return render_template(
        "admin/orders.html",
        orders=get_db().scalars(query).all(),
        statuses=ORDER_STATUSES,
        selected_status=status,
    )


@app.route("/admin/orders/<int:order_id>")
def admin_order_detail(order_id):
    return require_admin() or render_template(
        "admin/order_detail.html",
        order=find_or_404(Order, order_id),
        statuses=ORDER_STATUSES,
        can_transition=can_transition,
    )


@app.route("/admin/orders/<int:order_id>/status", methods=["POST"])
def admin_order_status(order_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    order = find_or_404(Order, order_id)
    new_status = request.form.get("status", "")
    if new_status not in ORDER_STATUSES or not can_transition(order.status, new_status):
        flash(f"An order that is {order.status} cannot change to '{new_status}'.", "danger")
        return redirect(url_for("admin_order_detail", order_id=order.id), code=303)
    order.status = new_status
    get_db().commit()
    flash(f"Order #{order.id} is now {new_status}.", "success")
    return redirect(url_for("admin_order_detail", order_id=order.id), code=303)


@app.route("/favicon.ico")
def favicon():
    return "", 204

@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404
