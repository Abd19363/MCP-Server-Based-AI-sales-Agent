"""CLI script to create real users in the PostgreSQL ERP database."""

import argparse
import sys
from app.database import SessionLocal
from app.models.user import User, UserRole
from app.core.security import hash_password


def create_user(email: str, password: str, role: str = "ADMIN"):
    email = email.strip().lower()
    role = role.strip().upper()

    if role not in [UserRole.ADMIN.value, UserRole.SALES_MANAGER.value]:
        print(f"❌ Error: Invalid role '{role}'. Allowed roles: ADMIN, SALES_MANAGER")
        return False

    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == email).first()
        if existing:
            print(f"⚠️ User with email '{email}' already exists (ID: {existing.id}, Role: {existing.role}).")
            # Update password and role if desired
            existing.password_hash = hash_password(password)
            existing.role = role
            existing.is_active = True
            db.commit()
            print(f"✅ User '{email}' credentials and role updated successfully!")
            return True

        new_user = User(
            username=email,
            email=email,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        print(f"✅ Successfully created real user!")
        print(f"   ID:       {new_user.id}")
        print(f"   Email:    {new_user.email}")
        print(f"   Role:     {new_user.role}")
        print(f"   Status:   Active")
        return True
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create or update a real ERP user.")
    parser.add_argument("--email", "-e", type=str, help="User email address")
    parser.add_argument("--password", "-p", type=str, help="User password")
    parser.add_argument("--role", "-r", type=str, default="ADMIN", choices=["ADMIN", "SALES_MANAGER"], help="User role (ADMIN or SALES_MANAGER)")

    args = parser.parse_args()

    email = args.email
    password = args.password
    role = args.role

    if not email:
        email = input("Enter email: ").strip()
    if not password:
        password = input("Enter password: ").strip()
    if not role or role not in ["ADMIN", "SALES_MANAGER"]:
        role_choice = input("Enter role [ADMIN / SALES_MANAGER] (default: ADMIN): ").strip().upper()
        role = role_choice if role_choice in ["ADMIN", "SALES_MANAGER"] else "ADMIN"

    if not email or not password:
        print("❌ Error: Both email and password are required.")
        sys.exit(1)

    create_user(email, password, role)

