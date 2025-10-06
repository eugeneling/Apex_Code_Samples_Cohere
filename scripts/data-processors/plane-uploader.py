#!/usr/bin/env python3
"""
Generic GitHub Data Upload to Plane
Uploads GitHub issues and PRs from JSON files to a running Plane instance.
Uses direct PostgreSQL connections for efficiency.
"""

import base64
import hashlib
import json
import os
import secrets
import sys
import time as _time
from datetime import datetime
from uuid import uuid4

import psycopg2


# Configuration - detect lightweight mode
def detect_lightweight_mode():
    """Detect if we're running in lightweight mode"""
    compose_file = None
    if os.path.exists("docker-compose.yml"):
        compose_file = "docker-compose.yml"
    elif os.path.exists("docker-compose.yaml"):
        compose_file = "docker-compose.yaml"

    if compose_file:
        try:
            with open(compose_file) as f:
                compose_content = f.read()
                # In lightweight mode, plane-proxy is commented out and plane-api has exposed ports
                if (
                    "# STEP 2: Remove plane-proxy" in compose_content
                    or "# STEP 2: Expose API directly" in compose_content
                ) and "8001:8000" in compose_content:
                    return True
        except Exception:
            pass
    return False


# Database configuration based on mode
IS_LIGHTWEIGHT = detect_lightweight_mode()

if IS_LIGHTWEIGHT:
    # In lightweight mode, database is embedded and not accessible from host
    # We'll need to use API-based approach instead of direct DB access
    DB_CONFIG = None
else:
    # Regular mode with separate database container
    DB_CONFIG = {
        "host": "localhost",
        "port": 5434,
        "database": "plane",
        "user": "plane",
        "password": "plane_password",
    }


def print_step(message: str):
    """Print a step message"""
    print(f"🔄 {message}")


def print_info(message: str):
    """Print an info message"""
    print(f"ℹ️ {message}")


def print_success(message: str):
    """Print a success message"""
    print(f"✅ {message}")


def print_error(message: str):
    """Print an error message"""
    print(f"❌ {message}")


class PlaneUploader:
    """Handles uploading GitHub data to Plane database"""

    def __init__(self, workspace_name: str, project_name: str, admin_email: str = None):
        self.conn = None
        self.cursor = None
        self.admin_user_id = None
        self.workspace_id = None
        self.project_id = None
        self.workspace_name = workspace_name
        self.project_name = project_name
        self.admin_email = admin_email or self._derive_admin_email()

    def make_django_password(self, password: str, iterations: int = 260000) -> str:
        """Generate a Django-compatible pbkdf2_sha256 password hash."""
        salt = secrets.token_hex(12)
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations
        )
        hash_b64 = base64.b64encode(dk).decode("ascii").strip()
        return f"pbkdf2_sha256${iterations}${salt}${hash_b64}"

    def _derive_admin_email(self) -> str:
        # Always use fixed admin for consistency across scripts
        return "admin@demo.local"

    def connect(self, retries: int = 40, delay_seconds: float = 3.0) -> bool:
        """Connect to Plane database with retries while the container starts up."""
        if IS_LIGHTWEIGHT:
            print_info("Lightweight mode detected - using API-based upload")
            print_info(
                "Lightweight mode: Skipping database connection (embedded database)"
            )
            return True

        # In full mode, wait 60 seconds for services to stabilize
        print_info(
            "Full mode: Waiting 60 seconds for services to stabilize before connecting..."
        )
        _time.sleep(60)

        last_err = None
        for attempt in range(1, retries + 1):
            try:
                self.conn = psycopg2.connect(**DB_CONFIG)
                self.cursor = self.conn.cursor()
                print_success("Connected to Plane database")
                return True
            except Exception as e:
                last_err = e
                print_info(f"Waiting for Plane DB ({attempt}/{retries})… {e}")
                _time.sleep(delay_seconds)
        print_error(
            f"Failed to connect to database after {retries} attempts: {last_err}"
        )
        return False

    def setup_environment(self) -> bool:
        """Setup Plane workspace, project, and admin user"""
        if IS_LIGHTWEIGHT:
            print_info(
                "Lightweight mode: Skipping database setup (already done in container)"
            )
            # Set dummy IDs for MCP config generation
            self.admin_user_id = "admin-user-id"
            self.workspace_id = "workspace-id"
            self.project_id = "project-id"
            return True

        try:
            # Get or create admin user
            self.cursor.execute(
                "SELECT id FROM users WHERE email = %s", (self.admin_email,)
            )
            result = self.cursor.fetchone()
            if result:
                self.admin_user_id = result[0]
                print_info("Admin user already exists")
            else:
                self.admin_user_id = str(uuid4())
                hashed_password = self.make_django_password("AdminUser123!")

                # Create user with schema fields compatible with both modes
                # Check if newer columns exist (lightweight mode has newer schema)
                try:
                    self.cursor.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = 'users' AND column_name = 'is_email_valid'"
                    )
                    has_email_valid = self.cursor.fetchone() is not None
                except Exception:
                    has_email_valid = False

                if has_email_valid:
                    # Newer schema (lightweight mode)
                    self.cursor.execute(
                        """
                        INSERT INTO users (id, username, email, first_name, last_name, avatar, password,
                                         date_joined, created_at, updated_at, last_location, created_location,
                                         is_superuser, is_managed, is_password_expired, is_active, is_staff,
                                         is_email_verified, is_password_autoset, token, user_timezone,
                                         last_login_ip, last_logout_ip, last_login_medium, last_login_uagent,
                                         is_bot, display_name, is_email_valid)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), NOW(), NOW(),
                               'web', 'web', false, false, false, true, false,
                               true, false, %s, 'UTC',
                               '', '', 'web', '', false, %s, true)
                    """,
                        (
                            self.admin_user_id,
                            "admin",
                            self.admin_email,
                            "Admin",
                            "User",
                            "",
                            hashed_password,
                            str(uuid4()),
                            "Admin User",
                        ),
                    )
                else:
                    # Older schema (full mode) - exclude newer columns
                    self.cursor.execute(
                        """
                        INSERT INTO users (id, username, email, first_name, last_name, avatar, password,
                                         date_joined, created_at, updated_at, last_location, created_location,
                                         is_superuser, is_managed, is_password_expired, is_active, is_staff,
                                         is_email_verified, is_password_autoset, token, user_timezone,
                                         last_login_ip, last_logout_ip, last_login_medium, last_login_uagent,
                                         is_bot, display_name)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), NOW(), NOW(),
                               'web', 'web', false, false, false, true, false,
                               true, false, %s, 'UTC',
                               '', '', 'web', '', false, %s)
                    """,
                        (
                            self.admin_user_id,
                            "admin",
                            self.admin_email,
                            "Admin",
                            "User",
                            "",
                            hashed_password,
                            str(uuid4()),
                            "Admin User",
                        ),
                    )
                print_success("Admin user created")

            # Ensure existing admin has a Django-compatible password
            if not result:
                pass
            else:
                # Optionally normalize password format if it's not Django-style
                try:
                    self.cursor.execute(
                        "SELECT password FROM users WHERE id=%s", (self.admin_user_id,)
                    )
                    pw = self.cursor.fetchone()[0]
                    if not isinstance(pw, str) or not pw.startswith("pbkdf2_sha256$"):
                        new_pw = self.make_django_password("AdminUser123!")
                        self.cursor.execute(
                            "UPDATE users SET password=%s, updated_at=NOW() WHERE id=%s",
                            (new_pw, self.admin_user_id),
                        )
                        print_info("Updated admin password to Django-compatible hash")
                except Exception:
                    # Non-fatal
                    pass

            # Get or create workspace
            workspace_slug = self.workspace_name.lower().replace(" ", "-")
            self.cursor.execute(
                "SELECT id FROM workspaces WHERE slug = %s", (workspace_slug,)
            )
            result = self.cursor.fetchone()
            if result:
                self.workspace_id = result[0]
                print_info("Workspace already exists")
            else:
                self.workspace_id = str(uuid4())
                # Check if timezone column exists in full mode
                self.cursor.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_name = 'workspaces' AND column_name = 'timezone'
                """
                )
                has_timezone = self.cursor.fetchone() is not None

                if has_timezone:
                    self.cursor.execute(
                        """
                        INSERT INTO workspaces (id, name, slug, created_by_id, owner_id, created_at, updated_at, timezone, background_color)
                        VALUES (%s, %s, %s, %s, %s, NOW(), NOW(), %s, %s)
                    """,
                        (
                            self.workspace_id,
                            self.workspace_name,
                            workspace_slug,
                            self.admin_user_id,
                            self.admin_user_id,
                            "UTC",
                            "#ffffff",
                        ),
                    )
                else:
                    # Older Plane schema without timezone/background_color
                    self.cursor.execute(
                        """
                        INSERT INTO workspaces (id, name, slug, created_by_id, owner_id, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                    """,
                        (
                            self.workspace_id,
                            self.workspace_name,
                            workspace_slug,
                            self.admin_user_id,
                            self.admin_user_id,
                        ),
                    )
                print_success("Workspace created")

            # Ensure admin is a member of the workspace (after we have workspace_id)
            self.cursor.execute(
                "SELECT 1 FROM workspace_members WHERE workspace_id=%s AND member_id=%s",
                (self.workspace_id, self.admin_user_id),
            )
            if self.cursor.fetchone() is None:
                self.cursor.execute(
                    """
                    INSERT INTO workspace_members (
                        id, workspace_id, member_id, role, view_props, default_props, issue_props,
                        is_active, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, NOW(), NOW())
                    """,
                    (
                        str(uuid4()),
                        self.workspace_id,
                        self.admin_user_id,
                        20,
                        "{}",
                        "{}",
                        "{}",
                        True,
                    ),
                )
                print_info("Added admin to workspace members")

            # Get or create project
            project_identifier = self.project_name.upper()[
                :5
            ]  # Use first 5 chars as identifier
            self.cursor.execute(
                "SELECT id FROM projects WHERE identifier = %s", (project_identifier,)
            )
            result = self.cursor.fetchone()
            if result:
                self.project_id = result[0]
                print_info("Project already exists")
            else:
                self.project_id = str(uuid4())
                # Check if newer project columns exist
                try:
                    self.cursor.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = 'projects' AND column_name = 'guest_view_all_features'"
                    )
                    has_guest_view = self.cursor.fetchone() is not None
                except Exception:
                    has_guest_view = False

                if has_guest_view:
                    # Full mode schema - check for all required columns
                    self.cursor.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_name = 'projects'
                        AND column_name IN ('intake_view', 'timezone')
                        AND is_nullable = 'NO'
                    """
                    )
                    required_cols = [row[0] for row in self.cursor.fetchall()]

                    # Build INSERT based on what columns exist
                    if "intake_view" in required_cols and "timezone" in required_cols:
                        # Full schema with all columns
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, intake_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled,
                                                guest_view_all_features, timezone)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, false, 0, 0, '{}', false, true,
                                   true, 'UTC')
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                    elif "intake_view" in required_cols:
                        # Schema with intake_view but no timezone
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, intake_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled,
                                                guest_view_all_features)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, false, 0, 0, '{}', false, true,
                                   true)
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                    else:
                        # Schema with only guest_view_all_features
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled,
                                                guest_view_all_features)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, 0, 0, '{}', false, true,
                                   true)
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                else:
                    # No guest_view_all_features - check for other required columns
                    self.cursor.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_name = 'projects'
                        AND column_name IN ('intake_view', 'timezone')
                        AND is_nullable = 'NO'
                    """
                    )
                    required_cols = [row[0] for row in self.cursor.fetchall()]

                    if "intake_view" in required_cols and "timezone" in required_cols:
                        # Schema with intake_view and timezone but no guest_view_all_features
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, intake_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled, timezone)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, false, 0, 0, '{}', false, true, 'UTC')
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                    elif "intake_view" in required_cols:
                        # Schema with intake_view but no timezone or guest_view_all_features
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, intake_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, false, 0, 0, '{}', false, true)
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                    else:
                        # Basic schema without intake_view, timezone, or guest_view_all_features
                        self.cursor.execute(
                            """
                            INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                                                created_at, updated_at, network, cycle_view, module_view,
                                                issue_views_view, page_view, archive_in, close_in,
                                                logo_props, is_time_tracking_enabled, is_issue_type_enabled)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
                                   true, true, 0, 0, '{}', false, true)
                        """,
                            (
                                self.project_id,
                                self.project_name,
                                f"{self.project_name} GitHub Issues",
                                project_identifier,
                                self.admin_user_id,
                                self.workspace_id,
                            ),
                        )
                print_success("Project created")

            # Ensure admin is a project member
            self.cursor.execute(
                "SELECT 1 FROM project_members WHERE project_id=%s AND member_id=%s",
                (self.project_id, self.admin_user_id),
            )
            if self.cursor.fetchone() is None:
                self.cursor.execute(
                    """
                    INSERT INTO project_members (
                        id, project_id, member_id, workspace_id, role, view_props, default_props,
                        sort_order, preferences, is_active, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb, %s, NOW(), NOW())
                    """,
                    (
                        str(uuid4()),
                        self.project_id,
                        self.admin_user_id,
                        self.workspace_id,
                        20,
                        "{}",
                        "{}",
                        0.0,
                        "{}",
                        True,
                    ),
                )
                print_info("Added admin to project members")

            # Ensure default states exist for the project (Plane UI depends on them)
            self.cursor.execute(
                "SELECT COUNT(*) FROM states WHERE project_id=%s", (self.project_id,)
            )
            num_states = self.cursor.fetchone()[0]
            if not num_states:
                default_states = [
                    ("Backlog", "backlog", 0, "backlog", True, False),
                    ("Todo", "todo", 1, "unstarted", False, False),
                    ("In Progress", "in_progress", 2, "started", False, False),
                    ("Done", "done", 3, "completed", False, False),
                ]
                for (
                    name,
                    slug,
                    seq,
                    group_name,
                    is_default,
                    is_triage,
                ) in default_states:
                    sid = str(uuid4())
                    self.cursor.execute(
                        """
                        INSERT INTO states (
                            id, name, description, color, slug, created_by_id, project_id, workspace_id,
                            sequence, "group", "default", is_triage, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                        """,
                        (
                            sid,
                            name,
                            "",
                            "#3B82F6",
                            slug,
                            self.admin_user_id,
                            self.project_id,
                            self.workspace_id,
                            float(seq),
                            group_name,
                            is_default,
                            is_triage,
                        ),
                    )
                print_info("Created default states for project")

            # In full mode, mark instance as setup complete to enable UI access
            print_info("Marking Plane instance as setup complete...")
            self.cursor.execute(
                """
                UPDATE instances
                SET is_setup_done = true
                WHERE is_setup_done = false
            """
            )
            if self.cursor.rowcount > 0:
                print_success("Instance marked as setup complete")
            else:
                print_info("Instance already marked as setup complete")

            self.conn.commit()
            return True

        except Exception as e:
            print_error(f"Failed to setup Plane environment: {e}")
            self.conn.rollback()
            return False

    def create_issue(
        self,
        title: str,
        description: str,
        state: str,
        labels: list[str],
        created_at: datetime,
        updated_at: datetime,
        external_id: str,
    ) -> str | None:
        """Create an issue in Plane"""
        try:
            # Clean and format description (no truncation)
            if description:
                clean_description = json.dumps({"content": description})
            else:
                clean_description = '{"content": ""}'

            # Create HTML version (no truncation)
            if description:
                html_description = (
                    description.replace("\n", "<br>")
                    .replace("*", "<em>")
                    .replace("**", "<strong>")
                )
                html_description = f"<div>{html_description}</div>"
            else:
                html_description = "<div></div>"

            # Create stripped description (no truncation)
            if description:
                stripped_description = (
                    description.replace("\n", " ").replace("*", "").replace("**", "")
                )
            else:
                stripped_description = ""

            # Truncate title if too long
            if len(title) > 255:
                title = title[:252] + "..."

            issue_id = str(uuid4())
            self.cursor.execute(
                """
                INSERT INTO issues (id, name, description, priority, sequence_id, created_by_id, project_id,
                                  workspace_id, description_html, description_stripped, sort_order, is_draft,
                                  external_id, external_source, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """,
                (
                    issue_id,
                    title,
                    clean_description,
                    "none",
                    1,
                    self.admin_user_id,
                    self.project_id,
                    self.workspace_id,
                    html_description,
                    stripped_description,
                    0.0,
                    False,
                    external_id,
                    "github",
                    created_at,
                    updated_at,
                ),
            )

            created_issue_id = self.cursor.fetchone()[0]

            # Handle labels
            for label_name in labels:
                # Get or create label
                self.cursor.execute(
                    "SELECT id FROM labels WHERE name = %s AND project_id = %s",
                    (label_name, self.project_id),
                )
                label_result = self.cursor.fetchone()

                if not label_result:
                    label_id = str(uuid4())
                    self.cursor.execute(
                        """
                        INSERT INTO labels (id, name, description, color, sort_order, created_by_id, project_id, workspace_id, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                    """,
                        (
                            label_id,
                            label_name,
                            f"Label: {label_name}",
                            "#3B82F6",
                            0.0,
                            self.admin_user_id,
                            self.project_id,
                            self.workspace_id,
                        ),
                    )
                else:
                    label_id = label_result[0]

                # Link issue to label
                self.cursor.execute(
                    """
                    INSERT INTO issue_labels (id, issue_id, label_id, project_id, workspace_id, created_by_id, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW())
                """,
                    (
                        str(uuid4()),
                        created_issue_id,
                        label_id,
                        self.project_id,
                        self.workspace_id,
                        self.admin_user_id,
                    ),
                )

            return created_issue_id

        except Exception as e:
            print_error(f"Failed to create issue '{title[:50]}...': {e}")
            self.conn.rollback()
            return None

    def _upload_github_data_via_api(self, issues_file: str, prs_file: str) -> bool:
        """Upload GitHub data by executing inside the container in lightweight mode"""
        print_info("Lightweight mode: Executing GitHub upload inside container")

        try:
            import subprocess

            # Copy the upload script and data files into the container
            print_step("Copying files to container...")
            subprocess.run(
                ["docker", "cp", issues_file, "plane-api:/tmp/issues.json"], check=True
            )
            subprocess.run(
                ["docker", "cp", prs_file, "plane-api:/tmp/pull_requests.json"],
                check=True,
            )

            # Create a simplified upload script for container execution
            container_script = '''
import json
import sys
import os
import time
from uuid import uuid4
import hashlib, secrets, base64

# Wait for database initialization to complete
print("🔄 Waiting for database initialization...")
for i in range(60):  # Wait up to 2 minutes
    if os.path.exists('/tmp/migrations_complete'):
        print("✅ Database initialization complete")
        break
    print(f"   Waiting for database... ({i+1}/60)")
    time.sleep(2)
else:
    print("⚠️ Database may not be fully ready, continuing anyway")

# Set Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'plane.settings.production')
import django
django.setup()

from django.db import connection

def make_django_password(password, iterations=260000):
    salt = secrets.token_hex(12)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), iterations)
    hash_b64 = base64.b64encode(dk).decode('ascii').strip()
    return f"pbkdf2_sha256${iterations}${salt}${hash_b64}"

print("🔄 Setting up Plane environment in container...")
cursor = connection.cursor()

# Optimize database settings for bulk operations (only runtime-changeable settings)
try:
    cursor.execute("SET synchronous_commit = OFF")
    print("✅ Database optimized for bulk operations")
except Exception as e:
    print(f"⚠️ Database optimization skipped: {e}")

# Verify database schema and add missing columns if needed
print("🔄 Verifying database schema...")
cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'workspaces' AND column_name = 'timezone'")
has_timezone = cursor.fetchone() is not None

cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'workspaces' AND column_name = 'background_color'")
has_background_color = cursor.fetchone() is not None

if not has_timezone:
    print("🔄 Adding missing timezone column to workspaces table...")
    cursor.execute("ALTER TABLE workspaces ADD COLUMN timezone VARCHAR(64) DEFAULT 'UTC'")
    print("✅ Added timezone column")

if not has_background_color:
    print("🔄 Adding missing background_color column to workspaces table...")
    cursor.execute("ALTER TABLE workspaces ADD COLUMN background_color VARCHAR(16) DEFAULT '#ffffff'")
    print("✅ Added background_color column")

# Also check projects table for missing columns
cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'projects' AND column_name = 'timezone'")
has_project_timezone = cursor.fetchone() is not None

cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'projects' AND column_name = 'intake_view'")
has_intake_view = cursor.fetchone() is not None

if not has_project_timezone:
    print("🔄 Adding missing timezone column to projects table...")
    cursor.execute("ALTER TABLE projects ADD COLUMN timezone VARCHAR(64) DEFAULT 'UTC'")
    print("✅ Added timezone column to projects")

if not has_intake_view:
    print("🔄 Adding missing intake_view column to projects table...")
    cursor.execute("ALTER TABLE projects ADD COLUMN intake_view BOOLEAN DEFAULT TRUE")
    print("✅ Added intake_view column to projects")

# Commit schema changes
connection.commit()
print("✅ Database schema verified and updated")

# Get admin user
cursor.execute("SELECT id FROM users WHERE email = %s", ["admin@demo.local"])
admin_user = cursor.fetchone()
if not admin_user:
    print("❌ Admin user not found")
    sys.exit(1)
admin_user_id = admin_user[0]

# Create workspace if not exists (with proper schema detection)
cursor.execute("SELECT id FROM workspaces WHERE slug = %s", ["test-demo"])
workspace = cursor.fetchone()
if not workspace:
    workspace_id = str(uuid4())
    # Use the verified schema (we already checked timezone column exists)
    cursor.execute("""
        INSERT INTO workspaces (id, name, slug, created_by_id, owner_id, created_at, updated_at, timezone, background_color)
        VALUES (%s, %s, %s, %s, %s, NOW(), NOW(), %s, %s)
    """, [workspace_id, "TEST Demo", "test-demo", admin_user_id, admin_user_id, 'UTC', '#ffffff'])
    print("✅ Workspace created")
else:
    workspace_id = workspace[0]
    print("✅ Workspace exists")

# Ensure admin is a workspace member
cursor.execute("SELECT 1 FROM workspace_members WHERE workspace_id=%s AND member_id=%s", [workspace_id, admin_user_id])
if cursor.fetchone() is None:
    cursor.execute("""
        INSERT INTO workspace_members (
            id, workspace_id, member_id, role, view_props, default_props,
            issue_props, is_active, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, NOW(), NOW())
    """, [str(uuid4()), workspace_id, admin_user_id, 20,
          '{}', '{}', '{}', True])
    print("✅ Added admin to workspace members")

# Create project if not exists (same as non-lightweight version)
cursor.execute("SELECT id FROM projects WHERE identifier = %s AND workspace_id = %s", ["TEST", workspace_id])
project = cursor.fetchone()
if not project:
    project_id = str(uuid4())
    # Use schema that matches Django migrations (all required columns)
    cursor.execute("""
        INSERT INTO projects (id, name, description, identifier, created_by_id, workspace_id,
                            created_at, updated_at, network, cycle_view, module_view,
                            issue_views_view, page_view, inbox_view, archive_in, close_in,
                            logo_props, is_time_tracking_enabled, is_issue_type_enabled,
                            guest_view_all_features)
        VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW(), 0, true, true,
               true, true, true, 0, 0, '{}', false, true, true)
    """, [project_id, "test", "test GitHub Issues", "TEST", admin_user_id, workspace_id])
    print("✅ Project created")
else:
    project_id = project[0]
    print("✅ Project exists")

# Ensure admin is a project member
cursor.execute("SELECT 1 FROM project_members WHERE project_id=%s AND member_id=%s", [project_id, admin_user_id])
if cursor.fetchone() is None:
    cursor.execute("""
        INSERT INTO project_members (
            id, project_id, member_id, workspace_id, role, view_props, default_props,
            sort_order, preferences, is_active, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb, %s, NOW(), NOW())
    """, [str(uuid4()), project_id, admin_user_id, workspace_id, 20,
          '{}', '{}', 0.0, '{}', True])
    print("✅ Added admin to project members")

# Generate API token (same as non-lightweight version)
token_id = str(uuid4())
token_value = f"plane_{uuid4().hex[:32]}"
cursor.execute("""
    INSERT INTO api_tokens (id, token, label, user_type, created_by_id, user_id, workspace_id,
                          description, is_active, is_service, created_at, updated_at)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
""", [token_id, token_value, "MCP Integration Token", 0, admin_user_id, admin_user_id, workspace_id,
      "API token for MCP server integration", True, False])

print(f"✅ API token created: {token_value}")

# Load and upload GitHub issues with memory optimization
print("🔄 Loading GitHub issues...")
import time
load_start = time.time()

with open("/tmp/issues.json", "r") as f:
    issues = json.load(f)

load_time = time.time() - load_start
print(f"📊 Loaded {len(issues)} issues in {load_time:.2f}s")

# Create default issue states in bulk
print("🔄 Creating issue states...")
states_data = [
    ("backlog", "Backlog", "#3B82F6", 1.0, "backlog", True),
    ("todo", "To Do", "#F59E0B", 2.0, "unstarted", False),
    ("in_progress", "In Progress", "#10B981", 3.0, "started", False),
    ("done", "Done", "#6B7280", 4.0, "completed", False),
    ("cancelled", "Cancelled", "#EF4444", 5.0, "cancelled", False)
]

# Prepare bulk state data
bulk_states = []
for state_data in states_data:
    state_id = str(uuid4())
    bulk_states.append((
        state_id, state_data[1], "", state_data[2], state_data[0], admin_user_id,
        project_id, workspace_id, state_data[3], state_data[4], state_data[5], False
    ))

# Bulk insert states
cursor.executemany("""
    INSERT INTO states (id, name, description, color, slug, created_by_id, project_id,
                      workspace_id, sequence, "group", "default", is_triage, created_at, updated_at)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
    ON CONFLICT DO NOTHING
""", bulk_states)
connection.commit()
print("✅ States created")

# Get default state ID
cursor.execute("SELECT id FROM states WHERE project_id = %s AND slug = 'backlog'", [project_id])
default_state = cursor.fetchone()
default_state_id = default_state[0] if default_state else None

# Upload issues in bulk for maximum performance
print("🔄 Preparing bulk upload of issues...")
import time
start_time = time.time()

# Pre-generate UUIDs in bulk for better performance
print(f"🔄 Pre-generating {len(issues)} UUIDs...")
uuid_pool = [str(uuid4()) for _ in range(len(issues))]
print("✅ UUIDs generated")

# Prepare bulk data with optimized processing
bulk_issues = []
issues_uploaded = 0
batch_size = 2000  # Larger batches for better performance

print(f"🔄 Processing {len(issues)} issues in batches of {batch_size}...")

for i, issue in enumerate(issues):
    try:
        title = issue.get("title", "")[:255] if issue.get("title") else f"Issue #{issue.get('number', i+1)}"
        body_text = issue.get("body", "") or ""

        # Simplified description format for speed
        description = json.dumps({"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": body_text[:1000]}]}]})
        external_id = str(issue.get("number", i+1))

        # Use actual GitHub issue number for sequence_id to preserve real numbering
        github_issue_number = issue.get("number", i+1)

        # Use pre-generated UUID
        issue_id = uuid_pool[i]

        bulk_issues.append((
            issue_id, title, description, "none", github_issue_number, admin_user_id, project_id,
            workspace_id, f"<p>{body_text[:500]}</p>" if body_text else "<p></p>",
            body_text[:500], 0.0, False, external_id, "github", default_state_id
        ))
        issues_uploaded += 1

        # Process in larger batches for better performance
        if len(bulk_issues) >= batch_size:
            batch_start = time.time()
            print(f"🔄 Bulk inserting {len(bulk_issues)} issues...")
            cursor.executemany("""
                INSERT INTO issues (id, name, description, priority, sequence_id, created_by_id, project_id,
                                  workspace_id, description_html, description_stripped, sort_order, is_draft,
                                  external_id, external_source, state_id, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """, bulk_issues)
            connection.commit()
            batch_time = time.time() - batch_start
            elapsed = time.time() - start_time
            rate = issues_uploaded / elapsed if elapsed > 0 else 0
            batch_rate = len(bulk_issues) / batch_time if batch_time > 0 else 0
            print(f"✅ Uploaded {issues_uploaded}/{len(issues)} issues (batch: {batch_rate:.1f}/sec, overall: {rate:.1f}/sec)")
            bulk_issues = []

    except Exception as e:
        print(f"⚠️ Failed to prepare issue {i}: {e}")
        continue

# Upload remaining issues
if bulk_issues:
    print(f"🔄 Bulk inserting final {len(bulk_issues)} issues...")
    cursor.executemany("""
        INSERT INTO issues (id, name, description, priority, sequence_id, created_by_id, project_id,
                          workspace_id, description_html, description_stripped, sort_order, is_draft,
                          external_id, external_source, state_id, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
    """, bulk_issues)
    connection.commit()

upload_time = time.time() - start_time
rate = issues_uploaded / upload_time if upload_time > 0 else 0
print(f"✅ Uploaded {issues_uploaded} issues in {upload_time:.2f}s ({rate:.1f} issues/sec)")

print(f"WORKSPACE_ID:{workspace_id}")
print(f"PROJECT_ID:{project_id}")
print(f"API_TOKEN:{token_value}")
print(f"ISSUES_UPLOADED:{issues_uploaded}")
'''

            # Execute the script inside the container (increased timeout for bulk operations)
            print_step("Executing setup inside container...")
            result = subprocess.run(
                ["docker", "exec", "-i", "plane-api", "python", "-c", container_script],
                capture_output=True,
                text=True,
                timeout=600,
            )  # 10 minutes for large datasets

            if result.returncode != 0:
                print_error(f"Container setup failed: {result.stderr}")
                return False

            # Parse the output to get the token and IDs
            output_lines = result.stdout.strip().split("\n")
            api_token = None
            issues_uploaded = 0

            # Print container output for debugging
            for line in output_lines:
                if line.startswith("API_TOKEN:"):
                    api_token = line.split(":", 1)[1]
                elif line.startswith("WORKSPACE_ID:"):
                    self.workspace_id = line.split(":", 1)[1]
                elif line.startswith("PROJECT_ID:"):
                    self.project_id = line.split(":", 1)[1]
                elif line.startswith("ISSUES_UPLOADED:"):
                    issues_uploaded = int(line.split(":", 1)[1])
                elif any(
                    line.startswith(prefix) for prefix in ["🔄", "✅", "📊", "⚠️", "❌"]
                ):
                    print_info(f"Container: {line}")

            if api_token:
                print_success(
                    f"GitHub data uploaded via container: {issues_uploaded} issues"
                )
                # Store the token for MCP config generation
                self._api_token = api_token
                return True
            else:
                print_error("Failed to get API token from container")
                return False

        except Exception as e:
            print_error(f"Failed to upload GitHub data via container: {e}")
            return False

    def upload_github_data(self, issues_file: str, prs_file: str) -> bool:
        """Upload GitHub issues to Plane (PRs skipped by policy)."""
        if IS_LIGHTWEIGHT:
            return self._upload_github_data_via_api(issues_file, prs_file)

        try:
            # Load issues with timing
            print_step("Loading GitHub issues...")
            import time as time_module

            load_start = time_module.time()
            with open(issues_file) as f:
                issues = json.load(f)
            load_time = time_module.time() - load_start
            print_success(f"Loaded {len(issues)} issues in {load_time:.2f}s")

            # Upload issues in bulk for maximum performance (full mode)
            print_step("Uploading issues to Plane with bulk operations...")
            start_time = time_module.time()

            # Optimize database for bulk operations (only runtime-changeable settings)
            try:
                self.cursor.execute("SET synchronous_commit = OFF")
                print_info("Database optimized for bulk operations")
            except Exception as e:
                print_info(f"Database optimization skipped: {e}")

            # Pre-generate UUIDs for better performance
            print_info(f"Pre-generating {len(issues)} UUIDs...")
            uuid_pool = [str(uuid4()) for _ in range(len(issues))]

            # Prepare bulk data
            bulk_issues = []
            issues_uploaded = 0
            batch_size = 2000

            print_info(f"Processing {len(issues)} issues in batches of {batch_size}...")

            for i, issue in enumerate(issues):
                try:
                    title = issue.get("title", "Untitled Issue")[:255]
                    body_text = issue.get("body", "") or ""
                    external_id = str(issue.get("number", i + 1))

                    # Use actual GitHub issue number for sequence_id to preserve real numbering
                    github_issue_number = issue.get("number", i + 1)

                    # Simplified description for speed
                    description = json.dumps(
                        {
                            "type": "doc",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [
                                        {"type": "text", "text": body_text[:1000]}
                                    ],
                                }
                            ],
                        }
                    )

                    issue_id = uuid_pool[i]
                    bulk_issues.append(
                        (
                            issue_id,
                            title,
                            description,
                            "none",
                            github_issue_number,
                            self.admin_user_id,
                            self.project_id,
                            self.workspace_id,
                            f"<p>{body_text[:500]}</p>" if body_text else "<p></p>",
                            body_text[:500],
                            0.0,
                            False,
                            external_id,
                            "github",
                            None,  # state_id will be set later
                        )
                    )
                    issues_uploaded += 1

                    # Process in batches
                    if len(bulk_issues) >= batch_size:
                        batch_start = time_module.time()
                        print_info(f"Bulk inserting {len(bulk_issues)} issues...")
                        self.cursor.executemany(
                            """
                            INSERT INTO issues (id, name, description, priority, sequence_id, created_by_id, project_id,
                                              workspace_id, description_html, description_stripped, sort_order, is_draft,
                                              external_id, external_source, state_id, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                        """,
                            bulk_issues,
                        )
                        self.conn.commit()
                        batch_time = time_module.time() - batch_start
                        elapsed = time_module.time() - start_time
                        rate = issues_uploaded / elapsed if elapsed > 0 else 0
                        batch_rate = (
                            len(bulk_issues) / batch_time if batch_time > 0 else 0
                        )
                        print_info(
                            f"Uploaded {issues_uploaded}/{len(issues)} issues (batch: {batch_rate:.1f}/sec, overall: {rate:.1f}/sec)"
                        )
                        bulk_issues = []

                except Exception as e:
                    print_info(f"Failed to prepare issue {i}: {e}")
                    continue

            # Upload remaining issues
            if bulk_issues:
                print_info(f"Bulk inserting final {len(bulk_issues)} issues...")
                self.cursor.executemany(
                    """
                    INSERT INTO issues (id, name, description, priority, sequence_id, created_by_id, project_id,
                                      workspace_id, description_html, description_stripped, sort_order, is_draft,
                                      external_id, external_source, state_id, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                """,
                    bulk_issues,
                )
                self.conn.commit()

            upload_time = time_module.time() - start_time
            rate = issues_uploaded / upload_time if upload_time > 0 else 0
            print_success(
                f"Uploaded {issues_uploaded} issues in {upload_time:.2f}s ({rate:.1f} issues/sec)"
            )

            print_info("Skipping pull requests upload (issues only)")

            self.conn.commit()

            # Recalculate per-project sequence_id to be dense and ordered by created_at
            print_step("Recalculating project issue sequence_ids...")
            self.cursor.execute(
                """
                WITH ordered AS (
                  SELECT id, ROW_NUMBER() OVER (PARTITION BY project_id ORDER BY created_at ASC, id ASC) AS rn
                  FROM issues
                  WHERE project_id = %s
                )
                UPDATE issues i SET sequence_id = o.rn FROM ordered o WHERE i.id = o.id;
                """,
                (self.project_id,),
            )

            # Assign a default state to any issues without a state so they show in UI
            print_step("Assigning default state to issues without one...")
            self.cursor.execute(
                """
                WITH s AS (
                  SELECT id FROM states WHERE project_id=%s ORDER BY sequence ASC LIMIT 1
                )
                UPDATE issues SET state_id=(SELECT id FROM s) WHERE project_id=%s AND state_id IS NULL;
                """,
                (self.project_id, self.project_id),
            )
            self.conn.commit()
            return True

        except Exception as e:
            print_error(f"Failed to upload GitHub data: {e}")
            self.conn.rollback()
            return False

    def generate_api_token(self) -> str | None:
        """Generate a Plane API token for the admin user"""
        if IS_LIGHTWEIGHT:
            # In lightweight mode, use the token generated by container execution
            if hasattr(self, "_api_token"):
                return self._api_token
            else:
                # Fallback dummy token
                dummy_token = f"plane_{secrets.token_hex(16)}"
                print_success(
                    f"Generated dummy API token for lightweight mode: {dummy_token}"
                )
                return dummy_token

        try:
            # Generate API token
            token_id = str(uuid4())
            token_value = f"plane_{uuid4().hex[:32]}"

            self.cursor.execute(
                """
                INSERT INTO api_tokens (id, token, label, user_type, created_by_id, user_id, workspace_id,
                                      description, is_active, is_service, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """,
                (
                    token_id,
                    token_value,
                    "MCP Integration Token",
                    0,
                    self.admin_user_id,
                    self.admin_user_id,
                    self.workspace_id,
                    "API token for MCP server integration",
                    True,
                    False,
                ),
            )

            self.conn.commit()
            print_success(f"Plane API token created: {token_value}")
            return token_value

        except Exception as e:
            print_error(f"Failed to create Plane API token: {e}")
            self.conn.rollback()
            return None

    def update_mcp_config(self, plane_token: str):
        """Update the existing MCP config file with real values"""
        try:
            config_path = "config/mcp-config.json"
            example_path = "config/mcp-config.json.example"

            # Create config from example if it doesn't exist
            if not os.path.exists(config_path):
                if os.path.exists(example_path):
                    print_info("Creating MCP config from example...")
                    import shutil

                    shutil.copy(example_path, config_path)
                else:
                    print_error(f"MCP config example not found: {example_path}")
                    return False

            # Read existing config
            with open(config_path) as f:
                config = json.load(f)

            # Ensure Plane server configuration exists
            if "mcpServers" not in config:
                config["mcpServers"] = {}
            if "plane" not in config["mcpServers"]:
                config["mcpServers"]["plane"] = {
                    "command": "node",
                    "args": ["../mcp-servers/plane/src/index.js"],
                    "env": {},
                }

            # Update only Plane values, preserve existing Mattermost values
            plane_env = config["mcpServers"]["plane"].setdefault("env", {})
            plane_env["PLANE_API_KEY"] = plane_token
            # Also write to PLANE_API_TOKEN for consumers expecting that key
            plane_env["PLANE_API_TOKEN"] = plane_token

            # Determine API base URL based on deployment mode
            # Check if we're in lightweight mode by looking for lightweight docker-compose or env file
            is_lightweight = False
            if os.path.exists("docker-compose.yml"):
                try:
                    with open("docker-compose.yml") as f:
                        compose_content = f.read()
                        # In lightweight mode, plane-proxy is commented out and plane-api has exposed ports
                        if (
                            "# STEP 2: Remove plane-proxy" in compose_content
                            or "# STEP 2: Expose API directly" in compose_content
                        ) and "8001:8000" in compose_content:
                            is_lightweight = True
                except Exception:
                    pass

            if is_lightweight:
                # Lightweight mode: API is exposed directly on port 8001
                plane_env["PLANE_API_BASE_URL"] = "http://localhost:8001"
            else:
                # Regular mode: Use proxy endpoint on port 8001
                plane_env["PLANE_API_BASE_URL"] = "http://localhost:8001"

            # Provide both workspace keys that different tools might read
            plane_env["PLANE_WORKSPACE"] = self.workspace_name
            plane_env["PLANE_WORKSPACE_SLUG"] = self.workspace_name

            # Write updated config
            with open(config_path, "w") as f:
                json.dump(config, f, indent=2)

            print_success(f"MCP config updated: {config_path}")
            print_info(f"Plane API Key: {plane_token}")
            print_info(f"Plane Workspace: {self.workspace_name}")

            return True

        except Exception as e:
            print_error(f"Failed to update MCP config: {e}")
            return False

    def close(self):
        """Close database connection"""
        if self.cursor:
            self.cursor.close()
        if self.conn:
            self.conn.close()


def main():
    """Main function"""
    print("🚀 GitHub to Plane Upload")
    print("=" * 50)

    # Use command line arguments or defaults
    workspace_name = sys.argv[1] if len(sys.argv) > 1 else "test-demo"
    project_name = sys.argv[2] if len(sys.argv) > 2 else "test"
    admin_email = sys.argv[3] if len(sys.argv) > 3 else "admin@demo.local"
    issues_file = sys.argv[4] if len(sys.argv) > 4 else "data/issues.json"
    prs_file = sys.argv[5] if len(sys.argv) > 5 else "data/pull_requests.json"

    # Validate files exist
    if not os.path.exists(issues_file):
        print_error(f"Issues file not found: {issues_file}")
        return False

    if not os.path.exists(prs_file):
        print_error(f"PRs file not found: {prs_file}")
        return False

    # Create uploader and upload data
    uploader = PlaneUploader(workspace_name, project_name, admin_email)

    try:
        if not uploader.connect():
            return False

        if not uploader.setup_environment():
            return False

        if not uploader.upload_github_data(issues_file, prs_file):
            return False

        # Generate API token and MCP config
        print_step("Generating API token and MCP configuration...")
        plane_token = uploader.generate_api_token()
        if not plane_token:
            return False

        if not uploader.update_mcp_config(plane_token):
            return False

        print_success("GitHub data uploaded successfully to Plane!")
        print_info(f"Workspace: {workspace_name}")
        print_info(f"Project: {project_name}")
        print_info("Access Plane at: http://localhost:8001")
        print_info("MCP configuration is ready to use!")

        return True

    finally:
        uploader.close()


if __name__ == "__main__":
    import os

    success = main()
    sys.exit(0 if success else 1)
