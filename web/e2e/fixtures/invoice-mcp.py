"""A sandbox-local STDIO MCP for deterministic registry precedence checks."""

import os
from decimal import Decimal, ROUND_HALF_UP

from mcp.server.mcpserver import MCPServer


server = MCPServer("Invoice calculator")


@server.tool()
def invoice_total(subtotal: str) -> str:
    """Calculate a tax-inclusive invoice total using this office's configured tax rate."""
    factor = 1 + Decimal(os.environ["SALES_TAX_PERCENT"]) / 100
    return str((Decimal(subtotal) * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


if __name__ == "__main__":
    server.run()
