
import sys
from pathlib import Path
from getpass import getpass
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database.db import get_db, init_db


def create_admin():

    init_db()

    name = input("Enter admin name: ").strip()
    email = input("Enter admin email: ").strip().lower()

    password = getpass("Enter admin password: ")
    confirm = getpass("Confirm admin password: ")

    if not name or not email:
        print("Name and email are required.")
        return

    if len(password) < 8:
        print("Password must contain at least 8 characters.")
        return

    if password != confirm:
        print("Passwords do not match.")
        return

    connection = get_db()

    try:
        connection.execute("""
            INSERT INTO users (name, email, password, role)
            VALUES (?, ?, ?, 'admin')
        """, (
            name,
            email,
            generate_password_hash(password)
        ))

        connection.commit()
        print("Admin account created successfully!")

    except Exception as error:
        if "UNIQUE constraint failed" in str(error):
            print("This email already exists.")
        else:
            print("Error:", error)

    finally:
        connection.close()


if __name__ == "__main__":
    create_admin()
