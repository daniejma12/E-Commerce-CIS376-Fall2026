import re

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import mini_shop.main as main_module
from mini_shop.database import Base
from mini_shop.models import (
    Admin,
    Category,
    Cart,
    Customer,
    Order,
    Product,
)


@pytest.fixture()
def database_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)
    with factory() as database:
        category = Category(name="Test")
        database.add(category)
        database.flush()
        database.add(
            Product(
                name="Test Product",
                description="Example",
                price="10.00",
                category=category,
            )
        )
        admin = Admin(username="admin")
        admin.set_password("test-password")
        database.add(admin)
        database.commit()
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(database_factory, monkeypatch):
    monkeypatch.setattr(main_module, "SessionLocal", database_factory)
    main_module.app.config.update(TESTING=True, SECRET_KEY="test-secret-key")
    with main_module.app.test_client() as test_client:
        yield test_client


def csrf_from(response):
    html = response.get_data(as_text=True)
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_catalog_lists_products(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Test Product" in response.get_data(as_text=True)


def test_health_endpoint(client):
    assert client.get("/api/health").get_json() == {"status": "ok"}


def test_add_to_cart(client):
    csrf = csrf_from(client.get("/"))
    response = client.post(
        "/cart/items/1",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Cart (1)" in response.get_data(as_text=True)


def test_admin_page_requires_login(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_admin_can_log_in(client):
    csrf = csrf_from(client.get("/admin/login"))
    response = client.post(
        "/admin/login",
        data={
            "csrf_token": csrf,
            "username": "admin",
            "password": "test-password",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Inventory" in response.get_data(as_text=True)


def test_checkout_creates_order(client, database_factory):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Student Tester",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Order received" in response.get_data(as_text=True)
    with database_factory() as database:
        order = database.scalar(select(Order))
        assert order is not None
        assert order.items[0].product_name == "Test Product"


def create_customer(database_factory, email="customer@example.com", password="test-password"):
    with database_factory() as database:
        customer = Customer(
            email=email,
            first_name="Case",
            last_name="Customer",
            phone_number="555-0100",
        )
        customer.set_password(password)
        database.add(customer)
        database.commit()
        database.refresh(customer)
        return customer.id


def login_customer(client, email="customer@example.com", password="test-password"):
    csrf = csrf_from(client.get("/login"))
    return client.post(
        "/login",
        data={"csrf_token": csrf, "email": email, "password": password},
        follow_redirects=True,
    )


def login_admin(client):
    csrf = csrf_from(client.get("/admin/login"))
    return client.post(
        "/admin/login",
        data={"csrf_token": csrf, "username": "admin", "password": "test-password"},
        follow_redirects=True,
    )

#Test Category and Product Details
def test_TC_CAT_01_active_catalog_and_product_details(client, database_factory):
    with database_factory() as database:
        category = database.scalar(select(Category))
        database.add(Product(
            name="Hidden Product",
            description="Not available",
            price="5.00",
            category=category,
            is_active=False,
        ))
        database.commit()

    response = client.get("/")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Test Product" in html
    assert "Hidden Product" not in html
    assert client.get("/products/1").status_code == 200
    assert client.get("/products/2").status_code == 404


def test_TC_CAT_02_search_name_description_and_theme(client):
    assert "Test Product" in client.get("/?q=Test").get_data(as_text=True)
    assert "Test Product" in client.get("/?q=Example").get_data(as_text=True)
    assert "No products match" in client.get("/?q=missing").get_data(as_text=True)


def test_TC_CAT_03_filter_by_category(client, database_factory):
    with database_factory() as database:
        category = database.scalar(select(Category))
        category_id = category.id

    response = client.get(f"/?category={category_id}")
    assert response.status_code == 200
    assert "Test Product" in response.get_data(as_text=True)

#Test Account Management
def test_TC_ACC_01_register_customer(client, database_factory):
    csrf = csrf_from(client.get("/register"))
    response = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "first_name": "New",
            "last_name": "Customer",
            "phone_number": "555-0123",
            "email": "new@example.com",
            "password": "password123",
            "confirm_password": "password123",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with database_factory() as database:
        assert database.scalar(
            select(Customer).where(Customer.email == "new@example.com")
        ) is not None


def test_TC_ACC_02_reject_invalid_registration(client):
    csrf = csrf_from(client.get("/register"))
    response = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "first_name": "A",
            "last_name": "Customer",
            "phone_number": "",
            "email": "not-an-email",
            "password": "short",
            "confirm_password": "different",
        },
        follow_redirects=False,
    )
    assert response.status_code == 422
    html = response.get_data(as_text=True)
    assert "Passwords do not match" in html or "valid email" in html


def test_TC_ACC_03_login_customer(client, database_factory):
    create_customer(database_factory)
    assert "Incorrect" not in login_customer(client).get_data(as_text=True)
    assert client.get("/profile").status_code == 200


def test_TC_ACC_04_logout_customer(client, database_factory):
    create_customer(database_factory)
    login_customer(client)
    csrf = csrf_from(client.get("/"))
    response = client.post(
        "/logout",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert client.get("/profile", follow_redirects=False).status_code == 303


def test_TC_ACC_05_edit_profile(client, database_factory):
    create_customer(database_factory)
    login_customer(client)
    csrf = csrf_from(client.get("/profile"))
    response = client.post(
        "/profile",
        data={
            "csrf_token": csrf,
            "first_name": "Updated",
            "last_name": "Person",
            "phone_number": "555-0199",
            "email": "updated@example.com",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with database_factory() as database:
        customer = database.scalar(select(Customer).where(Customer.email == "updated@example.com"))
        assert customer is not None
        assert customer.full_name == "Updated Person"


def test_TC_ACC_06_view_profile(client, database_factory):
    create_customer(database_factory)
    login_customer(client)
    response = client.get("/profile")
    assert response.status_code == 200
    assert "Case" in response.get_data(as_text=True)

#Test Cart functionality
def test_TC_CART_01_add_product(client):
    csrf = csrf_from(client.get("/"))
    response = client.post(
        "/cart/items/1",
        data={"csrf_token": csrf, "quantity": "2"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Cart (2)" in response.get_data(as_text=True)


def test_TC_CART_02_remove_product(client):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/cart"))
    response = client.post(
        "/cart/items/1/remove",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert "Your cart is empty" in response.get_data(as_text=True)


def test_TC_CART_03_edit_quantity(client):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf, "quantity": "1"})
    csrf = csrf_from(client.get("/cart"))
    response = client.post(
        "/cart/items/1/quantity",
        data={"csrf_token": csrf, "quantity": "2"},
        follow_redirects=True,
    )
    assert "Quantity: 2" in response.get_data(as_text=True)


def test_TC_CART_04_save_customer_cart_in_database(client, database_factory):
    customer_id = create_customer(database_factory)
    login_customer(client)
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    with database_factory() as database:
        cart = database.scalar(select(Cart).where(Cart.customer_id == customer_id))
        assert cart is not None
        assert len(cart.items) == 1


def test_TC_CART_05_merge_guest_cart_on_login(client, database_factory):
    create_customer(database_factory)
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf, "quantity": "2"})
    login_customer(client)
    response = client.get("/cart")
    assert "Quantity: 2" in response.get_data(as_text=True)

#test checkout functionality
def test_TC_CHECK_01_checkout_creates_displayable_order(client):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Checkout Student",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
        follow_redirects=True,
    )
    assert "Order received" in response.get_data(as_text=True)


def test_TC_CHECK_02_invalid_checkout_preserves_cart(client):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={"csrf_token": csrf, "name": "A", "email": "bad", "address": "short"},
        follow_redirects=False,
    )
    assert response.status_code == 422
    assert "Cart (1)" in client.get("/").get_data(as_text=True)


def test_TC_CHECK_03_replay_cannot_create_duplicate_order(client, database_factory):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Student",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
    )
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Student",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
    )
    assert response.status_code == 303
    with database_factory() as database:
        assert len(database.scalars(select(Order)).all()) == 1


def test_TC_CHECK_04_success_redirect_and_notification(client):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Student",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
        follow_redirects=True,
    )
    html = response.get_data(as_text=True)
    assert "Order received" in html
    assert response.status_code == 200

#Test Order Management
def test_TC_ORD_01_view_own_order_details(client, database_factory):
    customer_id = create_customer(database_factory)
    login_customer(client)
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Case Customer",
            "email": "customer@example.com",
            "address": "100 College Avenue",
        },
        follow_redirects=True,
    )
    assert "Order received" in response.get_data(as_text=True)
    with database_factory() as database:
        order = database.scalar(select(Order).where(Order.customer_id == customer_id))
        order_id = order.id
    detail = client.get(f"/orders/{order_id}")
    assert detail.status_code == 200
    assert "Test Product" in detail.get_data(as_text=True)


#Test Wishlist functionality
def test_TC_WISH_01_add_and_remove_wishlist(client, database_factory):
    create_customer(database_factory)
    login_customer(client)
    csrf = csrf_from(client.get("/products/1"))
    client.post(
        "/wishlist/items/1",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    html = client.get("/wishlist").get_data(as_text=True)
    assert "Test Product" in html
    csrf = csrf_from(client.get("/wishlist"))
    client.post(
        "/wishlist/items/1/remove",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert "Test Product" not in client.get("/wishlist").get_data(as_text=True)


def test_TC_WISH_02_view_wishlist(client, database_factory):
    create_customer(database_factory)
    login_customer(client)
    response = client.get("/wishlist")
    assert response.status_code == 200
    assert "wishlist" in response.get_data(as_text=True).lower()


#Test admin functionality
def test_TC_ADMIN_01_view_customer_accounts(client, database_factory):
    create_customer(database_factory)
    login_admin(client)
    response = client.get("/admin/customers")
    assert response.status_code == 200
    assert "customer@example.com" in response.get_data(as_text=True)


def test_TC_ADMIN_02_create_customer_account(client):
    login_admin(client)
    csrf = csrf_from(client.get("/admin/customers/new"))
    response = client.post(
        "/admin/customers/new",
        data={
            "csrf_token": csrf,
            "first_name": "Admin",
            "last_name": "Created",
            "phone_number": "",
            "email": "admin-created@example.com",
            "password": "password123",
        },
        follow_redirects=True,
    )
    assert "Customer account created" in response.get_data(as_text=True)


def test_TC_ADMIN_03_edit_customer_account(client, database_factory):
    customer_id = create_customer(database_factory)
    login_admin(client)
    csrf = csrf_from(client.get(f"/admin/customers/{customer_id}/edit"))
    response = client.post(
        f"/admin/customers/{customer_id}/edit",
        data={
            "csrf_token": csrf,
            "first_name": "Edited",
            "last_name": "Customer",
            "phone_number": "555-0111",
            "email": "edited@example.com",
            "password": "",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with database_factory() as database:
        customer = database.get(Customer, customer_id)
        assert customer.email == "edited@example.com"
        assert customer.full_name == "Edited Customer"


def test_TC_ADMIN_04_delete_customer_account(client, database_factory):
    customer_id = create_customer(database_factory)
    login_admin(client)
    csrf = csrf_from(client.get("/admin/customers"))
    response = client.post(
        f"/admin/customers/{customer_id}/delete",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with database_factory() as database:
        assert database.get(Customer, customer_id) is None


def test_TC_ADMIN_05_view_and_update_customer_orders(client, database_factory):
    customer_id = create_customer(database_factory)
    with database_factory() as database:
        customer = database.get(Customer, customer_id)
        order = Order(
            customer=customer,
            customer_name="Case Customer",
            email="customer@example.com",
            address="100 College Avenue",
            total="10.00",
            status="Confirmed",
        )
        database.add(order)
        database.commit()
        database.refresh(order)
        order_id = order.id

    login_admin(client)
    assert "Customer" in client.get("/admin/orders").get_data(as_text=True)
    detail = client.get(f"/admin/orders/{order_id}")
    assert detail.status_code == 200
    csrf = csrf_from(detail)
    response = client.post(
        f"/admin/orders/{order_id}/status",
        data={"csrf_token": csrf, "status": "Processing"},
        follow_redirects=True,
    )
    assert "now Processing" in response.get_data(as_text=True)


def test_TC_ADMIN_06_manage_products_and_categories(client, database_factory):
    login_admin(client)
    csrf = csrf_from(client.get("/admin"))
    category = client.post(
        "/admin/categories",
        data={"csrf_token": csrf, "name": "New Category"},
        follow_redirects=True,
    )
    assert "Category created" in category.get_data(as_text=True)

    with database_factory() as database:
        new_category = database.scalar(
            select(Category).where(Category.name == "New Category")
        )
        category_id = new_category.id

    csrf = csrf_from(client.get("/admin/products/new"))
    response = client.post(
        "/admin/products/new",
        data={
            "csrf_token": csrf,
            "name": "New Product",
            "description": "Created by admin",
            "price": "25.00",
            "image_url": "",
            "category_id": str(category_id),
            "is_active": "on",
        },
        follow_redirects=True,
    )
    assert "Product created" in response.get_data(as_text=True)

    with database_factory() as database:
        product = database.scalar(select(Product).where(Product.name == "New Product"))
        product_id = product.id
    csrf = csrf_from(client.get(f"/admin/products/{product_id}/edit"))
    client.post(
        f"/admin/products/{product_id}/edit",
        data={
            "csrf_token": csrf,
            "name": "Renamed Product",
            "description": "Updated",
            "price": "30.00",
            "image_url": "",
            "category_id": str(category_id),
            "is_active": "on",
        },
        follow_redirects=True,
    )
    csrf = csrf_from(client.get("/admin"))
    client.post(
        f"/admin/products/{product_id}/delete",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    with database_factory() as database:
        assert database.get(Product, product_id) is None

#Test UI navigation edge cases.
def test_TC_UI_01_navigation_edge_cases_and_validation(client):
    assert client.get("/").status_code == 200
    assert client.get("/does-not-exist").status_code == 404
    csrf = csrf_from(client.get("/"))
    response = client.post(
        "/cart/items/1",
        data={"csrf_token": csrf, "quantity": "0"},
        follow_redirects=True,
    )
    assert "Invalid quantity" in response.get_data(as_text=True)
