import urllib.request, json

services = [
    ("MT5 API", 8000, "/health"),
    ("MT5 Web", 5173, "/"),
    ("EF API", 8174, "/health"),
    ("EF Web", 5174, "/"),
]

for name, port, path in services:
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=8)
        content = r.read()
        try:
            d = json.loads(content)
            if port == 8000:
                print(f"{name} ({port}): {d.get('state')}")
            elif port == 8174:
                print(f"{name} ({port}): ok={d.get('ok')}")
            else:
                print(f"{name} ({port}): {r.status}")
        except:
            print(f"{name} ({port}): {r.status}")
    except Exception as e:
        print(f"{name} ({port}): OFFLINE ({type(e).__name__})")
