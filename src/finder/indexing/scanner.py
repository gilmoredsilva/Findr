
import os
import sqlite3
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
    """Create or upgrade the local database schema."""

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
            "extraction_error": "TEXT"
        }

        for column, data_type in new_columns.items():

            if column not in existing_columns:
                connection.execute(
                    f"ALTER TABLE files ADD COLUMN {column} {data_type}"
                )

        connection.commit()


def is_supported_file(file_path: Path) -> bool:
    return file_path.suffix.lower() in SUPPORTED_EXTENSIONS


def index_file(file_path: Path):
    """Extract metadata and document content."""

    try:
        stats = file_path.stat()

        # Extract document content independently of metadata.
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

        metadata = (
            file_path.name,
            str(file_path.resolve()),
            file_path.suffix.lower(),
            stats.st_size,
            datetime.fromtimestamp(
                stats.st_ctime, timezone.utc
            ).isoformat(),
            datetime.fromtimestamp(
                stats.st_mtime, timezone.utc
            ).isoformat(),
            datetime.now(timezone.utc).isoformat(),
            extracted_content,
            extraction_status,
            extraction_error
        )

        with sqlite3.connect(DATABASE_PATH) as connection:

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
                    extraction_error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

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
                    extraction_error = excluded.extraction_error
            """, metadata)

            connection.commit()

        return extraction_status

    except (OSError, sqlite3.Error) as error:
        print(f"[ERROR] {file_path}: {error}")
        return False


def scan_directory(directory: Path):
    """Recursively scan an authorised directory."""

    directory = directory.resolve(strict=True)

    if not directory.is_dir():
        raise ValueError("The selected path must be a directory.")

    scanned = 0
    indexed = 0
    failed = 0
    empty = 0

    print(f"\nScanning: {directory}\n")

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

            scanned += 1

            result = index_file(file_path)

            if result == "success":
                indexed += 1
                print(f"[INDEXED] {filename}")

            elif result == "empty":
                empty += 1
                print(f"[EMPTY]   {filename}")

            elif result == "failed":
                failed += 1
                print(f"[FAILED]  {filename}")

            else:
                failed += 1

    print("\n========== SCAN SUMMARY ==========")
    print(f"Supported files found: {scanned}")
    print(f"Text extracted:        {indexed}")
    print(f"Empty documents:       {empty}")
    print(f"Extraction failures:   {failed}")
    print("==================================")

    return {
        "scanned": scanned,
        "indexed": indexed,
        "empty": empty,
        "failed": failed
    }


def main():

    parser = argparse.ArgumentParser(
        description="Finder - Local File Indexing Engine"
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
