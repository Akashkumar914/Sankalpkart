# SANKALPKART — Flask Storefront & Admin Panel

## Pages
- Storefront: `/`
- Furniture: `/furniture`
- Electronics: `/electronics`
- Product detail: `/product/<product_id>`
- Admin login: `/admin/login`

## Setup (Windows PowerShell)

Extract the ZIP, open PowerShell in the `SANKALPKART` project folder (the folder containing `app.py`), then run:

```powershell
python -m venv venv
.\\venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Admin account

The supplied SQLite database is retained. If you know the existing admin password, log in at `/admin/login`.

If you do not know it, run:

```powershell
python create_admin.py
```

The script asks for a username and a new password, then creates or resets that admin account using a secure password hash. It does not delete products or other records. After logging in, you can also use **Change Password** from the admin navigation.

## Product management

- Main categories: Furniture and Electronics.
- Subcategories are filtered by the selected main category.
- Brand is optional and appears only when its checkbox is selected.
- Pricing is displayed using ID count and extra money (for example, `2 DOUBLE ID + ₹5,000 EXTRA`).
- Add Product uses **Available / Unavailable**, not a numeric stock quantity. The database's legacy `stock` field is retained for compatibility and is set to `1` or `0` alongside the `visible` field.
- Product images accept JPG, JPEG, PNG, or WebP up to 5 MB.

## Existing data and files

The supplied SQLite database and existing product images are included. Runtime migrations add missing columns without intentionally deleting existing product or admin rows. Keep product images in `static/uploads/products/`.

The ZIP intentionally excludes the local Flask secret-key file and Python bytecode cache. A fresh secret key is generated automatically on first run. Existing sessions will need to log in again.

## Configuration

- Set `FLASK_SECRET_KEY` to a long random value for production deployments.
- Set `COOKIE_SECURE=1` when serving the site over HTTPS.
- Set `FLASK_DEBUG=1` only for local development; debug mode is off by default.
- Replace default business contact values in Admin > Website Settings before launch.
