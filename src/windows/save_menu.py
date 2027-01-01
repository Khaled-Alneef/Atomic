"""The one menu every Save button opens: which list?

The owner, 1 January 2027: *"all save buttons in the app when pressed should
show 2 options: if it is readable make it show (Read List or Custom List
names) if it is watchable make it show (watch List or Custom Lists names)"*.

One implementation for the details page, Discover's banner, a collection's
page and a row of Saved's Custom tab, so they cannot come to offer different
things. A list the title is already in wears a tick, and picking it again
takes the title out - which is why a saved title's button no longer turns
into a red bin under the pointer: the press itself removes nothing now.

The Watch/Read half is the caller's (`toggle_main`), because each surface
already has its own save, its own undo and its own button to re-face. The
custom half is here.
"""

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QMenu, QWidgetAction

from helpers import custom_lists, logs
from helpers.widgets import ask_text, show_toast, show_undo_toast

NEW_LIST = "New List..."


def main_list_name(entry) -> str:
    return "Watch List" if custom_lists.side(entry) == "watch" else "Read List"


def is_listed(entry, in_main) -> bool:
    """Whether the title is saved anywhere at all - the button's face."""
    return bool(in_main) or bool(custom_lists.holding(entry))


def at_widget(widget) -> QPoint:
    """Just under a Qt button, on screen. Through the window's own geometry,
    never mapToGlobal: that answers in the other screen's scale on his two
    monitors (.claude/rules/ui.md)."""
    window = widget.window()
    spot = widget.mapTo(window, QPoint(0, widget.height() + 4))
    return window.geometry().topLeft() + spot


def at_page(page, body) -> QPoint:
    """The point a web page named, in the page's own coordinates."""
    window = page.window()
    here = page.mapTo(window, page.rect().topLeft())
    return window.geometry().topLeft() + here + QPoint(
        int(float(body.get("x") or 0)), int(float(body.get("y") or 0)))


def ask_name(parent, title, value="", besides=None):
    """A list's name, asked until it will do; "" when he backs out."""
    return ask_text(parent, title, value=value, placeholder="List name",
                    accept_text="Save" if value else "Create",
                    limit=custom_lists.NAME_MAX,
                    problem=lambda text: custom_lists.name_error(text, besides))


def open_menu(parent, entry, at, in_main, toggle_main, remove_from=None,
              after=None):
    """Ask where `entry` goes, and put it there.

    `toggle_main()` is the caller's own save or removal. `remove_from` is the
    list whose row was right-clicked: it adds Saved's red Remove for that list
    at the foot, as the Watch and Read rows have. `after()` runs once an undo
    has put a title back, for a button that has to follow it. Returns True
    when something was done."""
    from helpers import webview2_host
    from windows.web_pages import _menu_danger_button
    held = custom_lists.holding(entry)
    menu = QMenu(parent)
    # A popup takes the foreground as it shows, and the keyboard from the
    # page underneath with it (ui.md, "The notifications bell").
    menu.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    actions = {}

    def row(text, key, ticked):
        # An "&" in a name is a letter, not Qt's shortcut mark.
        act = menu.addAction(text.replace("&", "&&"))
        act.setCheckable(True)
        act.setChecked(ticked)
        actions[act] = key

    row(main_list_name(entry), "main", bool(in_main))
    lists = custom_lists.all_lists()
    if lists:
        menu.addSeparator()
    for item in lists:
        row(str(item.get("name") or ""), str(item["id"]), str(item["id"]) in held)
    menu.addSeparator()
    actions[menu.addAction(NEW_LIST)] = "new"
    removing = []
    if remove_from:
        menu.addSeparator()
        remove = _menu_danger_button("Remove from This List", menu)
        remove.clicked.connect(lambda: (removing.append(True), menu.close()))
        holder = QWidgetAction(menu)
        holder.setDefaultWidget(remove)
        menu.addAction(holder)
    # The menu is not activated, so its arrows and Escape come through this
    # window - which a web page's view may be holding the keyboard from.
    was = webview2_host.keyboard_holder()
    webview2_host.keyboard_to_qt(parent)
    try:
        chosen = menu.exec(at)
    finally:
        webview2_host.keyboard_back(was)
        menu.deleteLater()
    if removing:
        return _take_out(parent, entry, remove_from, after)
    key = actions.get(chosen)
    if not key:
        return False
    if key == "main":
        toggle_main()
        return True
    if key == "new":
        name = ask_name(parent, "New List")
        if not name:
            return False
        key = custom_lists.create(name)
        if not key:
            show_toast(parent, "Could Not Make That List")
            return False
    elif key in held:
        return _take_out(parent, entry, key, after)
    return _put_in(parent, entry, key)


def _names(entry, list_id):
    return (str(entry.get("title") or "that"),
            str((custom_lists.get(list_id) or {}).get("name") or "the list"))


def _put_in(parent, entry, list_id) -> bool:
    title, name = _names(entry, list_id)
    if not custom_lists.add(list_id, entry):
        show_toast(parent, "Could Not Save That")
        return False
    show_toast(parent, f"'{title}' Added to {name}")
    return True


def _take_out(parent, entry, list_id, after=None) -> bool:
    title, name = _names(entry, list_id)
    gone = custom_lists.remove(list_id, entry)
    if not gone:
        show_toast(parent, "Could Not Remove That")
        return False
    offer_back(parent, list_id, gone, f"Removed '{title}' From {name}", after)
    return True


def offer_back(parent, list_id, gone, said, after=None):
    """The undo offer after titles leave a custom list."""
    def undo():
        try:
            if custom_lists.put_back(list_id, gone):
                if after is not None:
                    after()
                return "Restored"
        except Exception:
            logs.exception("custom lists: could not put a title back")
        return "Could Not Restore That"

    show_undo_toast(parent, f"{said} - Click to Undo", undo)
