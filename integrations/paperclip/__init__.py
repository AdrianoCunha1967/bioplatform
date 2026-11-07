"""
integrations/paperclip/__init__.py
==================================
Pacote de integração e adaptadores para o Paperclip e agentes autônomos.
"""

from integrations.paperclip.mcp_adapter import PaperclipMcpAdapter, get_paperclip_adapter

__all__ = ["PaperclipMcpAdapter", "get_paperclip_adapter"]
