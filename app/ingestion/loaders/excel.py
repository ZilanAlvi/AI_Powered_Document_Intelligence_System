import logfire
import pandas as pd
from pathlib import Path


def parse_excel(file_path: str) -> dict:
    with logfire.span("Excel Parsing", filename=file_path):
        try:
            path = Path(file_path)

            if not path.exists():
                raise FileNotFoundError(file_path)

            extension = path.suffix.lower()

            if extension not in [".xlsx", ".xls"]:
                raise ValueError(
                    f"Unsupported Excel format: {extension}"
                )

            engine = "openpyxl" if extension == ".xlsx" else "xlrd"

            excel_file = pd.ExcelFile(
                file_path,
                engine=engine
            )

            sheets = {}
            all_text = []

            for sheet_name in excel_file.sheet_names:
                df = pd.read_excel(
                    excel_file,
                    sheet_name=sheet_name,
                    dtype=object
                )

                df = df.fillna("")

                rows = []

                for index, row in df.iterrows():
                    row_data = {
                        str(column): str(value)
                        for column, value in row.items()
                        if str(value).strip()
                    }

                    if row_data:
                        rows.append({
                            "row_number": index + 2,
                            "data": row_data
                        })

                sheets[sheet_name] = {
                    "columns": df.columns.tolist(),
                    "rows": rows
                }

                all_text.append(f"Sheet: {sheet_name}")
                all_text.append(df.to_string(index=False))

            logfire.info(
                f"Successfully parsed {len(sheets)} worksheets"
            )

            return {
                "filename": path.name,
                "sheet_count": len(sheets),
                "sheets": sheets,
                "text": "\n".join(all_text)
            }

        except Exception as e:
            logfire.error(f"Excel Parsing Failed: {e}")
            raise
