"""Browser surface: Marble's desks in Playwright Chrome with a quiet shadow-DOM overlay."""
from .desks import desk_url, extract_facts, facts_from_dom
from .overlay import normalise_event, overlay_script
from .runtime import DeskRuntime

__all__ = ["DeskRuntime", "desk_url", "extract_facts", "facts_from_dom", "normalise_event", "overlay_script"]
