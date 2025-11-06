# Gratiora (Flask + SQLite)

## Quickstart
```bash
pip install flask werkzeug
python app.py
# open http://127.0.0.1:5000/
```
Create accounts for:
- donor
- ngo
- volunteer

Flow:
1) Login as donor → "List Surplus Food" (upload photo).
2) Login as NGO → Dashboard → "Accept" an available item.
3) Login as volunteer → Dashboard → "Mark Picked Up", then "Mark Delivered".
