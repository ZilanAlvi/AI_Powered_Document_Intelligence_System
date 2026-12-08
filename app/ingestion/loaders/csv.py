import logfire
import pandas as pd
from pathlib import Path


def parse_csv(file_path: str) -> dict:
    with logfire.span("CSV Parsing", filename=file_path):
        try:
            path = Path(file_path)

            if not path.exists():
                raise FileNotFoundError(file_path)

            encodings = ["utf-8-sig", "utf-8", "cp1252", "latin-1"]

            df = None

            for encoding in encodings:
                try:
                    df = pd.read_csv(
                        file_path,
                        encoding=encoding,
                        sep=None,
                        engine="python",
                        dtype=object
                    )
                    break
                except UnicodeDecodeError:
                    continue

            if df is None:
                raise ValueError("Unable to decode CSV file")

            df = df.fillna("")

            rows = []

            for index, row in df.iterrows():
                row_data = {
                    str(column): str(value)
                    for column, value in row.items()
                }

                rows.append({
                    "row_number": index + 2,
                    "data": row_data
                })

            logfire.info(
                f"Successfully parsed {len(rows)} CSV rows"
            )

            return {
                "filename": path.name,
                "columns": df.columns.tolist(),
                "row_count": len(rows),
                "rows": rows,
                "text": df.to_string(index=False)
            }

        except Exception as e:
            logfire.error(f"CSV Parsing Failed: {e}")
            raise
