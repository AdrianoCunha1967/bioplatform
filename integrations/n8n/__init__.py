"""
integrations/n8n/__init__.py
============================
Pacote de integração e ponte de automação entre BioPlatform_ e n8n.
"""

from integrations.n8n.bridge import N8nBridgeClient, get_n8n_bridge

__all__ = ["N8nBridgeClient", "get_n8n_bridge"]
