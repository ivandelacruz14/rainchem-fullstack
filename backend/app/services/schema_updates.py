from sqlalchemy import inspect, text

COLUMNS = [
    ("users", "age", "INT NULL"),
    ("users", "gender", "VARCHAR(20) NULL"),
    ("users", "avatar_photo", "LONGTEXT NULL"),
    ("email_verifications", "pending_email", "VARCHAR(180) NULL"),
    ("chat_logs", "source", "VARCHAR(20) NULL"),
    ("chat_logs", "rating", "TINYINT NULL"),
    ("chat_logs", "feedback", "VARCHAR(500) NULL"),
    ("chat_logs", "rated_at", "DATETIME NULL"),
    ("orders", "payment_status", "VARCHAR(20) NOT NULL DEFAULT 'unpaid'"),
    ("orders", "payment_reference", "VARCHAR(120) NULL"),
    ("orders", "payment_proof", "LONGTEXT NULL"),
    ("orders", "payment_submitted_at", "DATETIME NULL"),
    ("orders", "paid_at", "DATETIME NULL"),
    ("orders", "return_status", "VARCHAR(20) NOT NULL DEFAULT 'none'"),
    ("orders", "return_reason", "VARCHAR(500) NULL"),
    ("orders", "return_requested_at", "DATETIME NULL"),
    ("orders", "return_note", "VARCHAR(500) NULL"),
    ("orders", "review_rating", "TINYINT NULL"),
    ("orders", "review_comment", "VARCHAR(500) NULL"),
    ("orders", "reviewed_at", "DATETIME NULL"),
    ("admins", "permissions", "JSON NULL"),
    ("admins", "is_active", "TINYINT(1) NOT NULL DEFAULT 1"),
    ("products", "owner_admin_id", "INT NULL"),
    ("admins", "phone", "VARCHAR(30) NULL"),
    ("orders", "estimated_delivery_date", "DATE NULL"),
    ("orders", "received_confirmed_at", "DATETIME NULL"),
    ("orders", "delivery_lat", "DOUBLE NULL"),
    ("orders", "delivery_lng", "DOUBLE NULL"),
    ("orders", "customer_instructions", "VARCHAR(500) NULL"),
    ("orders", "cod_amount", "DECIMAL(10,2) NULL"),
    ("orders", "cod_remitted_at", "DATETIME NULL"),
    ("orders", "cod_remitted_by", "INT NULL"),
    ("orders", "auto_confirmed", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("orders", "received_reminder_at", "DATETIME NULL"),
    ("user_addresses", "latitude", "DOUBLE NULL"),
    ("user_addresses", "longitude", "DOUBLE NULL"),
    ("notifications", "order_id", "INT NULL"),
    ("notifications", "link", "VARCHAR(200) NULL"),
    ("notifications", "is_read", "TINYINT(1) NOT NULL DEFAULT 0"),
]

# Photos are stored as base64 text, which does not fit in a plain TEXT column.
LONGTEXT_COLUMNS = [
    ("products", "image_photo"),
    ("users", "avatar_photo"),
]


def ensure_schema(db, logger):
    """Adds any missing tables/columns so a deployed database never falls behind the code."""
    try:
        db.create_all()  # only creates tables that do not exist yet (e.g. settings)
    except Exception as error:
        db.session.rollback()
        logger.warning("create_all failed: %s", error)

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())

    for table, column, ddl in COLUMNS:
        if table not in tables:
            continue
        existing = {c["name"] for c in inspect(db.engine).get_columns(table)}
        if column in existing:
            continue
        try:
            db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            if table == "orders" and column == "payment_status":
                db.session.execute(text(
                    "UPDATE orders SET payment_status = 'paid', paid_at = created_at "
                    "WHERE status = 'delivered' AND payment_method = 'Cash on Delivery'"
                ))
            if table == "orders" and column == "received_confirmed_at":
                # Orders delivered before the customer confirmation existed count as already confirmed.
                db.session.execute(text(
                    "UPDATE orders SET received_confirmed_at = COALESCE(paid_at, created_at) WHERE status = 'delivered'"
                ))
            db.session.commit()
            logger.info("Added column %s.%s", table, column)
        except Exception as error:
            db.session.rollback()
            logger.warning("Could not add %s.%s (maybe another worker did): %s", table, column, error)

    add_missing_model_columns(db, logger)
    relax_unknown_required_columns(db, logger)
    try:
        db.session.execute(text("UPDATE live_conversations SET status = 'open' WHERE status IS NULL"))
        db.session.commit()
    except Exception:
        db.session.rollback()
    backfill_single_product_reviews(db, logger)
    start_ledgers(db, logger)

    if db.engine.dialect.name != "mysql":
        return

    for table, column in LONGTEXT_COLUMNS:
        if table not in tables:
            continue
        info = {c["name"]: c for c in inspect(db.engine).get_columns(table)}
        if column not in info:
            continue
        if str(info[column]["type"]).upper().startswith("LONGTEXT"):
            continue
        try:
            db.session.execute(text(f"ALTER TABLE {table} MODIFY COLUMN {column} LONGTEXT NULL"))
            db.session.commit()
            logger.info("Widened %s.%s to LONGTEXT", table, column)
        except Exception as error:
            db.session.rollback()
            logger.warning("Could not widen %s.%s: %s", table, column, error)


def backfill_single_product_reviews(db, logger):
    """Orders reviewed before per-product reviews existed carried one rating for the whole
    order. When such an order had exactly one product, that rating is unambiguous, so it is
    copied to the product reviews table. Orders with several products are left alone because
    the rating cannot be attributed to a single product. Safe to run repeatedly."""
    from app.models import Order, ProductReview

    try:
        legacy = Order.query.filter(Order.review_rating.isnot(None), Order.user_id.isnot(None)).all()
        added = 0
        for order in legacy:
            product_ids = {i.product_id for i in order.items}
            if len(order.items) != 1 or None in product_ids:
                continue
            product_id = next(iter(product_ids))
            exists = ProductReview.query.filter_by(order_id=order.id, product_id=product_id).first()
            if exists:
                continue
            db.session.add(ProductReview(
                product_id=product_id, order_id=order.id, user_id=order.user_id,
                rating=order.review_rating, comment=order.review_comment,
                created_at=order.reviewed_at or order.created_at,
            ))
            added += 1
        db.session.commit()
        if added:
            logger.info("Copied %s earlier order reviews to product reviews", added)
    except Exception as error:
        db.session.rollback()
        logger.warning("Could not copy earlier reviews: %s", error)


def add_missing_model_columns(db, logger):
    """create_all() never changes a table that already exists. If an older copy of a table is in
    the database (for example `services` created before a column was added to the code), the
    insert fails with "Unknown column". This adds every column the models expect but the table
    lacks. Columns are added as nullable (booleans get their default), nothing is dropped or changed."""
    dialect = db.engine.dialect
    quote = dialect.identifier_preparer.quote
    inspector = inspect(db.engine)

    for table in db.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing or column.primary_key:
                continue
            ddl = f"{quote(column.name)} {column.type.compile(dialect=dialect)}"
            default = getattr(getattr(column, "default", None), "arg", None)
            if isinstance(default, bool):
                ddl += f" NOT NULL DEFAULT {int(default)}"
            else:
                ddl += " NULL"
            try:
                db.session.execute(text(f"ALTER TABLE {quote(table.name)} ADD COLUMN {ddl}"))
                db.session.commit()
                logger.info("Added missing column %s.%s", table.name, column.name)
            except Exception as error:
                db.session.rollback()
                logger.warning("Could not add %s.%s: %s", table.name, column.name, error)


def relax_unknown_required_columns(db, logger):
    """An older copy of a table can hold a NOT NULL column that the code no longer has (for example
    service_bookings.contact_name). Every insert then fails with MySQL error 1364 "Field ... doesn't
    have a default value". Such a column is changed to allow NULL. Nothing is dropped and no data is
    lost. Columns the models know about, auto-increment columns and columns with a default are left alone.
    Safe to repeat."""
    if db.engine.dialect.name != "mysql":
        return
    try:
        rows = db.session.execute(text(
            "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND IS_NULLABLE = 'NO' AND COLUMN_DEFAULT IS NULL "
            "AND EXTRA NOT LIKE '%auto_increment%' AND EXTRA NOT LIKE '%GENERATED%'"
        )).fetchall()
    except Exception as error:
        db.session.rollback()
        logger.warning("Could not check for required columns the code no longer uses: %s", error)
        return

    known = {t.name: {c.name for c in t.columns} for t in db.metadata.sorted_tables}
    for table, column, column_type in rows:
        if table not in known or column in known[table]:
            continue
        try:
            db.session.execute(text(f"ALTER TABLE `{table}` MODIFY `{column}` {column_type} NULL"))
            db.session.commit()
            logger.info("Allowed NULL in %s.%s (column is not used by the code)", table, column)
        except Exception as error:
            db.session.rollback()
            logger.warning("Could not relax %s.%s: %s", table, column, error)


def sales_import_columns(db, logger):
    """Older databases were created with NOT NULL order links; imported rows have no order, so those columns
    must allow NULL. Existing rows are marked as coming from orders. Safe to repeat."""
    from sqlalchemy import inspect, text
    if not inspect(db.engine).has_table("sales_records"):
        return
    if db.engine.dialect.name == "mysql":
        columns = {c["name"]: c for c in inspect(db.engine).get_columns("sales_records")}
        for name in ("order_id", "order_item_id"):
            if name in columns and not columns[name]["nullable"]:
                db.session.execute(text(f"ALTER TABLE sales_records MODIFY {name} INT NULL"))
    db.session.execute(text("UPDATE sales_records SET source = 'order' WHERE source IS NULL"))
    db.session.commit()


def enums_to_text(db, logger):
    """Older databases were created with fixed ENUM lists for status columns, so new statuses such as
    ready_for_delivery are refused. Each ENUM column becomes VARCHAR(40), keeping nullability and default. Safe to repeat."""
    from sqlalchemy import text
    if db.engine.dialect.name != "mysql":
        return
    rows = db.session.execute(text(
        "SELECT TABLE_NAME, COLUMN_NAME, IS_NULLABLE, COLUMN_DEFAULT FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND DATA_TYPE = 'enum'"
    )).fetchall()
    for table, column, nullable, default in rows:
        null_sql = "NULL" if nullable == "YES" else "NOT NULL"
        default_sql = "" if default is None else " DEFAULT '" + str(default).replace("'", "''") + "'"
        db.session.execute(text(f"ALTER TABLE `{table}` MODIFY `{column}` VARCHAR(40) {null_sql}{default_sql}"))
        logger.info("Changed %s.%s from ENUM to text", table, column)
    db.session.commit()


def start_ledgers(db, logger):
    """Fills the sales records from existing orders and gives every product an opening stock entry.
    Both only add rows that are missing, so running them at every start is harmless."""
    try:
        from app.services import inventory, sales_ledger
        enums_to_text(db, logger)
        sales_import_columns(db, logger)
        from app.services import locations
        loaded = locations.load_reference()
        if loaded:
            logger.info("Loaded %s Philippine place records", loaded)
        rows = sales_ledger.sync_all()
        baseline = inventory.ensure_baseline()
        if rows or baseline:
            logger.info("Sales records checked for %s orders; %s opening stock entries added", rows, baseline)
    except Exception as error:
        db.session.rollback()
        logger.warning("Could not start the sales and stock records: %s", error)
