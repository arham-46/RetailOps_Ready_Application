# RetailOps — Ready-to-run inventory and order management

This package is designed for a clean deployment. The application is a single Python file (`app.py`); Docker Compose runs the Flask/Gunicorn service and PostgreSQL.

## Features
- Responsive operations dashboard with live KPIs and recent orders
- Product CRUD, SKU uniqueness, stock quantities and low-stock indicators
- Customer creation and customer directory
- Order creation with stock validation and transactional inventory deduction
- Order status updates; cancelling an order restores inventory
- PostgreSQL persistence using a named Docker volume
- Health endpoint and automatic database/table initialization
- Seed products on first empty database startup

## Requirements
- Linux EC2 (Ubuntu recommended)
- Docker Engine and Docker Compose plugin

## Start
From this directory:

```bash
cp .env.example .env
nano .env   # Change DB_PASSWORD to a long unique value
docker compose up -d --build
docker compose ps
docker compose logs --tail=50 app
curl http://127.0.0.1:5000/health
```

Expected health response:

```json
{"status":"healthy","database":"connected"}
```

Open the UI securely from your own computer with an SSH tunnel:

```powershell
ssh -i "YOUR_KEY.pem" -L 5000:127.0.0.1:5000 ubuntu@YOUR_EC2_PUBLIC_IP
```

Then browse to `http://localhost:5000`.

## Useful API endpoints
- `GET /health`
- `GET /api/v1/dashboard/stats`
- `GET, POST /api/v1/products`
- `PATCH, DELETE /api/v1/products/<id>`
- `GET, POST /api/v1/customers`
- `GET, POST /api/v1/orders`
- `GET /api/v1/orders/<id>`
- `PATCH /api/v1/orders/<id>/status`

## Important data safety
- PostgreSQL data is stored in the `retailops_data` named volume.
- `docker compose down` stops/removes containers but preserves the volume.
- `docker compose down -v` deletes the database volume and all database data. Do not use it unless you intentionally want to erase the database.
- Do not commit `.env` to GitHub. `.gitignore` excludes it.

## Stop / restart
```bash
docker compose stop
docker compose start
```

## Troubleshooting
```bash
docker compose ps
docker compose logs --tail=100 app
docker compose logs --tail=100 db
docker compose exec db pg_isready -U "$DB_USER" -d "$DB_NAME"
```

This is a portfolio/demo application, not a hardened public production ERP. Before public exposure, add authentication/authorization, HTTPS/reverse proxy, backups, rate limiting, and secret management.
