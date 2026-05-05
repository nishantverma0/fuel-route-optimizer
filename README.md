# 🚀 Fuel Route Optimizer API

A **production-grade Django REST API + UI** that plans **fuel cost–optimized road trips across the USA**.

Given a start and destination, the system:

* Computes the driving route
* Selects **cheapest fuel stops within a 500-mile range**
* Calculates **total fuel cost (10 MPG vehicle)**
* Returns a **map-ready route + structured output**

---

# 🔥 Features

* 🗺️ Route generation using OSRM (OpenStreetMap)
* ⛽ Intelligent fuel stop optimization (cost-aware)
* 📊 Total fuel cost estimation
* ⚡ Fast in-memory processing (no DB queries)
* 🧠 Greedy optimization algorithm
* 🌐 Built-in frontend dashboard (FuelRoute UI)
* 📦 REST API + Swagger docs
* 🧪 Health & debugging endpoints

---

# 🏗️ Architecture

```
fuel_route/
├── fuel_route/          # Django project (settings, urls)
├── api/                 # Main application
│   ├── views.py
│   ├── serializers.py
│   ├── routing.py
│   ├── fuel_data.py
│   └── urls.py
├── templates/
│   └── index.html       # Frontend UI
├── data/
│   └── fuel_prices.csv
├── manage.py
└── requirements.txt
```

---

# ⚙️ How It Works

### 1. Geocoding

* Converts locations → latitude/longitude
* Uses **Nominatim (OpenStreetMap)**

### 2. Routing

* Uses **OSRM API**
* Returns:

  * Distance
  * Duration
  * Encoded polyline

### 3. Fuel Optimization

* Vehicle constraints:

  * 10 MPG
  * 500 miles max range
* Algorithm:

  * Look ahead within range
  * Pick **cheapest reachable fuel station**

### 4. Cost Calculation

```
Fuel Cost = (Miles Driven ÷ MPG) × Price at each stop
```

---

# 🌐 API Endpoints

## 🔹 1. Plan Route

```
POST /api/route/
```

### Request:

```json
{
  "start": "Chicago, IL",
  "finish": "Dallas, TX"
}
```

### Response:

```json
{
  "start": {...},
  "finish": {...},
  "route": {...},
  "fuel_stops": [...],
  "summary": {
    "total_miles": 921,
    "total_fuel_cost_usd": 284
  }
}
```

---

## 🔹 2. Health Check

```
GET /api/health/
```

```json
{
  "status": "ok",
  "fuel_stations_loaded": 5847
}
```

---

## 🔹 3. All Stations

```
GET /api/stations/
```

---

# 🖥️ Frontend UI

A modern dashboard is included.

### Setup

Place file:

```
templates/index.html
```

### View

```python
from django.shortcuts import render

def index(request):
    return render(request, 'index.html')
```

### URL Config

```python
from api.views import index

urlpatterns = [
    path('', index),
    path('api/', include('api.urls')),
]
```

---

### Run & Open

```
http://127.0.0.1:8000/
```

---

# 🚀 Setup & Installation

## 1. Clone project

```bash
git clone <repo>
cd fuel_route
```

---

## 2. Create virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate   # Windows
```

---

## 3. Install dependencies

```bash
pip install -r requirements.txt
```

---

## 4. Apply migrations

```bash
python manage.py migrate
```

---

## 5. Run server

```bash
python manage.py runserver
```

---

# 🧪 Testing (PowerShell)

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/route/" `
-Method POST `
-Headers @{ "Content-Type" = "application/json" } `
-Body '{"start":"Chicago, IL","finish":"Dallas, TX"}'
```

---

# 📊 Performance

* ⚡ ~3 external API calls per request
* 📦 Fuel data loaded once (cached)
* 🚫 No database queries
* ⏱️ Fast response (~200–500ms typical)

---

# ⚙️ Configuration

| Setting | Default    |
| ------- | ---------- |
| MPG     | 10         |
| Range   | 500 miles  |
| Tank    | 50 gallons |

---

# ⚠️ Common Issues

### ❌ ModuleNotFoundError: routing

✔ Fix:

```python
from api.views import index
```

---

### ❌ "finish required"

✔ Send correct JSON:

```json
{
  "start": "...",
  "finish": "..."
}
```

---

### ❌ UI not loading

✔ Check:

* `templates/index.html`
* settings.py → `TEMPLATES['DIRS']`

---

# 🚀 Deployment

You can deploy easily on:

* Render
* Railway

### Production command:

```bash
gunicorn fuel_route.wsgi:application
```

---

# 🧠 Design Decisions

### Why Greedy Algorithm?

* Fast (O(n))
* Near-optimal for real fuel price distributions

### Why OSRM?

* Free
* No API key
* Fast routing

### Why No Database?

* Faster execution
* Simpler deployment
* Dataset fits in memory

---

# 📸 Demo (Add Screenshot Here)

👉 Add UI screenshot after deployment

---

# 💼 Resume-Ready Description

> Built a cost-optimized route planning system using Django, integrating geospatial routing and fuel price optimization, reducing travel fuel costs using a greedy algorithm with real-world constraints.

---
