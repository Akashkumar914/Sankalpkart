
from getpass import getpass
from werkzeug.security import generate_password_hash
from database import get_db_connection, init_db


def create_admin():
    init_db()

    username = input("Admin username [admin]: ").strip() or "admin"

    print("\n1. Set or Reset Admin Password")
    print("2. Exit")

    choice = input("Choose option: ").strip()

    if choice != "1":
        print("Exited.")
        return

    password = getpass("Enter new admin password (minimum 8 characters): ")
    confirm = getpass("Confirm new password: ")

    if len(password) < 8:
        print("Password must contain at least 8 characters.")
        return

    if password != confirm:
        print("Passwords do not match.")
        return

    password_hash = generate_password_hash(password)

    with get_db_connection() as connection:
        connection.execute(
            """
            INSERT INTO admins (username, password_hash)
            VALUES (?, ?)
            ON CONFLICT(username) DO UPDATE SET
                password_hash = excluded.password_hash
            """,
            (username, password_hash),
        )

    print(f"\nAdmin password successfully updated for '{username}'.")


if __name__ == "__main__":
    create_admin()
