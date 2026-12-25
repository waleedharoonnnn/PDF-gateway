"""Text extractors. Each one reads a page on its own, because extractors disagree."""

from scanner.extract.common import PageGeometry, failed

__all__ = ["PageGeometry", "failed"]
