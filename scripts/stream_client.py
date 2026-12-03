"""Try the streaming endpoint from a terminal, with the server already running."""
import getpass
import json

import httpx

BASE = "http://127.0.0.1:8000"

email = input("Email: ")
password = getpass.getpass("Password (hidden while you type): ")
login = httpx.post(f"{BASE}/login", data={"username": email, "password": password})
if login.status_code != 200:
    raise SystemExit(f"Login failed: {login.text}")
headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

question = input("Question: ")

with httpx.stream(
    "POST", f"{BASE}/ask/stream", json={"question": question}, headers=headers, timeout=60
) as response:
    response.raise_for_status()
    event = ""
    for line in response.iter_lines():
        if line.startswith("event: "):
            event = line.removeprefix("event: ")
        elif line.startswith("data: "):
            data = json.loads(line.removeprefix("data: "))
            if event == "sources":
                for s in data:
                    print(f"[{s['id']}] {s['filename']}, {s['location']}")
                print()
            elif event == "token":
                print(data, end="", flush=True)
            elif event == "error":
                print(f"\nError: {data}")
print()