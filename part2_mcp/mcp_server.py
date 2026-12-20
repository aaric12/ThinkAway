from mcp_server.server import mcp,settings

if __name__=="__main__":
    mcp.run(transport=settings.MCP_TRANSPORT)
