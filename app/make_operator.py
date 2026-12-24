"""create an operator: python -m app.make_operator TENANT_ID EMAIL   (password read from the prompt, never argv)"""
import getpass
import sys

from . import db, ops_auth

if __name__ == "__main__":
    tenant, email = int(sys.argv[1]), sys.argv[2]
    with db.connect(autocommit=False) as conn:
        ops_auth.create_operator(conn, tenant, email, getpass.getpass("password (min 10 chars): "))
        conn.commit()
    print("created")
