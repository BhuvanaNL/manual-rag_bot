import os
from django.core.management.base import BaseCommand
from django.core.management import call_command
from django.conf import settings
from pathlib import Path

class Command(BaseCommand):
    help = "Creates the PostgreSQL database 'manuvault' if it does not exist, updates .env, and runs migrations."

    def add_arguments(self, parser):
        parser.add_argument('--host', type=str, default='localhost', help='PostgreSQL host')
        parser.add_argument('--port', type=str, default='5432', help='PostgreSQL port')
        parser.add_argument('--user', type=str, default='postgres', help='PostgreSQL username')
        parser.add_argument('--password', type=str, default='postgres', help='PostgreSQL password')
        parser.add_argument('--dbname', type=str, default='manuvault', help='Target database name')

    def handle(self, *args, **options):
        host = options['host']
        port = options['port']
        user = options['user']
        password = options['password']
        dbname = options['dbname']

        self.stdout.write(self.style.MIGRATE_HEADING(f"Connecting to PostgreSQL server at {host}:{port} as '{user}'..."))

        try:
            import psycopg
            from psycopg import sql

            # Connect to default 'postgres' database to create the application database
            conn_info = f"host={host} port={port} user={user} password={password} dbname=postgres"
            with psycopg.connect(conn_info, autocommit=True) as conn:
                with conn.cursor() as cur:
                    # Check if database exists
                    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
                    exists = cur.fetchone()
                    if exists:
                        self.stdout.write(self.style.SUCCESS(f"Database '{dbname}' already exists in PostgreSQL."))
                    else:
                        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
                        self.stdout.write(self.style.SUCCESS(f"Successfully created database '{dbname}' in PostgreSQL!"))

            # Update .env file to use PostgreSQL
            env_path = settings.BASE_DIR / '.env'
            if env_path.exists():
                content = env_path.read_text(encoding='utf-8')
                content = content.replace("DB_ENGINE=sqlite", "DB_ENGINE=postgres")
                content = content.replace("POSTGRES_DB=manuvault", f"POSTGRES_DB={dbname}")
                content = content.replace("POSTGRES_USER=postgres", f"POSTGRES_USER={user}")
                content = content.replace("POSTGRES_PASSWORD=postgres", f"POSTGRES_PASSWORD={password}")
                content = content.replace("POSTGRES_HOST=localhost", f"POSTGRES_HOST={host}")
                content = content.replace("POSTGRES_PORT=5432", f"POSTGRES_PORT={port}")
                env_path.write_text(content, encoding='utf-8')
                self.stdout.write(self.style.SUCCESS("Updated .env with DB_ENGINE=postgres."))

            self.stdout.write(self.style.SUCCESS(
                f"\nPostgreSQL database setup complete!\n"
                f"Run 'python manage.py migrate' and 'python manage.py seed_manuals' to initialize tables."
            ))

        except Exception as e:
            self.stdout.write(self.style.ERROR(
                f"\nCould not connect to PostgreSQL server: {e}\n"
                f"Make sure PostgreSQL is running locally or start the included container via:\n"
                f"  docker compose up -d\n"
                f"Then rerun: python manage.py setup_postgres\n"
            ))

