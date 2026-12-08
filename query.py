from __future__ import annotations

import argparse
import os
import re
import sys

import httpx
from dotenv import load_dotenv


load_dotenv()

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")

INVOICE_FIELDS = [
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "tax_rate", "total", "currency",
]

LINE_COLUMNS = {
    "description": "description", "desc": "description",
    "quantity": "quantity", "qty": "quantity",
    "unit_price": "unit_price", "unit price": "unit_price", "price": "unit_price",
    "amount": "amount",
}

EMPTY_VALUES = {"", "null", "none", "-", "clear"}
FLAGGED = {"failed", "needs_review", "FAILED", "NEEDS REVIEW"}

HELP = """Commands:
  <question>                 answer from the documents, with sources
  \\error <filename>          why a document needs review (review reasons)
  \\correction <filename>     correct extracted values of a document
  \\search <text>             keyword search: passages containing the words
  \\history                   what the conversation remembers
  \\new                       start a new conversation (forget the current one)
  \\help                      this list
  \\exit                      quit"""

CORRECTION_HELP = """Enter changes, one per line; an empty line finishes:
  subtotal = 600                      set a field (null clears it)
  line 2 amount = 100                 change a line item (description, qty, price, amount)
  delete line 6                       remove a line item
  confirm supplier_name               an UNCERTAIN value is right: keep it, mark it verified
  confirm line 2 amount               the same for a line item value
  add line: Logo revision | 1 | 50 | 50   description | qty | unit price | amount
  cancel                              stop without saving"""


class ApiError(Exception):
    def __init__(self, status: int, detail):
        self.status = status
        self.detail = detail
        super().__init__(f"HTTP {status}: {detail}")

    @property
    def message(self) -> str:
        if isinstance(self.detail, dict):
            return self.detail.get("message") or self.detail.get("error") or str(self.detail)
        if isinstance(self.detail, list):
            return "; ".join(item.get("msg", str(item)) for item in self.detail)
        return str(self.detail)


class ApiUnavailable(Exception):
    pass


class Api:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.client = httpx.Client(base_url=base_url, timeout=180)

    def call(self, method: str, path: str, **kwargs):
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.ConnectError as exc:
            raise ApiUnavailable(
                f"Cannot reach the API at {self.base_url}.\n"
                "Start it with:  uvicorn app.apis.main:app"
            ) from exc
        except httpx.TimeoutException as exc:
            raise ApiUnavailable(f"The API at {self.base_url} did not answer in time.") from exc

        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(response.status_code, detail)

        return response.json()


def show(value) -> str:
    return "-" if value is None or value == "" else str(value)


def label(number: int, source: dict) -> str:
    parts = [f"[{number}] {source['filename']}"]
    if source.get("page"):
        parts.append(f"page {source['page']}")
    parts.append(source["chunk_type"].replace("_", " "))
    if source.get("invoice_number"):
        parts.append(f"invoice {source['invoice_number']}")
    if source.get("supplier") or source.get("customer"):
        parts.append(f"{source.get('supplier') or '?'} -> {source.get('customer') or '?'}")
    if source.get("status"):
        parts.append(f"status: {source['status']}")
    return " | ".join(parts)


def snippet(text: str, query: str, width: int = 160) -> str:
    flat = " ".join(text.split())
    position = -1

    for word in re.findall(r"\w+", query):
        position = flat.lower().find(word.lower())
        if position >= 0:
            break

    start = max(0, position - width // 3) if position >= 0 else 0
    piece = flat[start:start + width]
    return ("..." if start else "") + piece + ("..." if start + width < len(flat) else "")


def ask_input(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        return ""


def find_document(api: Api, name: str) -> dict | None:
    name = name.strip().strip('"').strip("'")

    if not name:
        print("Give a filename, e.g.  \\error invoice.png")
        return None

    items = [
        item for item in api.call("GET", "/documents",
                                  params={"filename": name, "limit": 50})["items"]
        if not item.get("duplicate_of_document_id")
    ]

    if not items:
        print(f"No document named like '{name}'.")
        return None

    exact = [item for item in items if item["filename"].lower() == name.lower()]

    if exact:
        completed = [item for item in exact if item["status"] == "completed"]
        return (completed or exact)[0]

    if len(items) == 1:
        return items[0]

    print(f"Several documents match '{name}':")
    for number, item in enumerate(items[:20], start=1):
        print(f"  {number}. {item['filename']}  ({item['status']}, uploaded {item['created_at'][:16]})")

    choice = ask_input("Number (empty to cancel): ").strip()

    if choice.isdigit() and 1 <= int(choice) <= min(len(items), 20):
        return items[int(choice) - 1]

    return None


def load_result(api: Api, document: dict) -> dict | None:
    try:
        return api.call("GET", f"/documents/{document['id']}/result")
    except ApiError as exc:
        if exc.status == 409 and isinstance(exc.detail, dict):
            status = exc.detail.get("status")
            print(f"{document['filename']}: {status}")
            if exc.detail.get("error"):
                print(f"  Error: {exc.detail['error']}")
            print(f"  {exc.detail.get('message', '')}")
            return None
        if exc.status == 404:
            print(f"{document['filename']}: {exc.message}")
            return None
        raise


def print_reasons(result: dict):
    reasons = result["review"]["reasons"]

    if not reasons:
        print("  No review reasons: the invoice passed validation.")
        return

    print("Review reasons:")
    for number, reason in enumerate(reasons, start=1):
        print(f"  {number}. {reason}")


class Session:
    def __init__(self):
        self.conversation_id: str | None = None
        self.pending_focus: list[str] = []

    def focus(self, document_id: str):
        if document_id not in self.pending_focus:
            self.pending_focus.insert(0, document_id)
        del self.pending_focus[3:]


def ask_question(api: Api, session: Session, question: str, limit: int):
    body = {"question": question, "limit": limit,
            "focus_document_ids": session.pending_focus}
    if session.conversation_id:
        body["conversation_id"] = session.conversation_id

    try:
        data = api.call("POST", "/ask", json=body)
    except ApiError as exc:
        if exc.status == 404 and session.conversation_id:
            print("(The conversation no longer exists; starting a new one.)")
            session.conversation_id = None
            body.pop("conversation_id")
            data = api.call("POST", "/ask", json=body)
        else:
            raise

    session.conversation_id = data["conversation_id"]
    session.pending_focus = []

    if data.get("understood_as_follow_up"):
        print(f"\n(Understood as: {data['standalone_question']})")
    if data.get("focused_on"):
        print(f"(Looking at: {', '.join(data['focused_on'])})")

    if data.get("cache"):
        cache = data["cache"]
        how = ("same question" if cache["matched_by"] == "exact"
               else f"same meaning as: \"{cache['matched_question']}\"")
        print(f"(Reused an earlier answer - {how})")

    model = f" ({data['model']})" if data.get("model") else ""
    seconds = (data.get("timing_seconds") or {}).get("total")
    took = f", {seconds}s" if seconds is not None else ""
    print(f"\nAnswer{model}{took}:\n")
    print(data["answer"])

    if not data["sources"]:
        return

    print("\nSources:")
    for source in data["sources"]:
        print(f"  {source['label']}")

    flagged = []
    for source in data["sources"]:
        info = source["source"]
        if info.get("status") in FLAGGED and info["filename"] not in [f for f, _ in flagged]:
            flagged.append((info["filename"], info["status"]))

    if flagged:
        print()
        for filename, status in flagged:
            print(f"  ! {filename} has status {status.replace('_', ' ')}:  "
                  f"\\error {filename}   |   \\correction {filename}")


def command_error(api: Api, session: Session, name: str):
    document = find_document(api, name)
    if document is None:
        return

    session.focus(document["id"])

    result = load_result(api, document)
    if result is None:
        return

    if result.get("status") == "DUPLICATE":
        print(f"{document['filename']} is an exact duplicate of an earlier upload; "
              "showing the original's review reasons.")
        result = result.get("original_result")
        if result is None:
            return

    number = result["invoice"]["invoice_number"]["value"]
    print(f"\n{document['filename']} | invoice {show(number)} | {result['status']}")

    if result["review"].get("reviewed_by"):
        print(f"  Last corrected by {result['review']['reviewed_by']} "
              f"at {str(result['review']['reviewed_at'])[:16]}")

    print_reasons(result)


def print_current_values(result: dict):
    print("\nCurrent values:")
    for field in INVOICE_FIELDS:
        entry = result["invoice"][field]
        status = entry.get("status", "")
        print(f"  {field:15} {show(entry.get('value')):30} ({status})")

    if result["line_items"]:
        print("\n  Line items (no | description | qty | unit price | amount):")
        for item in result["line_items"]:
            print(f"  line {item['no']:<3} {show(item['description'])} | {show(item['quantity'])} | "
                  f"{show(item['unit_price'])} | {show(item['amount'])}")


def parse_change(line: str, fields: dict, lines: dict, added: list,
                 confirm: list) -> str | None:
    text = line.strip()

    match = re.fullmatch(r"confirm\s+line\s+(\d+)\s+(.+)", text, re.IGNORECASE)
    if match:
        column = LINE_COLUMNS.get(match.group(2).strip().lower())
        if column is None:
            return f"Unknown line item column '{match.group(2)}'. Use description, qty, price or amount."
        number = int(match.group(1))
        entry = lines.setdefault(number, {"line_no": number})
        if entry.get("delete"):
            return f"Line {number} is marked for deletion; it cannot also be confirmed."
        if column not in entry.setdefault("confirm", []):
            entry["confirm"].append(column)
        return None

    match = re.fullmatch(r"confirm\s+(.+)", text, re.IGNORECASE)
    if match:
        field = match.group(1).strip().lower().replace(" ", "_")
        if field not in INVOICE_FIELDS:
            return f"Unknown field '{match.group(1)}'. Fields: {', '.join(INVOICE_FIELDS)}."
        if field not in confirm:
            confirm.append(field)
        return None

    match = re.fullmatch(r"delete\s+line\s+(\d+)", text, re.IGNORECASE)
    if match:
        lines[int(match.group(1))] = {"line_no": int(match.group(1)), "delete": True}
        return None

    match = re.fullmatch(r"add\s+line\s*:?\s*(.+)", text, re.IGNORECASE)
    if match:
        parts = [part.strip() for part in match.group(1).split("|")]
        if len(parts) > 4:
            return "Use: add line: description | qty | unit price | amount"
        item = {
            column: value
            for column, value in zip(("description", "quantity", "unit_price", "amount"), parts)
            if value.lower() not in EMPTY_VALUES
        }
        if not item:
            return "The new line item has no values."
        added.append(item)
        return None

    if "=" not in text:
        return "Expected 'field = value' (type \\help in the change list for examples)."

    target, value = (part.strip() for part in text.split("=", 1))
    value = None if value.lower() in EMPTY_VALUES else value
    target_lower = target.lower()

    match = re.fullmatch(r"line\s+(\d+)\s+(.+)", target_lower)
    if match:
        column = LINE_COLUMNS.get(match.group(2).strip())
        if column is None:
            return f"Unknown line item column '{match.group(2)}'. Use description, qty, price or amount."
        number = int(match.group(1))
        entry = lines.setdefault(number, {"line_no": number})
        entry.pop("delete", None)
        entry[column] = value
        return None

    field = target_lower.replace(" ", "_")
    if field not in INVOICE_FIELDS:
        return f"Unknown field '{target}'. Fields: {', '.join(INVOICE_FIELDS)}."

    fields[field] = value
    return None


def describe_changes(fields: dict, lines: dict, added: list, confirm: list) -> list[str]:
    out = [f"{field} = {show(value)}" for field, value in fields.items()]
    out += [f"confirm {field} as correct" for field in confirm if field not in fields]
    for number, entry in sorted(lines.items()):
        if entry.get("delete"):
            out.append(f"delete line {number}")
        else:
            out += [f"line {number} {column} = {show(value)}"
                    for column, value in entry.items() if column not in ("line_no", "confirm")]
            out += [f"confirm line {number} {column} as correct"
                    for column in entry.get("confirm", []) if column not in entry]
    out += [
        "add line: " + " | ".join(
            f"{column.replace('_', ' ')} {show(item.get(column))}"
            for column in ("description", "quantity", "unit_price", "amount")
        )
        for item in added
    ]
    return out


def command_correction(api: Api, session: Session, name: str):
    document = find_document(api, name)
    if document is None:
        return

    session.focus(document["id"])

    result = load_result(api, document)
    if result is None:
        return

    if result.get("status") == "DUPLICATE":
        print("This upload is an exact duplicate; correct the original document instead.")
        return

    invoice_id = result["invoice_id"]
    before = result["status"]

    print(f"\n{document['filename']} | invoice {show(result['invoice']['invoice_number']['value'])} | {before}")
    print_reasons(result)
    print_current_values(result)
    print()
    print(CORRECTION_HELP)

    while True:
        fields, lines, added, confirm = {}, {}, [], []

        while True:
            line = ask_input("change> ").strip()

            if not line:
                break
            if line.lower() in ("cancel", "\\cancel"):
                print("Cancelled; nothing was saved.")
                return
            if line.lower() in ("\\help", "help"):
                print(CORRECTION_HELP)
                continue

            error = parse_change(line, fields, lines, added, confirm)
            if error:
                print(f"  {error}")

        changes = describe_changes(fields, lines, added, confirm)

        if not changes:
            print("No changes entered; nothing was saved.")
            return

        print("\nChanges:")
        for change in changes:
            print(f"  {change}")

        corrected_by = ask_input("Who is correcting? ").strip() or None
        reason = ask_input("Reason: ").strip() or None

        if ask_input(f"Save {len(changes)} change(s)? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Not saved.")
            return

        body = {
            "fields": fields,
            "line_items": list(lines.values()) + added,
            "confirm_fields": confirm,
            "corrected_by": corrected_by,
            "reason": reason,
        }

        try:
            outcome = api.call("PATCH", f"/invoices/{invoice_id}", json=body)
        except ApiError as exc:
            if exc.status == 422:
                print(f"\nNot saved: {exc.message}")
                print("Enter the changes again (or 'cancel').")
                continue
            raise

        break

    if not outcome.get("changed"):
        print("Nothing changed: the values are the same as the stored ones.")
        return

    updated = outcome["result"]
    confirmed = sum(1 for change in outcome.get("changes", []) if change.get("action") == "confirmed")
    corrected = outcome["changed"] - confirmed
    saved = " and ".join(part for part in (
        f"{corrected} change(s)" if corrected else "",
        f"{confirmed} confirmation(s)" if confirmed else "",
    ) if part)
    print(f"\nSaved {saved}. Status: {before} -> {updated['status']}")

    if outcome.get("search_reindexed") is False:
        print("  (Search index not updated; it can be rebuilt later.)")

    print_reasons(updated)


def command_search(api: Api, text: str, limit: int):
    text = text.strip()
    if not text:
        print("Give search text, e.g.  \\search website design")
        return

    data = api.call("GET", "/search", params={"q": text, "mode": "keyword", "limit": limit})

    if not data["results"]:
        print(f"No passages contain: {text}")
        return

    print(f"\n{data['count']} passage(s) containing: {text}\n")
    for number, hit in enumerate(data["results"], start=1):
        print(f"  {label(number, hit['source'])}")
        print(f"      {snippet(hit['content'], text)}\n")


def command_history(api: Api, session: Session):
    if not session.conversation_id:
        print("No conversation yet: ask a question first.")
        return

    data = api.call("GET", f"/conversations/{session.conversation_id}")
    messages = data["messages"]

    print(f"\nConversation: {data['title']}  ({len(messages)} messages)")

    if data["focus_documents"]:
        print("Looking at: " + ", ".join(doc["filename"] for doc in data["focus_documents"]))

    if data["summary"]:
        print(f"\nSummary of the first {data['summarized_messages']} message(s):")
        print(data["summary"])

    recent = [m for m in messages if m["seq"] > data["summarized_messages"]]
    if recent:
        print("\nRecent messages:")
        for message in recent:
            who = "You" if message["role"] == "user" else "AI "
            text = " ".join(message["content"].split())
            print(f"  {who}: {text[:200]}{'...' if len(text) > 200 else ''}")


def handle(api: Api, session: Session, line: str, limit: int) -> bool:
    line = line.strip()
    if not line:
        return True

    if line[0] in "\\/":
        command, _, argument = line[1:].partition(" ")
        command = command.lower()

        if command in ("exit", "quit", "q"):
            return False
        if command in ("help", "h", "?"):
            print(HELP)
        elif command in ("error", "errors"):
            command_error(api, session, argument)
        elif command in ("correction", "correct"):
            command_correction(api, session, argument)
        elif command == "search":
            command_search(api, argument, limit)
        elif command == "new":
            session.conversation_id, session.pending_focus = None, []
            print("Started a new conversation.")
        elif command == "history":
            command_history(api, session)
        else:
            print(f"Unknown command '\\{command}'.\n{HELP}")
        return True

    ask_question(api, session, line, limit)
    return True


def run(api: Api, session: Session, line: str, limit: int) -> bool:
    try:
        return handle(api, session, line, limit)
    except ApiError as exc:
        print(f"Error: {exc.message} (HTTP {exc.status})")
    except ApiUnavailable as exc:
        print(exc)
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Ask questions, review, correct and search processed documents (via the API)."
    )
    parser.add_argument("question", nargs="?",
                        help="a question or command; omit for an interactive session")
    parser.add_argument("--limit", type=int, default=5,
                        help="passages to retrieve per question / search (default: 5)")
    parser.add_argument("--api-url", default=API_URL, help=f"API address (default: {API_URL})")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    api = Api(args.api_url)
    session = Session()

    if args.question:
        run(api, session, args.question, args.limit)
        return

    print("Ask a question, or use a command (\\help for the list).")
    print("Follow-up questions remember the conversation; \\new starts over.")

    while True:
        try:
            line = input("\n> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not run(api, session, line, args.limit):
            break


if __name__ == "__main__":
    main()
