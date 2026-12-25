
import os
import re
import uuid
import sqlite3
from decimal import Decimal, InvalidOperation

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    current_app,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from database import get_db_connection


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 MB

# Default values used by the storefront and Admin > Website Settings.
DEFAULT_WEBSITE_SETTINGS = {
    "business_name": "SANKALPKART",
    "tagline": "Thoughtful living, beautifully chosen.",
    "phone_number": "",
    "whatsapp_number": "",
    "contact_email": "",
    "address": "",
    "whatsapp_message": (
        "Hi sir, I am interested in this product: {product_name}. "
        "Please share its price and more details."
    ),
}


def ensure_website_settings():
    """Create settings storage and seed defaults without overwriting edits."""
    with get_db_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS website_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL DEFAULT ''
            )
        """)

        for key, value in DEFAULT_WEBSITE_SETTINGS.items():
            connection.execute(
                """
                INSERT OR IGNORE INTO website_settings
                (setting_key, setting_value)
                VALUES (?, ?)
                """,
                (key, value),
            )


# --------------------------------------------------
# DATABASE COMPATIBILITY
# --------------------------------------------------

def ensure_product_columns():
    """Add new columns if they are missing from the existing database."""

    with get_db_connection() as connection:
        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(products)"
            ).fetchall()
        }

        if "id_count" not in columns:
            connection.execute(
                "ALTER TABLE products "
                "ADD COLUMN id_count INTEGER NOT NULL DEFAULT 1"
            )

        if "extra_money" not in columns:
            connection.execute(
                "ALTER TABLE products "
                "ADD COLUMN extra_money REAL NOT NULL DEFAULT 0"
            )

        if "base_price" not in columns:
            connection.execute(
                "ALTER TABLE products ADD COLUMN base_price REAL"
            )

        if "product_code" not in columns:
            connection.execute(
                "ALTER TABLE products ADD COLUMN product_code TEXT"
            )

        if "main_category" not in columns:
            connection.execute(
                "ALTER TABLE products "
                "ADD COLUMN main_category TEXT NOT NULL DEFAULT 'Electronics'"
            )

        if "visible" not in columns:
            connection.execute(
                "ALTER TABLE products "
                "ADD COLUMN visible INTEGER NOT NULL DEFAULT 1"
            )

        # Classify existing records using their old category values.
        rows = connection.execute(
            "SELECT id, category FROM products"
        ).fetchall()

        for row in rows:
            old_category = (row["category"] or "").strip().lower()

            furniture_terms = (
                "furniture",
                "centre table",
                "dressing table",
                "sofa",
                "bed",
                "wardrobe",
                "dining table",
            )

            main_category = (
                "Furniture"
                if any(term in old_category for term in furniture_terms)
                else "Electronics"
            )

            connection.execute(
                "UPDATE products SET main_category = ? WHERE id = ?",
                (main_category, row["id"]),
            )


# --------------------------------------------------
# ADMIN LOGIN
# --------------------------------------------------

@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with get_db_connection() as connection:
            admin = connection.execute(
                "SELECT * FROM admins WHERE username = ?",
                (username,),
            ).fetchone()

        if admin and check_password_hash(
            admin["password_hash"], password
        ):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]

            return redirect(url_for("admin.dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("admin_login.html")


# --------------------------------------------------
# ADMIN DASHBOARD
# --------------------------------------------------

@admin_bp.route("/")
def dashboard():
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    ensure_product_columns()

    with get_db_connection() as connection:
        total_products = connection.execute(
            "SELECT COUNT(*) FROM products"
        ).fetchone()[0]

        products_in_stock = connection.execute(
            """
            SELECT COUNT(*) FROM products
            WHERE stock > 0 AND visible = 1
            """
        ).fetchone()[0]

        unavailable_products = connection.execute(
            "SELECT COUNT(*) FROM products WHERE visible = 0"
        ).fetchone()[0]

        price_updates = connection.execute(
            "SELECT COUNT(*) FROM price_history"
        ).fetchone()[0]

    return render_template(
        "admin_dashboard.html",
        total_products=total_products,
        products_in_stock=products_in_stock,
        unavailable_products=unavailable_products,
        price_updates=price_updates,
    )


# --------------------------------------------------
# ADD PRODUCT
# --------------------------------------------------

@admin_bp.route("/products/add", methods=["GET", "POST"])
def add_product():
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    try:
        ensure_product_columns()
    except sqlite3.Error:
        current_app.logger.exception(
            "Could not prepare product database columns"
        )
        flash(
            "Could not prepare the product database. "
            "Check the terminal for the error.",
            "error",
        )
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        main_category = request.form.get(
            "main_category", ""
        ).strip()

        # No subcategory is required.
        # The database category column stores the main category.
        category = main_category

        description = request.form.get(
            "description", ""
        ).strip()

        specifications = request.form.get(
            "specifications", ""
        ).strip()

        image = request.files.get("image")

        # Only Furniture and Electronics are allowed.
        allowed_categories = {"Furniture", "Electronics"}

        if main_category not in allowed_categories:
            flash(
                "Please select Furniture or Electronics.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        if not name:
            flash(
                "Product name is required.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        # Save a brand only when the checkbox is checked.
        has_brand = request.form.get("has_brand") == "yes"

        brand = (
            request.form.get("brand", "").strip()
            if has_brand
            else ""
        )

        if has_brand and not brand:
            flash(
                "Enter the brand name or uncheck the brand option.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        if len(name) > 150 or len(brand) > 100:
            flash(
                "Product name or brand is too long.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        # Validate number of IDs.
        try:
            id_count_text = request.form.get("id_count", "")

            if not id_count_text.isdigit():
                raise ValueError

            id_count = int(id_count_text)

            if not 1 <= id_count <= 100000:
                raise ValueError

        except ValueError:
            flash(
                "Number of IDs must be a whole number "
                "between 1 and 100000.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        # Validate extra money.
        try:
            extra_money = Decimal(
                request.form.get("extra_money", "")
            )

            if (
                not extra_money.is_finite()
                or extra_money < Decimal("0")
                or extra_money > Decimal("999999999")
            ):
                raise ValueError

            extra_money = float(extra_money)

        except (InvalidOperation, ValueError):
            flash(
                "Enter a valid non-negative extra money amount.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        # Availability replaces the old numeric stock input.
        availability = request.form.get(
            "availability", "available"
        ).strip()

        if availability not in {"available", "unavailable"}:
            flash(
                "Please choose Available or Unavailable.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        is_available = availability == "available"
        stock = 1 if is_available else 0
        visible = 1 if is_available else 0

        # Optional product image.
        image_filename = ""
        image_path = None

        if image and image.filename:
            original_name = secure_filename(image.filename)

            extension = (
                original_name.rsplit(".", 1)[-1].lower()
                if "." in original_name
                else ""
            )

            if extension not in ALLOWED_IMAGE_EXTENSIONS:
                flash(
                    "Upload a JPG, JPEG, PNG, or WebP image.",
                    "error",
                )
                return redirect(url_for("admin.add_product"))

            image_data = image.stream.read(MAX_IMAGE_SIZE + 1)

            if len(image_data) > MAX_IMAGE_SIZE:
                flash(
                    "Image size must not exceed 5 MB.",
                    "error",
                )
                return redirect(url_for("admin.add_product"))

            # Check that the file content matches its extension.
            valid_image = (
                image_data.startswith(b"\xff\xd8\xff")
                if extension in {"jpg", "jpeg"}
                else image_data.startswith(b"\x89PNG\r\n\x1a\n")
                if extension == "png"
                else (
                    image_data.startswith(b"RIFF")
                    and image_data[8:12] == b"WEBP"
                )
            )

            if not valid_image:
                flash(
                    "The uploaded file is not a valid image "
                    "of the selected type.",
                    "error",
                )
                return redirect(url_for("admin.add_product"))

            upload_folder = os.path.join(
                current_app.static_folder,
                "uploads",
                "products",
            )

            os.makedirs(upload_folder, exist_ok=True)

            image_filename = f"{uuid.uuid4().hex}.{extension}"
            image_path = os.path.join(
                upload_folder,
                image_filename,
            )

            try:
                with open(image_path, "wb") as image_file:
                    image_file.write(image_data)

            except OSError:
                current_app.logger.exception(
                    "Product image upload failed"
                )
                flash(
                    "Could not save the product image.",
                    "error",
                )
                return redirect(url_for("admin.add_product"))

        # Build the customer-facing ID label.
        id_label = (
            "1 ID"
            if id_count == 1
            else f"{id_count} IDs"
        )

        if extra_money > 0:
            formatted_extra = (
                f"{extra_money:,.2f}".rstrip("0").rstrip(".")
            )
            price_label = (
                f"{id_label} + ₹{formatted_extra} EXTRA"
            )
        else:
            price_label = id_label

        # Save product details.
        # The legacy price column is required by the database.
        # It is set to 0 because this form does not collect a numeric price.
        try:
            with get_db_connection() as connection:
                connection.execute(
                    """
                    INSERT INTO products (
                        name,
                        category,
                        main_category,
                        brand,
                        price,
                        base_price,
                        extra_money,
                        id_count,
                        description,
                        specifications,
                        image_filename,
                        stock,
                        visible
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        name,
                        category,
                        main_category,
                        brand,
                        0,
                        0,
                        extra_money,
                        id_count,
                        description,
                        specifications,
                        image_filename,
                        stock,
                        visible,
                    ),
                )

        except sqlite3.Error:
            current_app.logger.exception(
                "Could not insert product into database"
            )

            if image_path:
                try:
                    os.remove(image_path)
                except OSError:
                    current_app.logger.exception(
                        "Could not remove unused product image"
                    )

            flash(
                "Could not save the product. Check the terminal "
                "for the database error.",
                "error",
            )
            return redirect(url_for("admin.add_product"))

        current_app.logger.info(
            "Product added: %s | Display: %s",
            name,
            price_label,
        )

        flash(
            "Product added successfully! "
            "You can now manage its availability.",
            "success",
        )

        return redirect(url_for("admin.manage_products"))

    return render_template("add_product.html")


# --------------------------------------------------
# EDIT EXISTING PRODUCT
# --------------------------------------------------

@admin_bp.route(
    "/products/<int:product_id>/edit",
    methods=["GET", "POST"],
)
def edit_product(product_id):
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    ensure_product_columns()

    with get_db_connection() as connection:
        product = connection.execute(
            "SELECT * FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()

    if product is None:
        flash("Product not found.", "error")
        return redirect(url_for("admin.manage_products"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()

        main_category = request.form.get(
            "main_category", ""
        ).strip()

        # No subcategory is required.
        category = main_category

        description = request.form.get(
            "description", ""
        ).strip()

        specifications = request.form.get(
            "specifications", ""
        ).strip()

        has_brand = request.form.get("has_brand") == "yes"

        brand = (
            request.form.get("brand", "").strip()
            if has_brand
            else ""
        )

        if not name or len(name) > 150:
            flash(
                "Enter a valid product name "
                "(maximum 150 characters).",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        if main_category not in {"Furniture", "Electronics"}:
            flash(
                "Select Furniture or Electronics.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        if has_brand and (not brand or len(brand) > 100):
            flash(
                "Enter a valid brand name.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        # Validate number of IDs.
        try:
            id_count_text = request.form.get("id_count", "")

            if not id_count_text.isdigit():
                raise ValueError

            id_count = int(id_count_text)

            if not 1 <= id_count <= 100000:
                raise ValueError

        except ValueError:
            flash(
                "Number of IDs must be between 1 and 100000.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        # Validate extra money.
        try:
            extra_money = Decimal(
                request.form.get("extra_money", "0")
            )

            if (
                not extra_money.is_finite()
                or extra_money < 0
                or extra_money > Decimal("999999999")
            ):
                raise ValueError

            extra_money = float(extra_money)

        except (InvalidOperation, ValueError):
            flash(
                "Enter a valid extra money amount.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        availability = request.form.get(
            "availability", "available"
        )

        if availability not in {"available", "unavailable"}:
            flash(
                "Select a valid availability status.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        visible = 1 if availability == "available" else 0
        stock = visible

        # Keep the existing image unless a new valid image is uploaded.
        image_filename = product["image_filename"] or ""
        new_image_path = None
        old_image_filename = product["image_filename"] or ""

        image = request.files.get("image")

        if image and image.filename:
            original_name = secure_filename(image.filename)

            extension = (
                original_name.rsplit(".", 1)[-1].lower()
                if "." in original_name
                else ""
            )

            if extension not in ALLOWED_IMAGE_EXTENSIONS:
                flash(
                    "Upload a JPG, JPEG, PNG, or WebP image.",
                    "error",
                )
                return redirect(
                    url_for(
                        "admin.edit_product",
                        product_id=product_id,
                    )
                )

            image_data = image.stream.read(MAX_IMAGE_SIZE + 1)

            if len(image_data) > MAX_IMAGE_SIZE:
                flash(
                    "Image size must not exceed 5 MB.",
                    "error",
                )
                return redirect(
                    url_for(
                        "admin.edit_product",
                        product_id=product_id,
                    )
                )

            valid_image = (
                image_data.startswith(b"\xff\xd8\xff")
                if extension in {"jpg", "jpeg"}
                else image_data.startswith(b"\x89PNG\r\n\x1a\n")
                if extension == "png"
                else (
                    image_data.startswith(b"RIFF")
                    and image_data[8:12] == b"WEBP"
                )
            )

            if not valid_image:
                flash(
                    "The uploaded file is not a valid image.",
                    "error",
                )
                return redirect(
                    url_for(
                        "admin.edit_product",
                        product_id=product_id,
                    )
                )

            upload_folder = os.path.join(
                current_app.static_folder,
                "uploads",
                "products",
            )

            os.makedirs(upload_folder, exist_ok=True)

            image_filename = f"{uuid.uuid4().hex}.{extension}"
            new_image_path = os.path.join(
                upload_folder,
                image_filename,
            )

            try:
                with open(new_image_path, "wb") as image_file:
                    image_file.write(image_data)

            except OSError:
                current_app.logger.exception(
                    "Could not save replacement image"
                )
                flash(
                    "Could not save the new product image.",
                    "error",
                )
                return redirect(
                    url_for(
                        "admin.edit_product",
                        product_id=product_id,
                    )
                )

        try:
            with get_db_connection() as connection:
                result = connection.execute(
                    """
                    UPDATE products
                    SET name = ?,
                        category = ?,
                        main_category = ?,
                        brand = ?,
                        extra_money = ?,
                        id_count = ?,
                        description = ?,
                        specifications = ?,
                        image_filename = ?,
                        stock = ?,
                        visible = ?
                    WHERE id = ?
                    """,
                    (
                        name,
                        category,
                        main_category,
                        brand,
                        extra_money,
                        id_count,
                        description,
                        specifications,
                        image_filename,
                        stock,
                        visible,
                        product_id,
                    ),
                )

                if result.rowcount == 0:
                    raise ValueError("Product no longer exists.")

        except (sqlite3.Error, ValueError):
            current_app.logger.exception(
                "Could not update product"
            )

            if (
                new_image_path
                and os.path.isfile(new_image_path)
            ):
                os.remove(new_image_path)

            flash(
                "Could not update the product. Check the terminal.",
                "error",
            )
            return redirect(
                url_for(
                    "admin.edit_product",
                    product_id=product_id,
                )
            )

        # Remove the old image only after the database update succeeds.
        if new_image_path and old_image_filename:
            old_image_path = os.path.join(
                current_app.static_folder,
                "uploads",
                "products",
                old_image_filename,
            )

            try:
                if os.path.isfile(old_image_path):
                    os.remove(old_image_path)

            except OSError:
                current_app.logger.exception(
                    "Could not remove old product image"
                )

        flash("Product updated successfully!", "success")
        return redirect(url_for("admin.manage_products"))

    return render_template(
        "edit_product.html",
        product=product,
    )


# --------------------------------------------------
# WEBSITE SETTINGS / BRAND CONTROL
# --------------------------------------------------

@admin_bp.route(
    "/website-settings",
    methods=["GET", "POST"],
)
def website_settings():
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    ensure_website_settings()

    if request.method == "POST":
        fields = (
            "business_name",
            "tagline",
            "phone_number",
            "whatsapp_number",
            "contact_email",
            "address",
            "whatsapp_message",
        )

        values = {
            field: request.form.get(field, "").strip()
            for field in fields
        }

        if not values["business_name"]:
            flash(
                "Business name cannot be empty.",
                "error",
            )
            return redirect(
                url_for("admin.website_settings")
            )

        for field in ("phone_number", "whatsapp_number"):
            raw = values[field]

            if raw and not re.fullmatch(
                r"[+0-9()\s-]{7,24}",
                raw,
            ):
                flash(
                    "Enter a valid phone number.",
                    "error",
                )
                return redirect(
                    url_for("admin.website_settings")
                )

        if "{product_name}" not in values["whatsapp_message"]:
            values["whatsapp_message"] += " {product_name}"

        with get_db_connection() as connection:
            for key, value in values.items():
                connection.execute(
                    """
                    INSERT INTO website_settings
                    (setting_key, setting_value)
                    VALUES (?, ?)
                    ON CONFLICT(setting_key)
                    DO UPDATE SET setting_value = excluded.setting_value
                    """,
                    (key, value),
                )

        flash(
            "Website settings saved successfully.",
            "success",
        )
        return redirect(
            url_for("admin.website_settings")
        )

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

    return render_template(
        "admin_website_settings.html",
        settings=settings,
    )


# --------------------------------------------------
# PRODUCT INVENTORY / AVAILABILITY
# --------------------------------------------------

@admin_bp.route("/products")
def manage_products():
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    ensure_product_columns()

    status_filter = request.args.get("status", "all")
    search = request.args.get("q", "").strip()[:100]

    sql = "SELECT * FROM products WHERE 1=1"
    params = []

    if status_filter == "available":
        sql += " AND visible = 1"

    elif status_filter == "unavailable":
        sql += " AND visible = 0"

    if search:
        sql += """
            AND (
                name LIKE ?
                OR category LIKE ?
                OR brand LIKE ?
            )
        """

        pattern = f"%{search}%"
        params.extend([pattern, pattern, pattern])

    sql += " ORDER BY id DESC"

    with get_db_connection() as connection:
        products = connection.execute(
            sql,
            params,
        ).fetchall()

    return render_template(
        "admin_products.html",
        products=products,
        status_filter=status_filter,
        search=search,
    )


@admin_bp.post(
    "/products/<int:product_id>/availability"
)
def set_product_availability(product_id):
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    requested_status = request.form.get("status")

    if requested_status not in {"available", "unavailable"}:
        flash("Invalid product status.", "error")
        return redirect(url_for("admin.manage_products"))

    visible = 1 if requested_status == "available" else 0

    with get_db_connection() as connection:
        result = connection.execute(
            """
            UPDATE products
            SET visible = ?, stock = ?
            WHERE id = ?
            """,
            (
                visible,
                1 if visible else 0,
                product_id,
            ),
        )

        if result.rowcount == 0:
            flash("Product not found.", "error")
        else:
            flash(
                "Product is now available on the website."
                if visible
                else (
                    "Product marked unavailable and "
                    "hidden from customers."
                ),
                "success",
            )

    return redirect(url_for("admin.manage_products"))


@admin_bp.post(
    "/products/<int:product_id>/delete"
)
def delete_product(product_id):
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    # Delete the product record and its image after confirmation.
    with get_db_connection() as connection:
        product = connection.execute(
            """
            SELECT image_filename
            FROM products
            WHERE id = ?
            """,
            (product_id,),
        ).fetchone()

        if product is None:
            flash("Product not found.", "error")
            return redirect(
                url_for("admin.manage_products")
            )

        connection.execute(
            """
            DELETE FROM price_history
            WHERE product_id = ?
            """,
            (product_id,),
        )

        connection.execute(
            "DELETE FROM products WHERE id = ?",
            (product_id,),
        )

    image_filename = product["image_filename"]

    if image_filename:
        image_path = os.path.join(
            current_app.static_folder,
            "uploads",
            "products",
            image_filename,
        )

        try:
            if os.path.isfile(image_path):
                os.remove(image_path)

        except OSError:
            current_app.logger.exception(
                "Could not remove deleted product image"
            )

    flash("Product permanently deleted.", "success")
    return redirect(url_for("admin.manage_products"))


# --------------------------------------------------
# CHANGE ADMIN PASSWORD
# --------------------------------------------------

@admin_bp.route(
    "/change-password",
    methods=["GET", "POST"],
)
def change_password():
    if "admin_id" not in session:
        return redirect(url_for("admin.login"))

    if request.method == "POST":
        current_password = request.form.get(
            "current_password", ""
        )

        new_password = request.form.get(
            "new_password", ""
        )

        confirm_password = request.form.get(
            "confirm_password", ""
        )

        with get_db_connection() as connection:
            admin = connection.execute(
                """
                SELECT id, password_hash
                FROM admins
                WHERE id = ?
                """,
                (session["admin_id"],),
            ).fetchone()

            if (
                not admin
                or not check_password_hash(
                    admin["password_hash"],
                    current_password,
                )
            ):
                flash(
                    "Your current password is incorrect.",
                    "error",
                )
                return render_template(
                    "admin_change_password.html"
                )

            if len(new_password) < 8:
                flash(
                    "New password must contain at least "
                    "8 characters.",
                    "error",
                )
                return render_template(
                    "admin_change_password.html"
                )

            if new_password != confirm_password:
                flash(
                    "New password and confirmation do not match.",
                    "error",
                )
                return render_template(
                    "admin_change_password.html"
                )

            if new_password == current_password:
                flash(
                    "Choose a password different from "
                    "your current password.",
                    "error",
                )
                return render_template(
                    "admin_change_password.html"
                )

            connection.execute(
                """
                UPDATE admins
                SET password_hash = ?
                WHERE id = ?
                """,
                (
                    generate_password_hash(new_password),
                    session["admin_id"],
                ),
            )

        flash(
            "Your admin password has been changed successfully.",
            "success",
        )
        return redirect(url_for("admin.dashboard"))

    return render_template("admin_change_password.html")


# --------------------------------------------------
# ADMIN LOGOUT
# --------------------------------------------------

@admin_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("admin.login"))
