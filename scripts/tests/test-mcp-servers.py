#!/usr/bin/env python3
"""
Comprehensive MCP servers test for Plane and Mattermost.
Tests initialization, tool listing, and optionally tool execution.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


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


def load_config():
    """Load MCP configuration from config/mcp-config.json"""
    cfg_path = Path("config/mcp-config.json")
    if not cfg_path.exists():
        print_error("config/mcp-config.json not found")
        sys.exit(1)
    with cfg_path.open("r") as f:
        return json.load(f)


class MCPServerTester:
    """Test client for MCP servers using line-based JSON protocol"""

    def __init__(
        self,
        name: str,
        command: str,
        args: list[str],
        env: dict[str, str],
        cwd: str | None = None,
    ):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = self._build_env(env)
        self.cwd = cwd
        self.process = None
        self.request_id = 0
        self.tools = []

    def _build_env(self, env_overrides: dict[str, str]) -> dict[str, str]:
        """Build environment with overrides"""
        env = os.environ.copy()
        for k, v in (env_overrides or {}).items():
            env[str(k)] = str(v)
        return env

    async def start(self):
        """Start the MCP server process"""
        full_cmd = [self.command] + self.args
        print_info(f"Starting {self.name}: {' '.join(full_cmd)}")
        if self.cwd:
            print_info(f"Working directory: {self.cwd}")

        self.process = subprocess.Popen(
            full_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            env=self.env,
            text=True,
            bufsize=1,  # Line buffered
        )

        # Wait for startup
        time.sleep(1.0)

        if self.process.poll() is not None:
            stdout, stderr = self.process.communicate()
            raise RuntimeError(
                f"Server exited early (code {self.process.returncode}). Stderr: {stderr}"
            )

        print_success(f"{self.name} server started successfully")

    def _send_request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send MCP request and get response"""
        self.request_id += 1

        request = {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "method": method,
            "params": params or {},
        }

        message = json.dumps(request) + "\n"
        self.process.stdin.write(message)
        self.process.stdin.flush()

        # Read response with timeout
        start_time = time.time()
        while time.time() - start_time < 5.0:
            if self.process.poll() is not None:
                raise RuntimeError(f"Server died while waiting for {method} response")

            try:
                import select

                ready, _, _ = select.select([self.process.stdout], [], [], 0.1)
                if ready:
                    response_line = self.process.stdout.readline()
                    if response_line:
                        try:
                            return json.loads(response_line.strip())
                        except json.JSONDecodeError as e:
                            raise RuntimeError(
                                f"Invalid JSON response for {method}: {response_line!r}: {e}"
                            )
            except:
                time.sleep(0.1)

        raise RuntimeError(f"Timeout waiting for {method} response")

    def _send_notification(self, method: str, params: dict[str, Any] | None = None):
        """Send MCP notification (no response expected)"""
        notification = {"jsonrpc": "2.0", "method": method, "params": params or {}}

        message = json.dumps(notification) + "\n"
        self.process.stdin.write(message)
        self.process.stdin.flush()

    async def initialize(self):
        """Initialize MCP connection"""
        print_step(f"Initializing {self.name} MCP connection")

        response = self._send_request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "clientInfo": {"name": "mcp-server-tester", "version": "1.0.0"},
                "capabilities": {},
            },
        )

        if "error" in response:
            raise RuntimeError(f"Initialize failed: {response['error']}")

        result = response.get("result", {})
        capabilities = result.get("capabilities", {})

        print_success(
            f"{self.name} initialized with capabilities: {list(capabilities.keys())}"
        )

        # Send initialized notification
        self._send_notification("initialized")

        return capabilities

    async def list_tools(self):
        """List available tools"""
        print_step(f"Listing {self.name} tools")

        response = self._send_request("tools/list")

        if "error" in response:
            raise RuntimeError(f"Tools list failed: {response['error']}")

        result = response.get("result", {})
        tools = result.get("tools", [])
        self.tools = tools

        tool_names = [tool.get("name", "unnamed") for tool in tools]
        print_success(f"{self.name} has {len(tools)} tools: {', '.join(tool_names)}")

        return tools

    async def test_tool(self, tool_name: str, test_params: dict[str, Any]):
        """Test a specific tool"""
        print_step(f"Testing {self.name} tool: {tool_name}")

        response = self._send_request(
            "tools/call", {"name": tool_name, "arguments": test_params}
        )

        if "error" in response:
            print_warning(f"Tool {tool_name} failed: {response['error']}")
            return False

        result = response.get("result", {})
        content = result.get("content", [])

        print_success(f"Tool {tool_name} executed successfully")
        if content:
            print_info(f"Response: {len(content)} content items")

        return True

    async def close(self):
        """Close the MCP connection"""
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


async def test_plane_server(config: dict[str, Any]) -> bool:
    """Test Plane MCP server"""
    plane_config = config["mcpServers"]["plane"]

    tester = MCPServerTester(
        name="Plane",
        command=plane_config["command"],
        args=plane_config["args"],
        env=plane_config["env"],
        cwd=plane_config.get("cwd"),
    )

    try:
        await tester.start()
        await tester.initialize()
        tools = await tester.list_tools()

        # Test a simple tool if available
        if tools:
            # Try to get user info (should be safe)
            user_tools = [t for t in tools if "user" in t.get("name", "").lower()]
            if user_tools:
                tool_name = user_tools[0]["name"]
                try:
                    await tester.test_tool(tool_name, {})
                except Exception as e:
                    print_warning(f"Tool test failed (expected): {e}")

        print_success("Plane MCP server test completed successfully")
        return True

    except Exception as e:
        print_error(f"Plane MCP server test failed: {e}")
        return False
    finally:
        await tester.close()


async def test_mattermost_server(config: dict[str, Any]) -> bool:
    """Test Mattermost MCP server"""
    mattermost_config = config["mcpServers"]["mattermost"]

    tester = MCPServerTester(
        name="Mattermost",
        command=mattermost_config["command"],
        args=mattermost_config["args"],
        env=mattermost_config["env"],
        cwd=mattermost_config.get("cwd"),
    )

    try:
        await tester.start()
        await tester.initialize()
        tools = await tester.list_tools()

        # Test channels tool if available
        if tools:
            channels_tools = [
                t for t in tools if "channel" in t.get("name", "").lower()
            ]
            if channels_tools:
                tool_name = channels_tools[0]["name"]
                try:
                    await tester.test_tool(tool_name, {})
                except Exception as e:
                    print_warning(f"Tool test failed (expected): {e}")

        print_success("Mattermost MCP server test completed successfully")
        return True

    except Exception as e:
        print_error(f"Mattermost MCP server test failed: {e}")
        return False
    finally:
        await tester.close()


def main():
    """Main test function"""
    print("🧪 MCP Servers Test (Plane & Mattermost)")
    print("=" * 50)

    # Load config
    config = load_config()
    servers = config.get("mcpServers", {})

    if "plane" not in servers:
        print_error("Plane server not found in config")
        sys.exit(1)

    if "mattermost" not in servers:
        print_error("Mattermost server not found in config")
        sys.exit(1)

    # Run tests synchronously to avoid conflicts
    plane_result = False
    mattermost_result = False

    try:
        import asyncio

        # Test Plane
        print("\n" + "=" * 20 + " PLANE TEST " + "=" * 20)
        plane_result = asyncio.run(test_plane_server(config))

        # Test Mattermost
        print("\n" + "=" * 18 + " MATTERMOST TEST " + "=" * 18)
        mattermost_result = asyncio.run(test_mattermost_server(config))

    except Exception as e:
        print_error(f"Test execution failed: {e}")

    # Results summary
    print("\n" + "=" * 20 + " RESULTS " + "=" * 20)
    print(f"Plane MCP Server:      {'✅ PASS' if plane_result else '❌ FAIL'}")
    print(f"Mattermost MCP Server: {'✅ PASS' if mattermost_result else '❌ FAIL'}")

    if plane_result and mattermost_result:
        print()
        print_success("🎉 All MCP servers are working correctly!")
        print()
        print("🔧 Ready to use with MCP clients:")
        print("  • Claude Desktop")
        print("  • Cursor")
        print("  • Other MCP-compatible tools")
        print()
        print("💡 Config file: config/mcp-config.json")
    else:
        print()
        print_error("Some MCP servers failed tests")
        sys.exit(1)


if __name__ == "__main__":
    main()
