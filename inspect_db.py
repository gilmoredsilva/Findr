
import sqlite3

from pathlib import Path

database = Path("local_data/finder.db")

connection = sqlite3.connect(database)
cursor = connection.cursor()

cursor.execute("""
    SELECT
        filename,
        extension,
        extraction_status,
        LENGTH(extracted_text)
    FROM files
""")

results = cursor.fetchall()

print("\n========== FINDER DATABASE ==========\n")

for row in results:
    print(f"Filename: {row[0]}")
    print(f"Extension: {row[1]}")
    print(f"Status: {row[2]}")
    print(f"Extracted characters: {row[3]}")
    print("-------------------------------------")

connection.close()
