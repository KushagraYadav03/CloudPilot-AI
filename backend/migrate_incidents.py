
from sqlalchemy import inspect, text

from app.core.database import Base, engine
from app import models


def migrate_incidents():

    inspector = inspect(engine)

    if not inspector.has_table("incidents"):
        raise RuntimeError("Incidents table does not exist")

    existing_columns = {
        column["name"]
        for column in inspector.get_columns("incidents")
    }

    new_columns = {
        "acknowledged_at": "DATETIME",
        "resolved_at": "DATETIME",
        "updated_at": "DATETIME"
    }

    with engine.begin() as connection:

        for column_name, column_type in new_columns.items():

            if column_name not in existing_columns:

                connection.execute(
                    text(
                        f"ALTER TABLE incidents "
                        f"ADD COLUMN {column_name} {column_type}"
                    )
                )

                print(f"Added column: {column_name}")

            else:
                print(f"Already exists: {column_name}")

    Base.metadata.create_all(bind=engine)

    print("Incident audit table checked successfully.")
    print("Database migration completed successfully.")


if __name__ == "__main__":
    migrate_incidents()
