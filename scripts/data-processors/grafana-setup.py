#!/usr/bin/env python3
"""
Grafana API Key Auto-Generator for MCP Configuration
Auto-generates Grafana API keys and updates MCP config.
"""

import json
import os
import sys
import time
import uuid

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

class GrafanaAPIKeyGenerator:
    """Generate Grafana service account token and update MCP configuration (Grafana v12+)."""
    
    def __init__(self, grafana_url: str = "http://localhost:3000", admin_user: str = "admin", admin_password: str = "admin"):
        """Initialize the Grafana API key generator
        
        Args:
            grafana_url: Base URL of Grafana instance
            admin_user: Admin username  
            admin_password: Admin password
        """
        self.grafana_url = grafana_url.rstrip("/")
        self.admin_user = admin_user
        self.admin_password = admin_password
        self.session = requests.Session()
        self.api_key = None
        
    def wait_for_grafana(self, max_retries: int = 30, retry_interval: int = 2) -> bool:
        """Wait for Grafana to be ready"""
        print_step(f"Waiting for Grafana at {self.grafana_url}...")
        
        for attempt in range(max_retries):
            try:
                response = self.session.get(f"{self.grafana_url}/api/health", timeout=5)
                if response.status_code == 200:
                    health_data = response.json()
                    if health_data.get("database") == "ok":
                        print_success("Grafana is ready!")
                        return True
            except Exception as e:
                print_info(f"Attempt {attempt + 1}/{max_retries}: Grafana not ready yet... ({e})")
                
            time.sleep(retry_interval)
        
        print_error("Grafana failed to become ready within timeout")
        return False
    
    def authenticate(self) -> bool:
        """Authenticate with Grafana using admin credentials"""
        try:
            # First, try to get a session cookie by logging in
            login_data = {
                "user": self.admin_user,
                "password": self.admin_password,
                "email": ""
            }
            
            response = self.session.post(
                f"{self.grafana_url}/login",
                data=login_data,
                allow_redirects=False
            )
            
            if response.status_code in [200, 302]:
                print_success("Successfully authenticated with Grafana")
                return True
            else:
                print_error(f"Failed to authenticate: {response.status_code}")
                return False
                
        except Exception as e:
            print_error(f"Authentication failed: {e}")
            return False
    
    def create_service_account_token(self) -> str | None:
        """Create or locate a service account and return a token (Grafana v12+)."""
        try:
            sa_name = f"mcp-loki"
            # Try create service account (Admin role to allow datasource listing)
            sa_payload = {"name": sa_name, "role": "Admin"}
            sa_resp = self.session.post(
                f"{self.grafana_url}/api/serviceaccounts",
                json=sa_payload,
                headers={"Content-Type": "application/json"},
                auth=(self.admin_user, self.admin_password),
                timeout=10,
            )
            sa_id = None
            if sa_resp.status_code in (200, 201):
                sa_id = sa_resp.json().get("id")
            else:
                # Try to find existing service account by listing
                list_resp = self.session.get(
                    f"{self.grafana_url}/api/serviceaccounts?perpage=500",
                    auth=(self.admin_user, self.admin_password),
                    timeout=10,
                )
                if list_resp.status_code == 200:
                    data = list_resp.json()
                    # API shape varies: check both top-level list and serviceAccounts key
                    if isinstance(data, list):
                        for item in data:
                            if item.get("name") == sa_name:
                                sa_id = item.get("id")
                                break
                    elif isinstance(data, dict) and isinstance(data.get("serviceAccounts"), list):
                        for item in data["serviceAccounts"]:
                            if item.get("name") == sa_name:
                                sa_id = item.get("id")
                                break
            if not sa_id:
                print_error("Failed to create or locate Grafana service account")
                if sa_resp is not None:
                    print_error(f"Service account create status: {sa_resp.status_code} {sa_resp.text}")
                return None

            # Create token for the service account
            token_name = f"mcp-loki-token-{uuid.uuid4().hex[:6]}"
            token_payload = {"name": token_name}
            token_resp = self.session.post(
                f"{self.grafana_url}/api/serviceaccounts/{sa_id}/tokens",
                json=token_payload,
                headers={"Content-Type": "application/json"},
                auth=(self.admin_user, self.admin_password),
                timeout=10,
            )
            if token_resp.status_code in (200, 201):
                result = token_resp.json()
                token = result.get("key") or result.get("token")
                if token:
                    print_success(f"Created token for service account: {sa_name}")
                    print_info(f"Token: {token[:20]}...")
                    self.api_key = token
                    return token
            print_error(f"Failed to create service account token: {token_resp.status_code}")
            if token_resp.content:
                print_error(f"Response: {token_resp.text}")
            return None
        except Exception as e:
            print_error(f"Service account token creation failed: {e}")
            return None
    
    def update_mcp_config(self, api_key: str) -> bool:
        """Update the MCP config file with the generated API key"""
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
                    print_warning("MCP config example not found, creating new config")
                    # Create minimal config structure
                    config = {"mcpServers": {}}
                    with open(config_path, 'w') as f:
                        json.dump(config, f, indent=2)
            
            # Read existing config
            with open(config_path) as f:
                config = json.load(f)
            
            # Ensure mcpServers section exists
            if "mcpServers" not in config:
                config["mcpServers"] = {}
            
            # Add or update Grafana Loki server configuration
            if "grafana-loki" not in config["mcpServers"]:
                config["mcpServers"]["grafana-loki"] = {
                    "command": "uvx",
                    "args": [
                        "grafana-loki-mcp",
                        "-u",
                        "GRAFANA_URL",
                        "-k", 
                        "GRAFANA_API_KEY"
                    ],
                    "env": {}
                }
            
            # Update environment variables
            loki_env = config["mcpServers"]["grafana-loki"].setdefault("env", {})
            loki_env["GRAFANA_URL"] = self.grafana_url
            loki_env["GRAFANA_API_KEY"] = api_key
            
            # Write updated config
            with open(config_path, 'w') as f:
                json.dump(config, f, indent=2)
                
            print_success(f"MCP config updated: {config_path}")
            print_info(f"Grafana URL: {self.grafana_url}")
            print_info(f"API Key: {api_key[:20]}...")
            
            # Also append to mcp-config.txt (following Plane/Mattermost pattern)
            self._append_to_mcp_config_txt(api_key)
            
            # Log which servers are configured
            servers = list(config.get("mcpServers", {}).keys())
            if servers:
                print_info(f"Configured MCP servers: {', '.join(servers)}")
            
            return True
            
        except Exception as e:
            print_error(f"Failed to update MCP config: {e}")
            return False
    
    def _append_to_mcp_config_txt(self, api_key: str) -> bool:
        """Append Grafana config to mcp-config.txt file (following Plane/Mattermost pattern)"""
        try:
            config_txt_path = "/config/mcp-config.txt"
            
            # Check if we can write to the config directory
            if os.path.exists("/config"):
                print_step("Adding Grafana configuration to MCP config...")
                
                # Append Grafana config to the file (same pattern as Plane/Mattermost)
                with open(config_txt_path, 'a') as f:
                    f.write(f"export GRAFANA_URL={self.grafana_url}\n")
                    f.write(f"export GRAFANA_API_KEY={api_key}\n")
                
                print_success("Grafana config added to MCP config")
                print_info(f"Grafana URL: {self.grafana_url}")
                print_info(f"Grafana API Key: {api_key[:20]}...")
                
                return True
            else:
                print_warning("/config directory not found - skipping mcp-config.txt update")
                return True  # Not a failure, just not available
                
        except Exception as e:
            print_warning(f"Failed to update mcp-config.txt: {e}")
            return True  # Don't fail the whole setup for this
    
    def setup_grafana_api_key(self) -> bool:
        """Complete setup process: wait, authenticate, create key, update config"""
        print_step("Starting Grafana API key setup...")
        
        # Wait for Grafana to be ready
        if not self.wait_for_grafana():
            return False
        
        # Authenticate with admin credentials
        if not self.authenticate():
            return False
        
        # Create token (Grafana v12 service account)
        api_key = self.create_service_account_token()
        if not api_key:
            return False
        
        # Update MCP configuration
        if not self.update_mcp_config(api_key):
            return False
        
        print_success("Grafana API key setup completed successfully!")
        return True


def main():
    """Main function"""
    print("🔧 Grafana API Key Generator for MCP")
    print("=" * 40)
    
    # Get configuration from environment or use defaults
    grafana_url = os.environ.get("GRAFANA_URL", "http://localhost:3000")
    admin_user = os.environ.get("GRAFANA_ADMIN_USER", "admin")
    admin_password = os.environ.get("GRAFANA_ADMIN_PASSWORD", "admin")
    
    # For Docker networking, try both localhost and service name
    grafana_urls_to_try = [
        grafana_url,
        "http://grafana:3000",  # Docker service name
        "http://localhost:3333",  # External port mapping
    ]
    
    success = False
    for url in grafana_urls_to_try:
        print_info(f"Trying Grafana URL: {url}")
        generator = GrafanaAPIKeyGenerator(url, admin_user, admin_password)
        if generator.setup_grafana_api_key():
            success = True
            break
        print_warning(f"Failed with URL: {url}")
    
    if success:
        print()
        print_success("🎉 Grafana API key configured successfully!")
        print()
        print("✅ Ready for MCP usage:")
        print("  • Grafana Loki queries")
        print("  • Log aggregation and analysis")  
        print("  • Compatible with all MCP clients")
        print()
        print("💡 Config file: config/mcp-config.json")
    else:
        print()
        print_error("Failed to set up Grafana API key with any URL")
        print_error("Please check that:")
        print("  • Grafana is running and accessible")
        print("  • Admin credentials are correct")
        print("  • Network connectivity is working")
        sys.exit(1)


if __name__ == "__main__":
    main()
