"""
integrations.communications
===========================
Hub de comunicação, despacho de eventos e notificações da BioPlatform_.
"""

from .notifier import EventDispatcher, PlatformEvent

__all__ = ["EventDispatcher", "PlatformEvent"]
