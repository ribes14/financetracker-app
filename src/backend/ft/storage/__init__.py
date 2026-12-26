"""Where the app keeps its data. The rest of the app only knows the operations in `base.Storage`."""
from .base import (HalfDone, NeedsConfirmation, NotReady, Refused, Request, Result, ReviewedImport, Storage,  # noqa: F401
                   StorageError, UndoIncomplete)
from .choice import NOTION, SQLITE, choose, remember

STILL_NOTION = ("This installation was already using Notion, so it goes on with it. New ones keep their data in their own database. "
                "Write STORAGE=notion in .env to stay with Notion.")


def open_storage(data_dir: str, lock) -> Storage:
    """The storage this installation uses. This is the only place that opens one; `choice.py` says which."""
    choice = choose(data_dir)
    if choice.name == NOTION:
        from .notion import NotionStorage
        store = NotionStorage.from_env(data_dir, lock)
        # without a token nothing can be asked to Notion anyway, and check_ready says so
        said = [t for t in ("" if choice.asked else STILL_NOTION, store.unknown_databases() if store.can_sync else "") if t]
        store.notice = " ".join(said) or None
        for text in said:
            print(f"WARNING: {text}", flush=True)
    elif choice.name == SQLITE:
        from .sqlite import SqliteStorage
        store = SqliteStorage(data_dir, lock)
    else:
        raise StorageError(f"STORAGE={choice.name} is not valid: use sqlite or notion.")
    remember(data_dir, choice.name)
    return store
