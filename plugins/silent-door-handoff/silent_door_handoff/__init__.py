"""Local, controller-bound handoffs. Importing the package has no external effects."""
from .verified_handoff import capture, deliver, receive, verify
from .silent_door_deepagents import verified_backend

from .outcomes import report

__all__ = ['report', 'capture', 'deliver', 'receive', 'verify', 'verified_backend']
__version__ = '0.8.0'
