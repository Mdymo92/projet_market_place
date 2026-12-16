"""Container start (start.sh): create the test accounts if they are missing, before serving.

Same code as `make seed` (app/seed_users.py), idempotent, so a fresh stack (`make up` after `make clean`)
can be logged into without a second command.
"""

from app.seed_users import main

if __name__ == "__main__":
    main()
