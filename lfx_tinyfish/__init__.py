"""lfx-tinyfish: TinyFish web agent, search and smart reader for Langflow.

Langflow's loader discovers ``extension.json`` next to this file and shows the
bundle in the component palette as "TinyFish".
"""

from lfx_tinyfish.components.tinyfish import *  # noqa: F403
from lfx_tinyfish.components.tinyfish import __all__ as _components

__version__ = "0.1.0"
__all__ = list(_components)
