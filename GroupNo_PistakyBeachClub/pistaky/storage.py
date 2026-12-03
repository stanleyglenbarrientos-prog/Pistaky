"""File processing: saving and loading records.

* Data lives in JSON files inside the ``data/`` folder.
* A missing file is created automatically.
* A corrupt file is renamed to ``*.corrupt-<time>`` and replaced by an empty
  file, so the program keeps running instead of crashing.
* Reports can be exported to CSV.
"""

import csv
import json
import os
import sqlite3
import time
from abc import ABC, abstractmethod

from .exceptions import DataFileError


class Repository(ABC):
    """Abstract storage: the managers only know ``load`` and ``save``."""

    @abstractmethod
    def load(self):
        """Return a list of dictionaries."""

    @abstractmethod
    def save(self, rows):
        """Write a list of dictionaries."""


class JsonRepository(Repository):
    """Stores a list of records in one JSON file."""

    def __init__(self, path):
        self.__path = path
        self.warnings = []

    @property
    def path(self):
        return self.__path

    def load(self):
        """Read the file. Create it if absent; set aside a corrupt one."""
        try:
            with open(self.__path, "r", encoding="utf-8") as handle:
                rows = json.load(handle)
            if not isinstance(rows, list):
                raise ValueError("top level must be a list")
        except FileNotFoundError:
            self.save([])
            return []
        except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
            self.__quarantine()
            return []
        except OSError as error:
            raise DataFileError(f"Cannot read {self.__path}: {error}") from error
        else:
            return rows

    def save(self, rows):
        """Write atomically: temp file first, then replace the real file."""
        temp_path = self.__path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.__path) or ".", exist_ok=True)
            with open(temp_path, "w", encoding="utf-8") as handle:
                json.dump(rows, handle, indent=2, ensure_ascii=False)
            os.replace(temp_path, self.__path)
        except OSError as error:
            raise DataFileError(f"Cannot write {self.__path}: {error}") from error
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def __quarantine(self):
        backup = f"{self.__path}.corrupt-{int(time.time())}"
        try:
            os.replace(self.__path, backup)
            self.warnings.append(f"{os.path.basename(self.__path)} was corrupt; "
                                 f"saved as {os.path.basename(backup)} and reset.")
            self.save([])
        except OSError as error:
            raise DataFileError(f"Cannot repair {self.__path}: {error}") from error


class SqliteRepository(Repository):
    """Stores one collection (menu, orders...) in a shared SQLite database.

    Same two methods as ``JsonRepository`` so the managers do not change.
    SQLite is part of Python, survives power cuts (transactions + WAL) and can
    be backed up while the website is running. The first time a collection is
    opened, any old ``<name>.json`` file in the same folder is imported once.
    """

    def __init__(self, db_path, collection):
        self.__path = db_path
        self.__collection = collection
        self.warnings = []

    @property
    def path(self):
        return self.__path

    def __connect(self):
        os.makedirs(os.path.dirname(self.__path) or ".", exist_ok=True)
        conn = sqlite3.connect(self.__path, timeout=15)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("CREATE TABLE IF NOT EXISTS records (collection TEXT NOT NULL, "
                     "position INTEGER NOT NULL, data TEXT NOT NULL, "
                     "PRIMARY KEY (collection, position))")
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        return conn

    def load(self):
        try:
            conn = self.__connect()
            try:
                rows = [json.loads(r[0]) for r in conn.execute(
                    "SELECT data FROM records WHERE collection=? ORDER BY position",
                    (self.__collection,))]
                key = f"imported:{self.__collection}"
                done = conn.execute("SELECT 1 FROM meta WHERE key=?", (key,)).fetchone()
            finally:
                conn.close()
        except (sqlite3.Error, json.JSONDecodeError) as error:
            raise DataFileError(f"Cannot read {self.__path}: {error}") from error
        if not done:
            legacy = os.path.join(os.path.dirname(self.__path), self.__collection + ".json")
            if not rows and os.path.exists(legacy):
                legacy_repo = JsonRepository(legacy)
                rows = legacy_repo.load()
                self.warnings.extend(legacy_repo.warnings)
            self.save(rows)               # also records the import marker
        return rows

    def save(self, rows):
        """Replace the whole collection in ONE transaction (all or nothing)."""
        try:
            conn = self.__connect()
            try:
                with conn:
                    conn.execute("DELETE FROM records WHERE collection=?", (self.__collection,))
                    conn.executemany(
                        "INSERT INTO records (collection, position, data) VALUES (?,?,?)",
                        [(self.__collection, i, json.dumps(row, ensure_ascii=False))
                         for i, row in enumerate(rows)])
                    conn.execute("INSERT OR REPLACE INTO meta VALUES (?, '1')",
                                 (f"imported:{self.__collection}",))
            finally:
                conn.close()
        except sqlite3.Error as error:
            raise DataFileError(f"Cannot write {self.__path}: {error}") from error


def make_repository(data_dir, filename, storage="json"):
    """Pick the storage backend: 'json' (one file each) or 'sqlite'."""
    if storage == "sqlite":
        return SqliteRepository(os.path.join(data_dir, "pistaky.db"), os.path.splitext(filename)[0])
    return JsonRepository(os.path.join(data_dir, filename))


def backup_database(data_dir, backups_dir=None):
    """Copy the live SQLite database to a timestamped file (safe while running)."""
    source = os.path.join(data_dir, "pistaky.db")
    if not os.path.exists(source):
        raise DataFileError("No SQLite database found yet to back up.")
    backups_dir = backups_dir or os.path.join(data_dir, "backups")
    os.makedirs(backups_dir, exist_ok=True)
    target = os.path.join(backups_dir, time.strftime("pistaky-%Y%m%d-%H%M%S.db"))
    try:
        src, dst = sqlite3.connect(source), sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    except sqlite3.Error as error:
        raise DataFileError(f"Backup failed: {error}") from error
    return target


def export_csv(path, fieldnames, rows):
    """Write dictionaries to a CSV file and return the path."""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    except OSError as error:
        raise DataFileError(f"Cannot write {path}: {error}") from error
    return path
