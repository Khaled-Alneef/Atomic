"""Comics page: the sites to read comics on, English and Arabic."""

from helpers import comic_sites
from windows.link_grid import LinkGridPage


class ComicsPage(LinkGridPage):
    DATA_FILE = comic_sites.FILE
    TITLE = "Comics"
    DEFAULT_ENTRIES = []
    TARGET_KIND = "site"

    def __init__(self, app):
        # Before the base reads the file: a first visit finds the built-in
        # sites there, never an empty list written over them.
        comic_sites.ensure()
        super().__init__(app)
