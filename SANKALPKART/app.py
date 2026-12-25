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
