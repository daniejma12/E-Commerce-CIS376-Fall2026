from sqlalchemy import select
from .models import Product

SORT_OPTIONS = {
    "name_asc": (Product.name.asc(),),
    "name_desc": (Product.name.desc(),),
    "price_asc": (Product.price.asc(), Product.name.asc()),
    "price_desc": (Product.price.desc(), Product.name.asc()),
    "newest": (Product.created_at.desc(), Product.id.desc()),
}

def escape_like(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def catalog_query(search="", category_id=None, sort="name_asc"):
    query = select(Product).where(Product.is_active.is_(True))
    search = (search or "").strip()
    if search:
        pattern = f"%{escape_like(search)}%"
        query = query.where(
            Product.name.ilike(pattern, escape="\\")
            | Product.description.ilike(pattern, escape="\\")
        )
    if category_id:
        query = query.where(Product.category_id == category_id)
    return query.order_by(*SORT_OPTIONS.get(sort, SORT_OPTIONS["name_asc"]))