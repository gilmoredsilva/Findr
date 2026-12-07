
import re
import sqlite3

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATABASE_PATH = PROJECT_ROOT / "local_data" / "finder.db"


def initialise_search_index():
    """Create the FTS5 full-text search index."""

    with sqlite3.connect(DATABASE_PATH) as connection:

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


def rebuild_search_index():
    """Populate the search index from the main files table."""

    initialise_search_index()

    with sqlite3.connect(DATABASE_PATH) as connection:

        connection.execute("DELETE FROM file_search")

        connection.execute("""
            INSERT INTO file_search (
                filename,
                extracted_text,
                file_path,
                file_id
            )
            SELECT
                filename,
                extracted_text,
                file_path,
                id
            FROM files
            WHERE extracted_text IS NOT NULL
              AND TRIM(extracted_text) != ''
        """)

        connection.commit()

        count = connection.execute(
            "SELECT COUNT(*) FROM file_search"
        ).fetchone()[0]

    print(f"Search index rebuilt successfully: {count} documents indexed.")


def process_query(query: str) -> str:
    """Convert user input into a safe FTS5 search expression."""

    terms = re.findall(r"\w+", query.lower())

    if not terms:
        return ""

    # Quote each token so FTS operators in user input
    # cannot become executable search syntax.
    return " OR ".join(f'"{term}"' for term in terms)


def search_files(query: str, limit: int = 10):
    """Search indexed files and return ranked results."""

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Limit must be a positive integer.")

    search_query = process_query(query)

    if not search_query:
        return []

    with sqlite3.connect(DATABASE_PATH) as connection:

        connection.row_factory = sqlite3.Row

        results = connection.execute("""
            SELECT
                file_search.file_id,
                file_search.filename,
                file_search.file_path,
                files.extension,
                files.file_size,
                snippet(
                    file_search,
                    1,
                    '[',
                    ']',
                    ' ... ',
                    20
                ) AS preview,
                bm25(file_search, 5.0, 1.0) AS relevance
            FROM file_search

            JOIN files
                ON files.id = CAST(file_search.file_id AS INTEGER)

            WHERE file_search MATCH ?

            ORDER BY relevance ASC

            LIMIT ?
        """, (search_query, limit)).fetchall()

    return [dict(result) for result in results]


def display_results(results):

    if not results:
        print("\nNo matching files found.")
        return

    print(f"\nFound {len(results)} matching files:\n")

    for rank, result in enumerate(results, start=1):

        print(f"========== RESULT {rank} ==========")
        print(f"Filename: {result['filename']}")
        print(f"Type: {result['extension']}")
        print(f"Location: {result['file_path']}")
        print(f"Relevance score: {-result['relevance']:.4f}")
        print(f"Preview: {result['preview']}")
        print()


if __name__ == "__main__":

    import argparse

    parser = argparse.ArgumentParser(
        description="Finder - Full Text Search"
    )

    parser.add_argument(
        "query",
        help="What are you looking for?"
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of results"
    )

    args = parser.parse_args()

    initialise_search_index()

    results = search_files(args.query, args.limit)

    display_results(results)
