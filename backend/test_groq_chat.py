import requests

API_URL = "http://localhost:8000/api/chat"

# Example kit_id and message (adjust as needed)
data = {
    "identifier": "RX-101",
    "message": "How do I build the chassis?"
}

response = requests.post(API_URL, json=data)
print("Status:", response.status_code)
print("Response:", response.json())
