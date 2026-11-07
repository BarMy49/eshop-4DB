"""JSON PostgreSQL jest czasem zwracany jako Python list/dict, czasem jako str."""
import json

def json_value(value):
    return json.loads(value) if isinstance(value, str) else value
