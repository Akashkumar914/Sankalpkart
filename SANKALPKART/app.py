
import os
import re
import secrets
from pathlib import Path

from flask import Flask, render_template, request, abort, redirect, url_for

from admin_routes import (
    admin_bp,
    ensure_website_settings,
    DEFAULT_WEBSITE_SETTINGS,
)
from database import get_db_connection
from supabase import create_client


# ==================================================
# FLASK APPLICATION CONFIGURATION
# ==================================================

app = Flask(__name__)


# ==================================================
# SUPABASE CONNECTION
# ==================================================

from supabase import create_client

SUPABASE_URL = os.environ.get(
    "SUPABASE_URL", ""
).strip()

# Support both environment variable names
SUPABASE_SECRET_KEY = (
    os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
)

supabase = None

if SUPABASE_URL and SUPABASE_SECRET_KEY:
    if not SUPABASE_URL.startswith("https://"):
        raise RuntimeError("Invalid Supabase URL")

    supabase = create_client(
        SUPABASE_URL,
        SUPABASE_SECRET_KEY
    )


PROJECT_FOLDER = Path(__file__).resolve().parent
SECRET_KEY_FILE = PROJECT_FOLDER / ".flask_secret_key"


def get_secret_key():
    """Load or generate a persistent Flask secret key."""

    secret_key = os.environ.get("FLASK_SECRET_KEY")

    if secret_key:
        return secret_key

    if SECRET_KEY_FILE.exists():
        secret_key = SECRET_KEY_FILE.read_text(
            encoding="utf-8"
        ).strip()

        if secret_key:
            return secret_key

    secret_key = secrets.token_hex(32)

    try:
        with SECRET_KEY_FILE.open("x", encoding="utf-8") as key_file:
            key_file.write(secret_key)

    except FileExistsError:
        secret_key = SECRET_KEY_FILE.read_text(
            encoding="utf-8"
        ).strip()

    except OSError as error:
        raise RuntimeError(
            "Cannot save the Flask secret key. "
            "Set FLASK_SECRET_KEY in your environment."
        ) from error

    return secret_key


app.config["SECRET_KEY"] = get_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("COOKIE_SECURE", "0") == "1"
)


# ==================================================
# REGISTER ADMIN BLUEPRINT
# ==================================================

app.register_blueprint(admin_bp)


# ==================================================
# WEBSITE SETTINGS AVAILABLE IN ALL TEMPLATES
# ==================================================

@app.context_processor
def inject_website_settings():
    """
    Make business name, phone, WhatsApp and other settings
    available in every template, including product_details.html.
    """

    ensure_website_settings()

    with get_db_connection() as connection:
        rows = connection.execute(
            """
            SELECT setting_key, setting_value
            FROM website_settings
            """
        ).fetchall()

    settings = dict(DEFAULT_WEBSITE_SETTINGS)

    settings.update({
        row["setting_key"]: row["setting_value"]
        for row in rows
    })

    # Convert phone numbers into digits-only format.
    whatsapp_number = str(
        settings.get("whatsapp_number") or ""
    )

    phone_number = str(
        settings.get("phone_number") or ""
    )

    whatsapp_digits = re.sub(
        r"\D", "", whatsapp_number
    )

    phone_digits = re.sub(
        r"\D", "", phone_number
    )

    return {
        "site_settings": settings,
        "whatsapp_digits": whatsapp_digits,
        "phone_digits": phone_digits,
    }


# ==================================================
# PRODUCT CATEGORIES
# ==================================================

MAIN_CATEGORIES = [
    "Furniture",
    "Electronics",
]


FURNITURE_SUBCATEGORIES = [
    "Centre Table",
    "Dressing Table",
    "Sofa",
    "Bed",
    "Wardrobe",
    "Dining Table",
    "Office Furniture",
    "Other Furniture",
]


ELECTRONICS_SUBCATEGORIES = [
    "Refrigerator",
    "Dishwasher",
    "LED TV",
    "LED Panel Light",
    "Washing Machine",
    "Battery & Inverter",
    "Projector",
    "Cooler",
    "Water Purifier",
    "Other Electronics",
]


# ==================================================
# INFER MAIN CATEGORY
# ==================================================

def infer_main_category(subcategory):
    """Determine the main category from an existing subcategory."""

    value = (subcategory or "").strip().lower()

    furniture_terms = [
        "furniture",
        "centre table",
        "dressing table",
        "sofa",
        "bed",
        "wardrobe",
        "dining table",
    ]

    if any(term in value for term in furniture_terms):
        return "Furniture"

    return "Electronics"


# ==================================================
# PRODUCT DATABASE MIGRATIONS
# ==================================================

def ensure_product_columns():
    """
    Add missing product columns without deleting existing records.
    """

    with get_db_connection() as connection:

        columns = {
            column["name"]
            for column in connection.execute(
                "PRAGMA table_info(products)"
            ).fetchall()
        }

        had_main_category = "main_category" in columns

        migrations = {
            "product_code": (
                "ALTER TABLE products "
                "ADD COLUMN product_code TEXT DEFAULT ''"
            ),

            "base_price": (
                "ALTER TABLE products "
                "ADD COLUMN base_price REAL DEFAULT 0"
            ),

            "extra_money": (
                "ALTER TABLE products "
                "ADD COLUMN extra_money REAL NOT NULL DEFAULT 0"
            ),

            "id_count": (
                "ALTER TABLE products "
                "ADD COLUMN id_count INTEGER NOT NULL DEFAULT 1"
            ),

            "visible": (
                "ALTER TABLE products "
                "ADD COLUMN visible INTEGER NOT NULL DEFAULT 1"
            ),

            "main_category": (
                "ALTER TABLE products "
                "ADD COLUMN main_category TEXT NOT NULL "
                "DEFAULT 'Electronics'"
            ),
        }

        for column_name, sql in migrations.items():

            if column_name not in columns:
                connection.execute(sql)

        # Classify existing products when main_category is first created.

        if not had_main_category:

            rows = connection.execute(
                "SELECT id, category FROM products"
            ).fetchall()

            for row in rows:

                connection.execute(
                    """
                    UPDATE products
                    SET main_category = ?
                    WHERE id = ?
                    """,
                    (
                        infer_main_category(row["category"]),
                        row["id"],
                    ),
                )

        else:

            rows = connection.execute(
                """
                SELECT id, category
                FROM products
                WHERE main_category IS NULL
                OR TRIM(main_category) = ''
                """
            ).fetchall()

            for row in rows:

                connection.execute(
                    """
                    UPDATE products
                    SET main_category = ?
                    WHERE id = ?
                    """,
                    (
                        infer_main_category(row["category"]),
                        row["id"],
                    ),
                )


# ==================================================
# PRODUCT PRICE LABEL
# ==================================================

def make_price_label(product):
    """
    Display ID quantity and extra money instead of the normal price.
    """

    id_count = int(product.get("id_count") or 1)
    extra_money = float(product.get("extra_money") or 0)

    if id_count == 1:
        label = "1 SINGLE ID"
    else:
        label = f"{id_count} DOUBLE ID"

    if extra_money > 0:
        formatted_extra = (
            f"{extra_money:,.2f}".rstrip("0").rstrip(".")
        )

        label += f" + ₹{formatted_extra} EXTRA"

    return label


# ==================================================
# GET PRODUCTS
# ==================================================

def get_products(search_query="", category=""):
    """Return visible products matching search and category."""

    sql = """
        SELECT *
        FROM products
        WHERE visible = 1
    """

    parameters = []

    if search_query:

        sql += """
            AND (
                name LIKE ?
                OR brand LIKE ?
                OR category LIKE ?
                OR product_code LIKE ?
            )
        """

        pattern = f"%{search_query}%"

        parameters.extend([
            pattern,
            pattern,
            pattern,
            pattern,
        ])

    if category and category in MAIN_CATEGORIES:
        sql += " AND main_category = ?"
        parameters.append(category)

    sql += " ORDER BY id DESC"

    with get_db_connection() as connection:
        rows = connection.execute(
            sql,
            parameters
        ).fetchall()

    products = []

    for row in rows:

        product = dict(row)
        product["price_label"] = make_price_label(product)

        products.append(product)

    return products


# ==================================================
# HOME PAGE
# ==================================================

@app.route("/")
def home():

    ensure_product_columns()

    latest_products = get_products()[:8]

    furniture_count = len(
        get_products(category="Furniture")
    )

    electronics_count = len(
        get_products(category="Electronics")
    )

    return render_template(
        "index.html",
        products=latest_products,
        furniture_count=furniture_count,
        electronics_count=electronics_count,
    )


# ==================================================
# FURNITURE PAGE
# ==================================================

@app.route("/furniture")
def furniture_page():

    ensure_product_columns()

    search_query = request.args.get(
        "q", ""
    ).strip()[:100]

    products = get_products(
        search_query=search_query,
        category="Furniture",
    )

    return render_template(
        "category_page.html",
        products=products,
        main_category="Furniture",
        page_title="Furniture",
        page_description=(
            "Discover furniture that brings comfort, "
            "function and style to your home."
        ),
        search_query=search_query,
        subcategories=FURNITURE_SUBCATEGORIES,
    )


# ==================================================
# ELECTRONICS PAGE
# ==================================================

@app.route("/electronics")
def electronics_page():

    ensure_product_columns()

    search_query = request.args.get(
        "q", ""
    ).strip()[:100]

    products = get_products(
        search_query=search_query,
        category="Electronics",
    )

    return render_template(
        "category_page.html",
        products=products,
        main_category="Electronics",
        page_title="Electronics",
        page_description=(
            "Explore electronics and home appliances "
            "for everyday living."
        ),
        search_query=search_query,
        subcategories=ELECTRONICS_SUBCATEGORIES,
    )


# ==================================================
# ALL PRODUCTS / OLD URL SUPPORT
# ==================================================

@app.route("/products")
def product_list():

    ensure_product_columns()

    search_query = request.args.get(
        "q", ""
    ).strip()[:100]

    requested_category = request.args.get(
        "category", ""
    ).strip()

    if requested_category.lower() == "furniture":

        if search_query:
            return redirect(
                url_for(
                    "furniture_page",
                    q=search_query
                )
            )

        return redirect(url_for("furniture_page"))

    electronics_categories = {
        "electronics",
        "refrigerators",
        "refrigerator",
        "dishwasher",
        "dishwashers",
        "led tvs",
        "washing machines",
        "batteries & inverters",
        "projectors",
        "coolers",
        "water purifiers",
        "home appliances",
    }

    if requested_category.lower() in electronics_categories:

        if search_query:
            return redirect(
                url_for(
                    "electronics_page",
                    q=search_query
                )
            )

        return redirect(url_for("electronics_page"))

    products = get_products(
        search_query=search_query
    )

    return render_template(
        "index.html",
        products=products,
        furniture_count=len(
            get_products(category="Furniture")
        ),
        electronics_count=len(
            get_products(category="Electronics")
        ),
    )


# ==================================================
# PRODUCT DETAILS PAGE
# ==================================================

@app.route("/product/<int:product_id>")
def product_details(product_id):

    ensure_product_columns()

    with get_db_connection() as connection:

        row = connection.execute(
            """
            SELECT *
            FROM products
            WHERE id = ?
            AND visible = 1
            """,
            (product_id,),
        ).fetchone()

    if row is None:
        abort(404)

    product = dict(row)

    product["price_label"] = make_price_label(product)

    return render_template(
        "product_details.html",
        product=product,
    )
@app.route("/test-supabase")
def test_supabase():
    if supabase is None:
        app.logger.error(
            "Supabase is not configured. Check SUPABASE_URL and "
            "SUPABASE_SERVICE_ROLE_KEY in Render Environment."
        )
        return "Supabase is not configured. Check Render environment variables.", 500

    try:
        # This checks that the credentials work and the products table is readable.
        supabase.table("products").select("id").limit(1).execute()
        return "Supabase Connected Successfully!"

    except Exception:
        app.logger.exception("Supabase connection test failed")
        return "Supabase connection failed. Check Render logs for details.", 500


# ==================================================
# APPLICATION START
# ==================================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True,
    )
