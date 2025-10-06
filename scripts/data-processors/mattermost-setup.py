#!/usr/bin/env python3
"""
Mattermost Fast Setup - Direct Database Approach
Creates admin user, team, channels, and API token via direct database queries.
"""

import json
import os
import time
import uuid
from pathlib import Path

import bcrypt
import psycopg2
import requests


def print_step(message):
    print(f"🔄 {message}")


def print_success(message):
    print(f"✅ {message}")


def print_error(message):
    print(f"❌ {message}")


def print_info(message):
    print(f"ℹ️ {message}")


def print_warning(message):
    print(f"⚠️ {message}")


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


def verify_required_files():
    """Verify all required files exist before starting"""
    print_step("Verifying required files...")

    required_files = ["config/mcp-config.json.example"]

    # Check for docker-compose file with either extension
    compose_file = None
    if os.path.exists("docker-compose.yml"):
        compose_file = "docker-compose.yml"
    elif os.path.exists("docker-compose.yaml"):
        compose_file = "docker-compose.yaml"

    if not compose_file:
        required_files.append("docker-compose.yml or docker-compose.yaml")

    missing_files = []
    for file_path in required_files:
        if not os.path.exists(file_path):
            missing_files.append(file_path)

    if missing_files:
        print_error("Missing required files:")
        for file_path in missing_files:
            print_error(f"  - {file_path}")
        print_error("Please ensure you're running from the template directory")
        return False

    print_success("All required files found")
    return True


def retry_operation(operation, max_attempts=3, delay=2, operation_name="Operation"):
    """Retry an operation with exponential backoff"""
    for attempt in range(max_attempts):
        try:
            return operation()
        except Exception as e:
            if attempt == max_attempts - 1:
                print_error(
                    f"{operation_name} failed after {max_attempts} attempts: {e}"
                )
                raise
            else:
                print_warning(
                    f"{operation_name} failed (attempt {attempt + 1}/{max_attempts}): {e}"
                )
                print_info(f"Retrying in {delay} seconds...")
                time.sleep(delay)
                delay *= 2  # Exponential backoff


class MattermostSetup:
    def __init__(self, project_name="test"):
        self.project_name = project_name
        self.team_name = f"{project_name}-demo"
        self.db_config = {
            "host": "localhost",
            "port": 5433,
            "database": "mattermost",
            "user": "mattermost",
            "password": "mattermost",
        }
        self.conn = None
        self.admin_user_id = None
        self.team_id = None
        self.api_token = None
        self._lightweight = self._is_lightweight()
        # Base URL for Mattermost API (used in lightweight mode)
        self.base_url = os.getenv("MATTERMOST_URL", "http://localhost:8065").rstrip("/")

    def _is_lightweight(self) -> bool:
        try:
            if os.path.exists("docker-compose.yml"):
                with open("docker-compose.yml") as f:
                    cc = f.read()
                    return (
                        "Use Ubuntu-based Mattermost with embedded PostgreSQL" in cc
                        or "/docker-entrypoint-mattermost-lightweight.sh" in cc
                        or "port 5433" in cc
                    )
        except Exception:
            pass
        return False

    def _admin_email(self) -> str:
        # Always use fixed admin for consistency across scripts
        return "admin@demo.local"

    def connect_db(self):
        """Connect to Mattermost database with retry logic"""
        print_step("Connecting to Mattermost database...")

        def db_connect():
            return psycopg2.connect(**self.db_config)

        try:
            self.conn = retry_operation(
                db_connect,
                max_attempts=5,
                delay=3,
                operation_name="Database connection",
            )
            print_success("Connected to Mattermost database")
            return True
        except Exception as e:
            print_error(f"Failed to connect to database after retries: {e}")
            print_error("Please ensure:")
            print_error("  1. Docker containers are running")
            print_error("  2. Mattermost database is healthy")
            print_error("  3. Port 5433 is accessible")
            return False

    # -------------------- Lightweight API-only helpers --------------------
    def _wait_for_mm_api(self, timeout_seconds: int = 120) -> bool:
        print_step("Waiting for Mattermost API to be ready...")
        start = time.time()
        while time.time() - start < timeout_seconds:
            try:
                r = requests.get("http://localhost:8065/api/v4/system/ping", timeout=5)
                if r.status_code == 200:
                    print_success("Mattermost API is ready!")
                    return True
            except Exception:
                pass
            time.sleep(2)
        print_warning("Mattermost API readiness timed out")
        return False

    def _api_login(
        self, session: requests.Session, login_id: str, password: str
    ) -> dict | None:
        try:
            resp = session.post(
                "http://localhost:8065/api/v4/users/login",
                json={"login_id": login_id, "password": password},
                timeout=10,
            )
            if resp.status_code == 200:
                return resp.json()
            return None
        except Exception:
            return None

    def _api_create_token(self, session: requests.Session, user_id: str) -> str | None:
        try:
            r = session.post(
                f"http://localhost:8065/api/v4/users/{user_id}/tokens",
                json={"description": "MCP Integration Token"},
                timeout=10,
            )
            if r.status_code in (200, 201):
                return r.json().get("token")
        except Exception:
            pass
        return None

    def verify_database_schema(self):
        """Verify required database tables exist"""
        print_step("Verifying database schema...")

        required_tables = [
            "users",
            "teams",
            "teammembers",
            "channels",
            "channelmembers",
            "useraccesstokens",
        ]

        try:
            with self.conn.cursor() as cursor:
                for table in required_tables:
                    cursor.execute(
                        "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = %s)",
                        (table,),
                    )
                    if not cursor.fetchone()[0]:
                        print_error(f"Required table '{table}' not found in database")
                        print_error("Database may not be properly initialized")
                        return False

            print_success("Database schema verified")
            return True
        except Exception as e:
            print_error(f"Failed to verify database schema: {e}")
            return False

    def generate_id(self):
        """Generate a 26-character ID like Mattermost uses"""
        return str(uuid.uuid4()).replace("-", "")[:26]

    def get_current_timestamp(self):
        """Get current timestamp in milliseconds"""
        return int(time.time() * 1000)

    def create_admin_user(self):
        """Create admin user via API call"""
        print_step("Creating admin user...")

        # Check if user already exists via database
        with self.conn.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM users WHERE email = %s AND deleteat = 0",
                (self._admin_email(),),
            )
            existing = cursor.fetchone()
            if existing:
                self.admin_user_id = existing[0]
                print_success("Admin user already exists")
                return True

        # Create user via API
        user_data = {
            "email": self._admin_email(),
            "username": "admin",
            "nickname": "Admin User",
            "password": "AdminUser123!",
            "first_name": "Admin",
            "last_name": "User",
        }

        try:
            response = requests.post(
                "http://localhost:8065/api/v4/users", json=user_data
            )
            print_info(f"User creation response: {response.status_code}")
            if response.status_code == 201:
                user_info = response.json()
                self.admin_user_id = user_info["id"]
                print_success(f"Admin user created: {self._admin_email()}")
                return True
            elif response.status_code == 403:
                # Fall back to creating the user directly in the database
                try:
                    with self.conn.cursor() as cursor:
                        # Check again in case it was created concurrently
                        cursor.execute(
                            "SELECT id FROM users WHERE email=%s AND deleteat=0",
                            (self._admin_email(),),
                        )
                        row = cursor.fetchone()
                        if row:
                            self.admin_user_id = row[0]
                            print_success("Admin user already exists")
                            return True
                        user_id = str(uuid.uuid4()).replace("-", "")[:26]
                        now = int(time.time() * 1000)
                        hashed_pw = bcrypt.hashpw(
                            b"AdminUser123!", bcrypt.gensalt()
                        ).decode()
                        cursor.execute(
                            """
                            INSERT INTO users (
                                id, createat, updateat, deleteat, username, password, authdata, authservice, email,
                                emailverified, nickname, firstname, lastname, roles, allowmarketing, props, notifyprops,
                                lastpasswordupdate, lastpictureupdate, failedattempts, locale, mfaactive, mfasecret,
                                position, timezone, remoteid, lastlogin, mfausedtimestamps
                            ) VALUES (
                                %s, %s, %s, 0, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s
                            )
                            """,
                            (
                                user_id,
                                now,
                                now,
                                "admin",
                                hashed_pw,
                                "local:admin@demo.local",
                                "",
                                self._admin_email(),
                                True,
                                "Admin",
                                "Admin",
                                "User",
                                "system_admin system_user",
                                False,
                                "{}",
                                "{}",
                                now,
                                now,
                                0,
                                "en",
                                False,
                                "",
                                "",
                                "{}",
                                "",
                                now,
                                None,
                            ),
                        )
                        self.conn.commit()
                        self.admin_user_id = user_id
                        print_success("Admin user created directly in DB (fallback)")
                        return True
                except Exception as db_e:
                    print_error(f"DB fallback for admin creation failed: {db_e}")
                    return False
            else:
                print_error(f"Failed to create admin user: {response.status_code}")
                print_error(f"Response: {response.text}")
                return False
        except Exception as e:
            print_error(f"Failed to create admin user: {e}")
            return False

    def create_team(self):
        """Create team via direct database insertion"""
        print_step("Creating team...")

        self.team_id = self.generate_id()
        current_time = self.get_current_timestamp()

        # Check if team already exists
        with self.conn.cursor() as cursor:
            cursor.execute("SELECT id FROM teams WHERE name = %s", (self.team_name,))
            if cursor.fetchone():
                print_success("Team already exists")
                cursor.execute(
                    "SELECT id FROM teams WHERE name = %s", (self.team_name,)
                )
                self.team_id = cursor.fetchone()[0]
                return True

        # Create team
        with self.conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO teams (
                    id, createat, updateat, deleteat, displayname, name, description,
                    email, type, companyname, alloweddomains, inviteid, schemeid,
                    allowopeninvite, lastteamiconupdate, groupconstrained, cloudlimitsarchived
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
                (
                    self.team_id,
                    current_time,
                    current_time,
                    0,
                    f"{self.project_name.upper()} Demo",
                    self.team_name,
                    f"Demo team for {self.project_name} project",
                    "",
                    "O",
                    "",
                    "",
                    str(uuid.uuid4()).replace("-", "")[:32],
                    "",
                    True,
                    current_time,
                    False,
                    False,
                ),
            )
            self.conn.commit()

        print_success(f"Team created: {self.team_name} (ID: {self.team_id})")
        return True

    def create_team_membership(self):
        """Add admin user to team"""
        print_step("Adding admin user to team...")

        current_time = self.get_current_timestamp()

        # Check if team membership already exists
        with self.conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT userid FROM teammembers WHERE teamid = %s AND userid = %s
            """,
                (self.team_id, self.admin_user_id),
            )
            if cursor.fetchone():
                print_success("Team membership already exists")
                return True

        # Create team membership
        with self.conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO teammembers (
                    teamid, userid, roles, deleteat, schemeuser, schemeadmin, schemeguest, createat
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
                (
                    self.team_id,
                    self.admin_user_id,
                    "team_admin team_user",
                    0,
                    True,
                    True,
                    False,
                    current_time,
                ),
            )
            self.conn.commit()

        print_success(f"Admin user added to team {self.team_name}")
        return True

    def create_channels(self):
        """Create default channels via direct database insertion"""
        print_step("Creating channels...")

        current_time = self.get_current_timestamp()
        channels = [
            (
                "town-square",
                "Town Square",
                "Default channel for team-wide communication",
            ),
            ("off-topic", "Off-Topic", "A place for non-work-related conversations"),
            ("general", "General", "General discussion channel"),
        ]

        created_channels = []

        for channel_name, display_name, purpose in channels:
            channel_id = self.generate_id()

            # Check if channel already exists
            with self.conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id FROM channels WHERE name = %s AND teamid = %s
                """,
                    (channel_name, self.team_id),
                )
                if cursor.fetchone():
                    print_success(f"Channel {channel_name} already exists")
                    continue

            # Create channel
            with self.conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO channels (
                        id, createat, updateat, deleteat, teamid, type, displayname,
                        name, header, purpose, lastpostat, totalmsgcount, extraupdateat,
                        creatorid, schemeid, groupconstrained, shared, totalmsgcountroot,
                        lastrootpostat, bannerinfo, defaultcategoryname
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                    (
                        channel_id,
                        current_time,
                        current_time,
                        0,
                        self.team_id,
                        "O",
                        display_name,
                        channel_name,
                        "",
                        purpose,
                        current_time,
                        0,
                        current_time,
                        self.admin_user_id,
                        "",
                        False,
                        False,
                        0,
                        current_time,
                        "{}",
                        "",
                    ),
                )
                self.conn.commit()

            created_channels.append((channel_name, channel_id))
            print_success(f"Channel created: {channel_name} (ID: {channel_id})")

        return created_channels

    def create_channel_memberships(self, channels):
        """Add admin user to all channels"""
        print_step("Adding admin user to channels...")

        current_time = self.get_current_timestamp()

        for channel_name, channel_id in channels:
            # Check if channel membership already exists
            with self.conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT userid FROM channelmembers WHERE channelid = %s AND userid = %s
                """,
                    (channel_id, self.admin_user_id),
                )
                if cursor.fetchone():
                    print_success(
                        f"Channel membership for {channel_name} already exists"
                    )
                    continue

            # Create channel membership
            with self.conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO channelmembers (
                        channelid, userid, roles, notifyprops, lastviewedat, msgcount, mentioncount, urgentmentioncount, schemeuser, schemeadmin
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                    (
                        channel_id,
                        self.admin_user_id,
                        "channel_admin channel_user",
                        "{}",
                        current_time,
                        0,
                        0,
                        0,
                        True,
                        True,
                    ),
                )
                self.conn.commit()

            print_success(f"Admin user added to channel {channel_name}")

        return True

    def create_api_token(self):
        """Create personal access token via API call"""
        print_step("Creating API token...")

        # Check if token already exists for this user (prefer reusing)
        with self.conn.cursor() as cursor:
            cursor.execute(
                "SELECT token FROM useraccesstokens WHERE userid=%s AND isactive=true LIMIT 1",
                (self.admin_user_id,),
            )
            row = cursor.fetchone()
            if row:
                self.api_token = row[0]
                print_success("API token already exists")
                return True
        # Create token
        token_id = self.generate_id()
        self.api_token = self.generate_id()  # 26-character token
        with self.conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO useraccesstokens (id, token, userid, description, isactive) VALUES (%s,%s,%s,%s,%s)",
                (
                    token_id,
                    self.api_token,
                    self.admin_user_id,
                    "MCP Integration Token",
                    True,
                ),
            )
            self.conn.commit()
        print_success(f"API token created: {self.api_token}")
        return True

    def update_mcp_config(self):
        """Update MCP config with generated token"""
        print_step("Updating MCP config...")

        # Check if config exists, if not create from example
        config_path = Path("config/mcp-config.json")
        example_path = Path("config/mcp-config.json.example")

        if not config_path.exists():
            if example_path.exists():
                print_info("Creating MCP config from example...")
                import shutil

                shutil.copy(example_path, config_path)
            else:
                print_error(
                    "MCP config example not found: config/mcp-config.json.example"
                )
                return False

        try:
            with open(config_path) as f:
                config = json.load(f)

            # Update Mattermost values and preserve others if present
            mm_server = config.setdefault("mcpServers", {}).setdefault("mattermost", {})
            mm_env = mm_server.setdefault("env", {})

            mm_env["MATTERMOST_TOKEN"] = self.api_token
            mm_env["MATTERMOST_TEAM"] = self.team_name
            # Ensure endpoint is present for MCP tests/clients
            base_url = mm_env.get("MATTERMOST_URL", "http://localhost:8065").rstrip("/")
            mm_env["MATTERMOST_ENDPOINT"] = f"{base_url}/api/v4"

            # Update to Claude Desktop format with absolute paths
            import os

            actual_path = os.path.abspath(".")

            # Ensure Claude Desktop format
            mm_server["type"] = "stdio"

            # Replace placeholder with actual absolute path
            if "ABSOLUTE_PATH_TO_REPO" in str(mm_server.get("args", [])):
                mm_server["args"] = [
                    f"{actual_path}/../mcp-servers/mattermost-official/dist/main.js"
                ]

            # Remove cwd for Claude Desktop compatibility
            if "cwd" in mm_server:
                del mm_server["cwd"]
            with open(config_path, "w") as f:
                json.dump(config, f, indent=2)
            print_success(f"MCP config updated: {config_path}")
            print_info(f"Mattermost Token: {self.api_token}")
            print_info(f"Mattermost Team: {self.team_name}")

            # Log which servers are configured
            servers = list(config.get("mcpServers", {}).keys())
            if servers:
                print_info(f"Configured MCP servers: {', '.join(servers)}")

            return True

        except Exception as e:
            print_error(f"Failed to update MCP config: {e}")
            return False

    def setup_lightweight_mode(self):
        """Setup for lightweight mode using API-only approach"""
        print_info("Setting up Mattermost in lightweight mode...")

        # Wait for Mattermost to be ready
        print_step("Waiting for Mattermost API to be ready...")
        max_wait = 120  # 2 minutes
        for i in range(max_wait):
            try:
                response = requests.get(
                    f"{self.base_url}/api/v4/system/ping", timeout=5
                )
                if response.status_code == 200:
                    print_success("Mattermost API is ready!")
                    break
            except Exception:
                pass
            if i % 10 == 0:
                print_info(f"Waiting for Mattermost... ({i}/{max_wait}s)")
            time.sleep(1)
        else:
            print_warning(
                "Mattermost API not ready, but continuing with config setup..."
            )

        # Try to set up admin user and get API token via Mattermost API
        api_token = self.setup_mattermost_via_api()

        # Create MCP configuration
        print_step("Setting up MCP configuration for lightweight mode...")
        try:
            config_path = "config/mcp-config.json"
            config = {}

            # First check if we should create from example
            if not os.path.exists(config_path):
                example_path = "config/mcp-config.json.example"
                if os.path.exists(example_path):
                    print_info("Creating MCP config from example...")
                    import shutil

                    shutil.copy(example_path, config_path)

            if os.path.exists(config_path):
                with open(config_path) as f:
                    config = json.load(f)

            # Set up Mattermost configuration
            mm_config = config.setdefault("mcpServers", {}).setdefault("mattermost", {})
            mm_config["command"] = "node"
            mm_config["args"] = ["../mcp-servers/mattermost-official/src/index.js"]

            env = mm_config.setdefault("env", {})
            env["MATTERMOST_URL"] = "http://localhost:8065"
            env["MATTERMOST_ENDPOINT"] = "http://localhost:8065/api/v4"
            env["MATTERMOST_TOKEN"] = (
                api_token if api_token else "placeholder-token-for-lightweight-mode"
            )
            env["MATTERMOST_TEAM"] = f"{self.project_name}-demo"

            mm_config["cwd"] = os.path.abspath("../mcp-servers/mattermost-official")

            with open(config_path, "w") as f:
                json.dump(config, f, indent=2)

            if api_token:
                print_success("MCP configuration set up with working API token")
                print_info(f"Mattermost Token: {api_token[:20]}...")

                # Log which servers are configured
                servers = list(config.get("mcpServers", {}).keys())
                if servers:
                    print_info(f"Configured MCP servers: {', '.join(servers)}")
            else:
                print_warning("MCP configuration set up with placeholder token")
                print_info("Note: API token generation failed - using placeholder")

            return True

        except Exception as e:
            print_error(f"Failed to set up lightweight mode configuration: {e}")
            return False

    def setup_mattermost_via_api(self):
        """Set up Mattermost admin user and team via API calls - exactly like the manual process that worked"""
        print_step("Setting up Mattermost admin user via API...")

        try:
            # Step 1: Create admin user (works on fresh install without auth)
            admin_data = {
                "email": "admin@demo.local",
                "username": "admin",
                "password": "AdminUser123!",
                "first_name": "Admin",
                "last_name": "User",
            }

            print_step("Creating admin user...")
            response = requests.post(
                f"{self.base_url}/api/v4/users", json=admin_data, timeout=10
            )

            if response.status_code in [200, 201]:
                user = response.json()
                print_success(f"Created admin user: {user.get('username')}")
            elif response.status_code == 400:
                print_info("Admin user already exists, continuing...")
            else:
                print_warning(
                    f"Unexpected response creating user: {response.status_code}"
                )

            # Step 2: Login to get session token (works whether user was just created or already existed)
            login_data = {"login_id": "admin@demo.local", "password": "AdminUser123!"}

            print_step("Logging in as admin...")
            login_response = requests.post(
                f"{self.base_url}/api/v4/users/login", json=login_data, timeout=10
            )

            if login_response.status_code == 200:
                session_token = login_response.headers.get("Token")
                if session_token:
                    print_success("Admin login successful")

                    # Step 3: Create API token using session token
                    token_data = {"description": "MCP Integration Token"}

                    headers = {"Authorization": f"Bearer {session_token}"}

                    print_step("Creating API token...")
                    token_response = requests.post(
                        f"{self.base_url}/api/v4/users/me/tokens",
                        json=token_data,
                        headers=headers,
                        timeout=10,
                    )

                    if token_response.status_code in [200, 201]:
                        token_info = token_response.json()
                        api_token = token_info.get("token")
                        print_success(f"Created API token: {api_token}")

                        # Step 4: Create team (optional, but good to have)
                        team_data = {
                            "name": f"{self.project_name}-demo",
                            "display_name": f"{self.project_name.upper()} Demo",
                            "type": "O",  # Open team
                        }

                        print_step("Creating team...")
                        team_response = requests.post(
                            f"{self.base_url}/api/v4/teams",
                            json=team_data,
                            headers=headers,
                            timeout=10,
                        )

                        if team_response.status_code in [200, 201]:
                            team = team_response.json()
                            print_success(f"Created team: {team.get('name')}")
                        elif team_response.status_code == 400:
                            print_info("Team already exists")
                        else:
                            print_warning(
                                f"Failed to create team: {team_response.status_code}"
                            )

                        return api_token
                    else:
                        print_warning(
                            f"Failed to create API token: {token_response.status_code}"
                        )
                        return None
                else:
                    print_warning("No session token received from login")
                    return None
            else:
                print_warning(f"Admin login failed: {login_response.status_code}")
                return None

        except Exception as e:
            print_warning(f"API setup failed: {e}")
            return None

    def setup(self):
        """Run complete setup"""
        print("🚀 Mattermost Fast Setup - Direct Database Approach")
        print("=" * 60)

        # Check if we're in lightweight mode
        is_lightweight = detect_lightweight_mode()
        if is_lightweight:
            print_info("Lightweight mode detected - using API-only setup")
            return self.setup_lightweight_mode()

        if not verify_required_files():
            return False

        if not self.connect_db():
            return False

        # Track what we've created for potential rollback
        created_items = {
            "user": False,
            "team": False,
            "channels": False,
            "token": False,
            "mcp_config": False,
        }

        try:
            if not self.verify_database_schema():
                return False

            if not self.create_admin_user():
                return False
            created_items["user"] = True

            if not self.create_team():
                return False
            created_items["team"] = True

            if not self.create_team_membership():
                return False

            channels = self.create_channels()
            if channels:
                created_items["channels"] = True

            if not self.create_channel_memberships(channels):
                return False

            if not self.create_api_token():
                return False
            created_items["token"] = True

            if not self.update_mcp_config():
                return False
            created_items["mcp_config"] = True

            print()
            print_success("🎉 Mattermost setup complete!")
            print()
            print("📋 Setup Summary:")
            print(f"- Admin User: admin@demo.local (ID: {self.admin_user_id})")
            print(f"- Team: {self.team_name} (ID: {self.team_id})")
            print(f"- Channels: {len(channels)} created")
            print(f"- API Token: {self.api_token}")
            print("- MCP Config: Updated")
            print()
            print("🔧 Next steps:")
            print("1. Run upload-discord-to-mattermost.py to upload messages")
            print("2. Test with: 'List channels in my Mattermost workspace'")

            return True

        except Exception as e:
            print_error(f"Setup failed: {e}")
            print_error("Attempting rollback...")
            self._rollback(created_items)
            return False
        finally:
            if self.conn:
                self.conn.close()

    def _rollback(self, created_items):
        """Rollback created items on failure"""
        print_warning("Rolling back partial setup...")

        try:
            if created_items["token"] and self.api_token:
                print_info("Removing API token...")
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM useraccesstokens WHERE token = %s",
                        (self.api_token,),
                    )
                    self.conn.commit()

            if created_items["channels"] and self.team_id:
                print_info("Removing channels...")
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM channels WHERE teamid = %s", (self.team_id,)
                    )
                    self.conn.commit()

            if created_items["team"] and self.team_id:
                print_info("Removing team...")
                with self.conn.cursor() as cursor:
                    cursor.execute("DELETE FROM teams WHERE id = %s", (self.team_id,))
                    self.conn.commit()

            if created_items["user"] and self.admin_user_id:
                print_info("Removing admin user...")
                with self.conn.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM users WHERE id = %s", (self.admin_user_id,)
                    )
                    self.conn.commit()

            print_warning("Rollback completed")
        except Exception as e:
            print_error(f"Rollback failed: {e}")
            print_error("Manual cleanup may be required")


def main():
    import sys

    project_name = sys.argv[1] if len(sys.argv) > 1 else "test"
    setup = MattermostSetup(project_name)
    success = setup.setup()
    exit(0 if success else 1)


if __name__ == "__main__":
    main()
