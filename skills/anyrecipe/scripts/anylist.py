#!/usr/bin/env python3
"""Create and update AnyList recipes through AnyList's private API.

  anylist.py login             sign in with ANYLIST_USERNAME and ANYLIST_PASSWORD
  anylist.py list              print current country, collections, recipes and known ingredient names
  anylist.py get ID            print one recipe as JSON
  anylist.py check FILE        validate a recipe JSON file without saving
  anylist.py save FILE         create the recipe, or update it when the JSON has "id"

Needs Python 3.10 and macOS: tokens live in the login Keychain, and sips converts photos.
"""
import base64
import json
import os
import re
import secrets
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "https://www.anylist.com"
KEYCHAIN_SERVICE = "anyrecipe-anylist"
BROWSER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"

# Protobuf field numbers of PBRecipe: JSON key -> (number, kind)
RECIPE_FIELDS = {
    "name": (3, "text"),
    "note": (5, "text"),
    "source_name": (6, "text"),
    "source_url": (7, "text"),
    "steps": (9, "texts"),
    "rating": (15, "int"),
    "nutrition": (17, "text"),
    "cook_minutes": (18, "minutes"),
    "prep_minutes": (19, "minutes"),
    "servings": (20, "text"),
}
REQUIRED = ("name", "source_name", "source_url", "servings", "prep_minutes", "ingredients", "steps")
OTHER_KEYS = {"id", "ingredients", "image", "collections"}


def fail(message):
    sys.exit(f"error: {message}")


def new_id():
    return uuid.uuid4().hex


# --- Protobuf wire format: a message is a list of (field number, value) pairs.
# int = varint, float = 64-bit, bytes = length-delimited, Fixed32 = 32-bit.

class Fixed32(bytes):
    pass


def varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


def encode(fields):
    out = b""
    for number, value in fields:
        if isinstance(value, str):
            value = value.encode()
        if isinstance(value, list):
            value = encode(value)
        if isinstance(value, Fixed32):
            out += varint(number << 3 | 5) + value
        elif isinstance(value, bytes):
            out += varint(number << 3 | 2) + varint(len(value)) + value
        elif isinstance(value, float):
            out += varint(number << 3 | 1) + struct.pack("<d", value)
        else:
            out += varint(number << 3) + varint(int(value))
    return out


def decode(data):
    fields, pos = [], 0

    def read_varint():
        nonlocal pos
        result = shift = 0
        while True:
            byte = data[pos]
            pos += 1
            result |= (byte & 0x7F) << shift
            if byte < 0x80:
                return result
            shift += 7

    while pos < len(data):
        key = read_varint()
        number, wire = key >> 3, key & 7
        if wire == 0:
            value = read_varint()
        elif wire == 1:
            value, pos = struct.unpack("<d", data[pos:pos + 8])[0], pos + 8
        elif wire == 2:
            size = read_varint()
            value, pos = data[pos:pos + size], pos + size
        elif wire == 5:
            value, pos = Fixed32(data[pos:pos + 4]), pos + 4
        else:
            fail(f"unexpected protobuf wire type {wire}")
        fields.append((number, value))
    return fields


def values(fields, number):
    return [value for n, value in fields if n == number]


def text(fields, number):
    found = values(fields, number)
    return found[-1].decode() if found else ""


# --- HTTP and tokens

def multipart(parts):
    """parts: (name, value) or (name, value, filename, mime)"""
    boundary = secrets.token_hex(16)
    body = b""
    for name, value, *file in parts:
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
        if file:
            head += f'; filename="{file[0]}"\r\nContent-Type: {file[1]}'
        value = value.encode() if isinstance(value, str) else value
        body += head.encode() + b"\r\n\r\n" + value + b"\r\n"
    return body + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def request(path, parts, headers):
    body, content_type = multipart(parts)
    headers = {"X-AnyLeaf-API-Version": "3", "Content-Type": content_type, **headers}
    with urllib.request.urlopen(urllib.request.Request(API + path, body, headers), timeout=60) as response:
        return response.read()


def store_tokens(tokens):
    # Passed on stdin so that the tokens never show up in the process list.
    blob = base64.b64encode(json.dumps(tokens).encode()).decode()
    command = f'add-generic-password -U -s {KEYCHAIN_SERVICE} -a tokens -w "{blob}"\n'
    subprocess.run(["security", "-i"], input=command, text=True, capture_output=True)
    if load_tokens() != tokens:
        fail("could not store the AnyList tokens in the Keychain")


def load_tokens():
    found = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "tokens", "-w"],
        text=True, capture_output=True)
    return json.loads(base64.b64decode(found.stdout)) if found.returncode == 0 else None


def sign_in(email, password):
    client_id = (load_tokens() or {}).get("client_id") or new_id()
    reply = json.loads(request("/auth/token", [("email", email), ("password", password)],
                               {"X-AnyLeaf-Client-Identifier": client_id}))
    store_tokens({"client_id": client_id, "user_id": reply["user_id"],
                  "access": reply["access_token"], "refresh": reply["refresh_token"]})


class Client:
    def __init__(self):
        self.tokens = load_tokens() or fail("not signed in; run: anylist.py login")

    def post(self, path, parts=()):
        for attempt in (1, 2):
            try:
                return request(path, parts, {
                    "X-AnyLeaf-Client-Identifier": self.tokens["client_id"],
                    "Authorization": f"Bearer {self.tokens['access']}"})
            except urllib.error.HTTPError as error:
                if error.code != 401 or attempt == 2:
                    fail(f"AnyList answered HTTP {error.code} on {path}")
                self.refresh()

    def refresh(self):
        try:
            reply = json.loads(request("/auth/token/refresh", [("refresh_token", self.tokens["refresh"])], {}))
        except urllib.error.HTTPError:
            fail("the AnyList session expired; run: anylist.py login")
        self.tokens.update(access=reply["access_token"], refresh=reply["refresh_token"])
        store_tokens(self.tokens)

    def recipe_data(self):
        return decode(values(decode(self.post("/data/user-data/get")), 3)[0])

    def operation(self, handler, data_id, *fields):
        metadata = [(1, new_id()), (2, handler), (3, self.tokens["user_id"])]
        self.post("/data/user-recipe-data/update",
                  [("operations", encode([(1, [(1, metadata), (2, data_id), *fields])]))])


# --- Recipes

def ingredient_message(item):
    if "heading" in item:
        return [(6, new_id()), (2, item["heading"]), (7, 1)]
    quantity, note = item.get("quantity", ""), item.get("note", "")
    raw = f"{quantity} {item['name']}".strip() + (f", {note}" if note else "")
    return [(6, new_id()), (1, raw), (2, item["name"]), (3, quantity), (4, note)]


def recipe_json(fields):
    recipe = {"id": text(fields, 1)}
    for key, (number, kind) in RECIPE_FIELDS.items():
        found = values(fields, number)
        if kind == "texts":
            recipe[key] = [value.decode() for value in found]
        elif found and found[-1]:
            recipe[key] = (found[-1].decode() if kind == "text"
                           else found[-1] // 60 if kind == "minutes" else found[-1])
    recipe["ingredients"] = []
    for item in map(decode, values(fields, 8)):
        if values(item, 7) == [1]:
            recipe["ingredients"].append({"heading": text(item, 2)})
        else:
            recipe["ingredients"].append(
                {"name": text(item, 2), "quantity": text(item, 3), "note": text(item, 4)})
    recipe["photos"] = [f"https://photos.anylist.com/{photo.decode()}.jpg" for photo in values(fields, 11)]
    return recipe


def problems(recipe):
    required = () if recipe.get("id") else (*REQUIRED, "image")
    found = [f"missing {key}" for key in required if recipe.get(key) in (None, "", [])]
    found += [f"unknown key {key}" for key in recipe if key not in RECIPE_FIELDS and key not in OTHER_KEYS]
    for key in ("prep_minutes", "cook_minutes"):
        if not isinstance(recipe.get(key, 0), int):
            found.append(f"{key} must be a whole number of minutes")
    seen = set()
    for item in recipe.get("ingredients", []):
        if "heading" in item:
            seen = set()
            continue
        name = item.get("name", "")
        if not name or re.search(r"[\d(),]", name):
            found.append(f"ingredient name must be a bare noun: {name!r}")
        if name in seen:
            found.append(f"ingredient listed twice in one section: {name!r}")
        seen.add(name)
    found += [f"step starts with a number: {step!r}" for step in recipe.get("steps", [])
              if re.match(r"\W*\d", step)]
    return found


def read_recipe(file):
    recipe = json.loads(Path(file).read_text())
    if found := problems(recipe):
        fail("fix the recipe file:\n- " + "\n- ".join(found))
    return recipe


def image_bytes(source):
    if re.match(r"https?://", source):
        with urllib.request.urlopen(urllib.request.Request(source, headers={"User-Agent": BROWSER_AGENT}),
                                    timeout=60) as response:
            data = response.read()
    else:
        data = Path(source).expanduser().read_bytes()
    if data[:3] == b"\xff\xd8\xff":
        return data
    with tempfile.TemporaryDirectory() as folder:
        original, jpeg = Path(folder, "original"), Path(folder, "photo.jpg")
        original.write_bytes(data)
        subprocess.run(["sips", "-s", "format", "jpeg", original, "--out", jpeg], capture_output=True)
        if not jpeg.exists():
            fail(f"not a usable image: {source}")
        return jpeg.read_bytes()


def find_recipe(data, recipe_id):
    for raw in values(data, 3):
        if text(decode(raw), 1) == recipe_id:
            return decode(raw)
    fail(f"no recipe with id {recipe_id}")


def save(recipe):
    client = Client()
    data = client.recipe_data()
    data_id = text(data, 9)
    if recipe.get("id"):
        old = find_recipe(data, recipe["id"])
    else:
        for other in map(decode, values(data, 3)):
            if text(other, 7) == recipe["source_url"]:
                fail(f"already saved as {text(other, 3)!r}; to update it, add \"id\": \"{text(other, 1)}\"")
        old = [(1, new_id().encode()), (14, 1.0), (16, time.time())]
    recipe_id = text(old, 1)

    new = [(2, time.time()), *((8, ingredient_message(item)) for item in recipe.get("ingredients", []))]
    for key, (number, kind) in RECIPE_FIELDS.items():
        if key in recipe:
            value = recipe[key]
            new += [(number, each) for each in (value if kind == "texts" else
                                               [value * 60] if kind == "minutes" else [value])]
    if recipe.get("image"):
        photo_id = new_id()
        client.post("/data/photos/upload", [
            ("filename", f"{photo_id}.jpg"),
            ("photo", image_bytes(recipe["image"]), "photo.jpg", "image/jpeg")])
        new.append((11, photo_id))
    replaced = {number for number, _ in new}
    message = [field for field in old if field[0] not in replaced] + new
    client.operation("save-recipe", data_id, (3, message))

    existing = {text(c, 3): c for c in map(decode, values(data, 5))}
    for name in recipe.get("collections", []):
        if name not in existing:
            client.operation("new-recipe-collection", data_id, (4, [(1, new_id()), (3, name), (4, recipe_id)]))
        elif recipe_id.encode() not in values(existing[name], 4):
            kept = [field for field in existing[name] if field[0] != 4]
            client.operation("add-recipes-to-collection", data_id, (4, kept + [(4, recipe_id)]))

    after = client.recipe_data()
    saved = recipe_json(find_recipe(after, recipe_id))
    saved["collections"] = [text(c, 3) for c in map(decode, values(after, 5))
                            if recipe_id.encode() in values(c, 4)]
    return saved


def current_country(zoneinfo="/usr/share/zoneinfo", localtime="/etc/localtime"):
    """ISO country code of the system time zone, which macOS sets from the current location."""
    zone = os.path.realpath(localtime).split("/zoneinfo/")[-1]
    for line in Path(zoneinfo, "zone.tab").read_text().splitlines():
        columns = line.split("\t")
        if not line.startswith("#") and columns[2] == zone:
            return columns[0]
    return None


def overview():
    data = Client().recipe_data()
    recipes = [recipe_json(decode(raw)) for raw in values(data, 3)]
    return {
        "country": current_country(),
        "collections": [text(decode(raw), 3) for raw in values(data, 5)],
        "recipes": [{key: r.get(key, "") for key in ("id", "name", "source_url")} for r in recipes],
        "ingredient_names": sorted({i["name"] for r in recipes for i in r["ingredients"] if i.get("name")}),
    }


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=1))


def main():
    match sys.argv[1:]:
        case ["login"]:
            try:
                sign_in(os.environ["ANYLIST_USERNAME"], os.environ["ANYLIST_PASSWORD"])
            except KeyError as missing:
                fail(f"{missing} is not set")
            except urllib.error.HTTPError as error:
                fail(f"AnyList refused the sign-in: HTTP {error.code}")
            print("signed in")
        case ["list"]:
            show(overview())
        case ["get", recipe_id]:
            show(recipe_json(find_recipe(Client().recipe_data(), recipe_id)))
        case ["check", file]:
            read_recipe(file)
            print("ok")
        case ["save", file]:
            show(save(read_recipe(file)))
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
