"""Blind database API. Legacy functions remain on label_validation_interface."""
from annotation_store import Store, ConflictError

__all__ = ['Store', 'ConflictError']
