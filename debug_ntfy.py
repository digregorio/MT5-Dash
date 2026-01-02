import os
import subprocess
import sys
# Try to import dotenv, handle failure
try:
    from dotenv import load_dotenv
except ImportError:
    print("python-dotenv not installed. Installing...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "python-dotenv"])
    from dotenv import load_dotenv

# Load env from .env file explicitly
env_path = os.path.join(os.path.dirname(__file__), '.env')
print(f"Loading .env from: {env_path}")
load_dotenv(env_path)

NTFY_ENABLED = os.getenv("NTFY_ENABLED", "True").lower() == "true"
NTFY_SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh")
NTFY_TOPIC = os.getenv("NTFY_TOPIC")

print("-" * 50)
print(f"NTFY CONFIG DIAGNOSIS")
print(f"NTFY_ENABLED: {NTFY_ENABLED} (Raw: {os.getenv('NTFY_ENABLED')})")
print(f"NTFY_SERVER: {NTFY_SERVER}")
print(f"NTFY_TOPIC: {NTFY_TOPIC}")
print("-" * 50)

if not NTFY_TOPIC:
    print("❌ ERROR: NTFY_TOPIC is missing in .env file!")
    # Try to read .env content (safely)
    try:
        with open(env_path, 'r') as f:
            lines = f.readlines()
            ntfy_lines = [l.strip() for l in lines if 'NTFY' in l]
            print("Found NTFY entries in .env raw content:")
            for l in ntfy_lines:
                print(l)
    except Exception as e:
        print(f"Could not read .env file: {e}")
    exit(1)

title = "Test Debug 🚀"
message = "Test Message from Debug Script 🧪"

import json
import base64

payload = {
    "message": message,
    "title": title,
    "priority": "high",
    "tags": ["warning", "skull"]
}

json_str = json.dumps(payload)
b64_payload = base64.b64encode(json_str.encode('utf-8')).decode('ascii')

ps_cmd = f'''
$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$b64 = "{b64_payload}"
$jsonBytes = [System.Convert]::FromBase64String($b64)
$json = [System.Text.Encoding]::UTF8.GetString($jsonBytes)

try {{
    $response = Invoke-RestMethod -Uri "{NTFY_SERVER}/{NTFY_TOPIC}" -Method Post -Body $json -ContentType "application/json; charset=utf-8"
    Write-Host "Success Response: $response"
}} catch {{
    Write-Error "Request Failed: $_"
}}
'''

print("Running PowerShell command...")
try:
    result = subprocess.run(
        ["powershell", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        encoding='utf-8' # Force encoding for reading output
    )

    print(f"Return Code: {result.returncode}")
    print(f"STDOUT:\n{result.stdout}")
    print(f"STDERR:\n{result.stderr}")
    
    if result.returncode == 0 and "Request Failed" not in result.stderr:
        print("\n✅ NTFY Test Success! You should receive a notification.")
    else:
        print("\n❌ NTFY Test Failed.")

except Exception as e:
    print(f"Exception running subprocess: {e}")
