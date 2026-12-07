
import os
import sqlite3
import hashlib
import argparse

from pathlib import Path
from datetime import datetime, timezone

from finder.extraction.document_extractor import extract_text


SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".pptx",
    ".txt"
}

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATABASE_PATH = PROJECT_ROOT / "local_data" / "finder.db"


def initialise_database():
    """Create or upgrade Finder's database."""

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DATABASE_PATH) as connection:

        connection.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL UNIQUE,
                extension TEXT,
                file_size INTEGER,
                created_at TEXT,
                modified_at TEXT,
                indexed_at TEXT
            )
        """)

        existing_columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(files)"
            ).fetchall()
        }

        new_columns = {
            "extracted_text": "TEXT",
            "extraction_status": "TEXT",
            "extraction_error": "TEXT",
            "modified_ns": "INTEGER",
            "content_hash": "TEXT"
        }

        for column, data_type in new_columns.items():

            if column not in existing_columns:
                connection.execute(
                    f"ALTER TABLE files ADD COLUMN {column} {data_type}"
                )

        # Keep the full-text index available.
        connection.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS file_search
            USING fts5(
                filename,
                extracted_text,
                file_path UNINDEXED,
                file_id UNINDEXED,
                tokenize='porter unicode61'
            )
        """)

        connection.commit()


def calculate_hash(file_path: Path) -> str:
    """Calculate a SHA-256 hash without loading the whole file into RAM."""

    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:

        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def index_file(file_path: Path, connection):
    """Index a new or modified file."""

    try:
        stats = file_path.stat()

        file_path_string = str(file_path.resolve())

        existing = connection.execute("""
            SELECT id, file_size, modified_ns, content_hash
            FROM files
            WHERE file_path = ?
        """, (file_path_string,)).fetchone()

        modified_at = datetime.fromtimestamp(
            stats.st_mtime, timezone.utc
        ).isoformat()

        created_at = datetime.fromtimestamp(
            stats.st_ctime, timezone.utc
        ).isoformat()

        # Fast path: file metadata has not changed.
        if existing is not None:

            if (
                existing[1] == stats.st_size
                and existing[2] == stats.st_mtime_ns
            ):
                return "skipped"

        # Metadata changed or file is new.
        current_hash = calculate_hash(file_path)

        # File metadata changed, but content is identical.
        if existing is not None and existing[3] == current_hash:

            connection.execute("""
                UPDATE files
                SET file_size = ?,
                    modified_at = ?,
                    modified_ns = ?
                WHERE id = ?
            """, (
                stats.st_size,
                modified_at,
                stats.st_mtime_ns,
                existing[0]
            ))

            connection.commit()

            return "metadata_updated"

        # Actual content changed or this is a new file.
        try:
            extracted_content = extract_text(file_path)

            extraction_status = (
                "success" if extracted_content else "empty"
            )

            extraction_error = None

        except Exception as error:

            extracted_content = None
            extraction_status = "failed"
            extraction_error = str(error)[:1000]

        # Preserve the previous indexed content if extraction fails.
        # A subsequent scan can retry the extraction.
        if extraction_status == "failed":
            connection.rollback()
            return "failed"

        indexed_at = datetime.now(timezone.utc).isoformat()

        metadata = (
            file_path.name,
            file_path_string,
            file_path.suffix.lower(),
            stats.st_size,
            created_at,
            modified_at,
            indexed_at,
            extracted_content,
            extraction_status,
            extraction_error,
            stats.st_mtime_ns,
            current_hash
        )

        connection.execute("""
            INSERT INTO files (
                filename,
                file_path,
                extension,
                file_size,
                created_at,
                modified_at,
                indexed_at,
                extracted_text,
                extraction_status,
                extraction_error,
                modified_ns,
                content_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(file_path)
            DO UPDATE SET
                filename = excluded.filename,
                extension = excluded.extension,
                file_size = excluded.file_size,
                created_at = excluded.created_at,
                modified_at = excluded.modified_at,
                indexed_at = excluded.indexed_at,
                extracted_text = excluded.extracted_text,
                extraction_status = excluded.extraction_status,
                extraction_error = excluded.extraction_error,
                modified_ns = excluded.modified_ns,
                content_hash = excluded.content_hash
        """, metadata)

        file_id = connection.execute(
            "SELECT id FROM files WHERE file_path = ?",
            (file_path_string,)
        ).fetchone()[0]

        # Synchronise the FTS index in the same transaction.
        connection.execute(
            "DELETE FROM file_search WHERE file_id = ?",
            (str(file_id),)
        )

        if extracted_content:
            connection.execute("""
                INSERT INTO file_search (
                    filename,
                    extracted_text,
                    file_path,
                    file_id
                )
                VALUES (?, ?, ?, ?)
            """, (
                file_path.name,
                extracted_content,
                file_path_string,
                str(file_id)
            ))

        connection.commit()

        if existing is None:
            return "indexed"

        return "updated"

    except (OSError, sqlite3.Error) as error:
        connection.rollback()
        print(f"[ERROR] {file_path}: {error}")
        return "failed"


def scan_directory(directory: Path):
    """Incrementally scan an authorised directory."""

    directory = directory.resolve(strict=True)

    if not directory.is_dir():
        raise ValueError("The selected path must be a directory.")

    stats = {
        "discovered": 0,
        "indexed": 0,
        "updated": 0,
        "metadata_updated": 0,
        "skipped": 0,
        "failed": 0
    }

    print(f"\nScanning: {directory}\n")

    with sqlite3.connect(DATABASE_PATH) as connection:

        for root, dirs, files in os.walk(
            directory,
            followlinks=False,
            onerror=lambda error: print(f"[ERROR] {error}")
        ):

            dirs[:] = [
                name for name in dirs
                if not (Path(root) / name).is_symlink()
            ]

            for filename in files:

                file_path = Path(root) / filename

                if file_path.is_symlink():
                    continue

                if not is_supported_file(file_path):
                    continue

                stats["discovered"] += 1

                result = index_file(file_path, connection)

                stats[result] += 1

                if result == "indexed":
                    print(f"[NEW]      {filename}")

                elif result == "updated":
                    print(f"[UPDATED]  {filename}")

                elif result == "metadata_updated":
                    print(f"[METADATA] {filename}")

                elif result == "skipped":
                    pass

                else:
                    print(f"[FAILED]   {filename}")

    print("\n========== SCAN SUMMARY ==========")

    for key, value in stats.items():
        print(f"{key.replace('_', ' ').title():20}: {value}")

    print("==================================")

    return stats


def is_supported_file(file_path: Path) -> bool:
    return file_path.suffix.lower() in SUPPORTED_EXTENSIONS


def main():

    parser = argparse.ArgumentParser(
        description="Finder - Incremental File Indexer"
    )

    parser.add_argument(
        "directory",
        help="Directory authorised for indexing"
    )

    args = parser.parse_args()

    initialise_database()

    try:
        scan_directory(Path(args.directory))

    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
