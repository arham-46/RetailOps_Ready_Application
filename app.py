import os
import time
from decimal import Decimal, InvalidOperation
from flask import Flask, jsonify, request, render_template_string
import psycopg
from psycopg.rows import dict_row

app = Flask(__name__)

DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "retailops")
DB_USER = os.getenv("DB_USER", "retailops_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "change-this-password")
def connect():
    return psycopg.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
        row_factory=dict_row, connect_timeout=5
    )

def init_db():
    statements = [
        """CREATE TABLE IF NOT EXISTS products (
            id BIGSERIAL PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            sku VARCHAR(80) UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            price NUMERIC(12,2) NOT NULL CHECK (price >= 0),
            quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS customers (
            id BIGSERIAL PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            email VARCHAR(254) UNIQUE,
            phone VARCHAR(50) NOT NULL DEFAULT '',
            address TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS orders (
            id BIGSERIAL PRIMARY KEY,
            customer_id BIGINT NOT NULL REFERENCES customers(id),
            status VARCHAR(20) NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','processing','completed','cancelled')),
            total_amount NUMERIC(12,2) NOT NULL CHECK (total_amount >= 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""",
        """CREATE TABLE IF NOT EXISTS order_items (
            id BIGSERIAL PRIMARY KEY,
            order_id BIGINT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
            product_id BIGINT NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            unit_price NUMERIC(12,2) NOT NULL CHECK (unit_price >= 0)
        )"""
    ]
    last_error = None
    for attempt in range(30):
        try:
            with connect() as conn:
                with conn.cursor() as cur:
                    for sql in statements:
                        cur.execute(sql)
                    cur.execute("SELECT COUNT(*) AS n FROM products")
                    if cur.fetchone()["n"] == 0:
                        cur.execute(
                            """INSERT INTO products (name, sku, description, price, quantity)
                               VALUES (%s,%s,%s,%s,%s), (%s,%s,%s,%s,%s), (%s,%s,%s,%s,%s)
                               ON CONFLICT (sku) DO NOTHING""",
                            ("Wireless Mouse","ACC-001","Ergonomic wireless mouse",18.99,45,
                             "Mechanical Keyboard","ACC-002","Compact mechanical keyboard",59.00,18,
                             "27-inch Monitor","DIS-001","Full HD office monitor",169.50,8)
                        )
            return
        except Exception as exc:
            last_error = exc
            time.sleep(2)
    raise RuntimeError(f"Database initialization failed: {last_error}")

def fail(message, status=400):
    return jsonify({"error": message}), status

def as_int(value, field, minimum=0):
    try:
        number = int(value)
        if str(value).strip() != str(number) and not isinstance(value, int):
            # Accept numeric strings such as "03", reject decimals.
            if not str(value).strip().isdigit():
                raise ValueError()
        if number < minimum:
            raise ValueError()
        return number
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be an integer greater than or equal to {minimum}")

def as_money(value, field="price"):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0:
            raise InvalidOperation()
        return number.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a valid non-negative amount")

@app.get("/")
def home():
    return render_template_string(HTML)

@app.get("/health")
def health():
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
        return jsonify({"status":"healthy","database":"connected"})
    except Exception:
        return jsonify({"status":"unhealthy","database":"disconnected"}), 503

@app.get("/api/v1/products")
def list_products():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    return jsonify(rows)

@app.post("/api/v1/products")
def create_product():
    data = request.get_json(silent=True) or {}
    try:
        name = str(data.get("name","")).strip()
        if not name: raise ValueError("Product name is required")
        price = as_money(data.get("price"))
        quantity = as_int(data.get("quantity",0), "quantity")
        with connect() as conn:
            row = conn.execute(
                """INSERT INTO products(name,sku,description,price,quantity)
                   VALUES(%s,%s,%s,%s,%s) RETURNING *""",
                (name, (data.get("sku") or "").strip() or None,
                 str(data.get("description","")).strip(), price, quantity)
            ).fetchone()
        return jsonify(row), 201
    except ValueError as exc: return fail(str(exc))
    except psycopg.errors.UniqueViolation: return fail("That SKU is already in use", 409)

@app.patch("/api/v1/products/<int:product_id>")
def update_product(product_id):
    data = request.get_json(silent=True) or {}
    allowed = {"name","sku","description","price","quantity"}
    if not data or not set(data).issubset(allowed): return fail("Provide valid product fields")
    try:
        with connect() as conn:
            current = conn.execute("SELECT * FROM products WHERE id=%s", (product_id,)).fetchone()
            if not current: return fail("Product not found",404)
            values = {
                "name": str(data.get("name",current["name"])).strip(),
                "sku": (data.get("sku",current["sku"]) or None),
                "description": str(data.get("description",current["description"])).strip(),
                "price": as_money(data.get("price",current["price"])),
                "quantity": as_int(data.get("quantity",current["quantity"]),"quantity")
            }
            if not values["name"]: return fail("Product name is required")
            row = conn.execute(
                """UPDATE products SET name=%s,sku=%s,description=%s,price=%s,quantity=%s
                   WHERE id=%s RETURNING *""",
                (values["name"],values["sku"],values["description"],values["price"],values["quantity"],product_id)
            ).fetchone()
        return jsonify(row)
    except ValueError as exc: return fail(str(exc))
    except psycopg.errors.UniqueViolation: return fail("That SKU is already in use",409)

@app.delete("/api/v1/products/<int:product_id>")
def delete_product(product_id):
    try:
        with connect() as conn:
            conn.execute("DELETE FROM products WHERE id=%s", (product_id,))
        return jsonify({"message":"Product deleted"})
    except psycopg.errors.ForeignKeyViolation:
        return fail("This product is referenced by order history and cannot be deleted",409)

@app.get("/api/v1/customers")
def list_customers():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM customers ORDER BY id DESC").fetchall()
    return jsonify(rows)

@app.post("/api/v1/customers")
def create_customer():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name","")).strip()
    if not name: return fail("Customer name is required")
    try:
        with connect() as conn:
            row = conn.execute(
                """INSERT INTO customers(name,email,phone,address) VALUES(%s,%s,%s,%s)
                   RETURNING *""",
                (name,(data.get("email") or "").strip() or None,
                 str(data.get("phone","")).strip(),str(data.get("address","")).strip())
            ).fetchone()
        return jsonify(row),201
    except psycopg.errors.UniqueViolation: return fail("That email is already registered",409)

@app.get("/api/v1/orders")
def list_orders():
    with connect() as conn:
        rows = conn.execute(
            """SELECT o.*, c.name AS customer_name,
                      (SELECT COUNT(*) FROM order_items i WHERE i.order_id=o.id) AS item_count
               FROM orders o JOIN customers c ON c.id=o.customer_id
               ORDER BY o.id DESC"""
        ).fetchall()
    return jsonify(rows)

@app.post("/api/v1/orders")
def create_order():
    data = request.get_json(silent=True) or {}
    try:
        customer_id = as_int(data.get("customer_id"),"customer_id",1)
        items = data.get("items")
        if not isinstance(items,list) or not items: raise ValueError("Add at least one order item")
        quantities = {}
        for item in items:
            pid = as_int(item.get("product_id"),"product_id",1)
            qty = as_int(item.get("quantity"),"item quantity",1)
            quantities[pid] = quantities.get(pid,0) + qty
        with connect() as conn:
            if not conn.execute("SELECT id FROM customers WHERE id=%s",(customer_id,)).fetchone():
                return fail("Customer not found",404)
            product_rows = {}
            for pid in sorted(quantities):
                product = conn.execute("SELECT * FROM products WHERE id=%s FOR UPDATE",(pid,)).fetchone()
                if not product: raise ValueError(f"Product {pid} was not found")
                if product["quantity"] < quantities[pid]:
                    raise ValueError(f"Insufficient stock for {product['name']}")
                product_rows[pid] = product
            total = Decimal("0.00")
            for pid,qty in quantities.items():
                total += product_rows[pid]["price"] * qty
            order = conn.execute(
                "INSERT INTO orders(customer_id,total_amount) VALUES(%s,%s) RETURNING *",
                (customer_id,total)
            ).fetchone()
            for pid,qty in quantities.items():
                product = product_rows[pid]
                conn.execute("UPDATE products SET quantity=quantity-%s WHERE id=%s",(qty,pid))
                conn.execute(
                    "INSERT INTO order_items(order_id,product_id,quantity,unit_price) VALUES(%s,%s,%s,%s)",
                    (order["id"],pid,qty,product["price"])
                )
        return jsonify(order),201
    except ValueError as exc: return fail(str(exc))
    except (TypeError, AttributeError): return fail("Invalid order payload")

@app.patch("/api/v1/orders/<int:order_id>/status")
def update_order_status(order_id):
    data = request.get_json(silent=True) or {}
    new_status = data.get("status")
    valid = {"pending","processing","completed","cancelled"}
    if new_status not in valid: return fail("Status must be pending, processing, completed or cancelled")
    with connect() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=%s FOR UPDATE",(order_id,)).fetchone()
        if not order: return fail("Order not found",404)
        old_status = order["status"]
        if old_status == "cancelled" and new_status != "cancelled":
            return fail("Cancelled orders cannot be reopened",409)
        if old_status != "cancelled" and new_status == "cancelled":
            items = conn.execute("SELECT product_id,quantity FROM order_items WHERE order_id=%s",(order_id,)).fetchall()
            for item in items:
                conn.execute("UPDATE products SET quantity=quantity+%s WHERE id=%s",(item["quantity"],item["product_id"]))
        row = conn.execute("UPDATE orders SET status=%s WHERE id=%s RETURNING *",(new_status,order_id)).fetchone()
    return jsonify(row)

@app.get("/api/v1/orders/<int:order_id>")
def order_detail(order_id):
    with connect() as conn:
        order = conn.execute(
            """SELECT o.*,c.name AS customer_name FROM orders o
               JOIN customers c ON c.id=o.customer_id WHERE o.id=%s""",(order_id,)
        ).fetchone()
        if not order: return fail("Order not found",404)
        items = conn.execute(
            """SELECT i.*,p.name AS product_name FROM order_items i
               JOIN products p ON p.id=i.product_id WHERE i.order_id=%s""",(order_id,)
        ).fetchall()
    order["items"] = items
    return jsonify(order)

@app.get("/api/v1/dashboard/stats")
def dashboard_stats():
    with connect() as conn:
        stats = conn.execute(
            """SELECT
               (SELECT COUNT(*) FROM products) AS products,
               (SELECT COUNT(*) FROM customers) AS customers,
               (SELECT COUNT(*) FROM orders) AS orders,
               (SELECT COALESCE(SUM(total_amount),0) FROM orders WHERE status <> 'cancelled') AS revenue,
               (SELECT COALESCE(SUM(quantity),0) FROM products) AS units_in_stock,
               (SELECT COUNT(*) FROM products WHERE quantity <= 10) AS low_stock"""
        ).fetchone()
        recent = conn.execute(
            """SELECT o.id,o.status,o.total_amount,o.created_at,c.name AS customer_name
               FROM orders o JOIN customers c ON c.id=o.customer_id
               ORDER BY o.id DESC LIMIT 6"""
        ).fetchall()
    return jsonify({"stats":stats,"recent_orders":recent})

HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RetailOps | Operations Dashboard</title>
<style>
:root{--navy:#111c35;--blue:#4768e8;--bg:#f4f6fb;--ink:#1e293b;--muted:#718096;--line:#e7ebf3;--green:#159b72}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px Inter,system-ui,Arial,sans-serif}
.layout{display:flex;min-height:100vh}.side{width:235px;background:var(--navy);color:#fff;padding:26px 18px;flex-shrink:0}
.brand{font-size:21px;font-weight:800;letter-spacing:-.6px;margin:0 10px 5px}.brand span{color:#8da5ff}.subbrand{color:#aab6ce;font-size:11px;margin:0 10px 38px}
.navlabel{color:#8190ad;font-size:10px;font-weight:700;letter-spacing:1.3px;margin:22px 10px 9px}
.nav button{width:100%;border:0;background:transparent;color:#bdc8dd;text-align:left;padding:12px 13px;border-radius:9px;margin:2px 0;cursor:pointer;font-size:13px}
.nav button.active,.nav button:hover{background:#263657;color:white}.main{flex:1;min-width:0;padding:30px 34px;max-width:1500px;margin:auto}
.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:27px;gap:15px}.eyebrow{color:var(--muted);font-size:12px}.top h1{font-size:25px;margin:3px 0 0;letter-spacing:-.7px}.live{background:#e7f7f1;color:#14845f;padding:8px 12px;border-radius:20px;font-size:11px;font-weight:700}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:15px;margin-bottom:22px}.card,.panel{background:white;border:1px solid var(--line);border-radius:13px;padding:19px;box-shadow:0 3px 12px #15234b08}
.card .label{font-size:12px;color:var(--muted)}.card .value{font-size:27px;font-weight:750;margin:9px 0 3px;letter-spacing:-.7px}.card .hint{font-size:11px;color:var(--muted)}
.panel{margin-bottom:18px}.panelhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:16px;gap:12px}.panel h2{font-size:15px;margin:0}.muted{color:var(--muted)}
.btn{border:0;border-radius:8px;padding:10px 14px;background:var(--blue);color:white;font-weight:650;cursor:pointer}.btn.secondary{background:#eef1ff;color:#405bd0}.btn.danger{background:#fff0f0;color:#c04444}.btn.small{padding:6px 9px;font-size:11px}
table{width:100%;border-collapse:collapse}th{text-align:left;color:#8490a4;font-size:10px;text-transform:uppercase;letter-spacing:.7px;padding:11px 9px;border-bottom:1px solid var(--line)}
td{padding:13px 9px;border-bottom:1px solid #f0f2f7;font-size:12px}tr:last-child td{border-bottom:0}.pill{border-radius:20px;padding:5px 8px;font-size:10px;font-weight:700;background:#edf1ff;color:#5064c8}.pill.completed{background:#e6f7ef;color:#14845f}.pill.cancelled{background:#fff0f0;color:#c04444}.pill.processing{background:#fff5df;color:#a36b08}
.toolbar{display:flex;gap:9px;align-items:center;flex-wrap:wrap}.search,input,select,textarea{border:1px solid #dfe4ed;border-radius:8px;padding:10px 11px;font:inherit;background:white;min-width:0}.search{min-width:210px}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.formgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.formgrid .wide{grid-column:1/-1}.formgrid label{display:flex;flex-direction:column;gap:6px;font-size:11px;color:var(--muted)}
.hidden{display:none!important}.empty{text-align:center;padding:28px;color:var(--muted)}.notice{padding:11px 14px;border-radius:8px;margin-bottom:15px;background:#eef3ff;color:#405bd0;font-size:12px}
.modalback{position:fixed;inset:0;background:#101a32a8;display:none;align-items:center;justify-content:center;padding:20px;z-index:5}.modalback.show{display:flex}.modal{background:white;border-radius:14px;padding:23px;width:min(520px,100%);max-height:90vh;overflow:auto}.modalhead{display:flex;justify-content:space-between;margin-bottom:17px}.modalhead h2{margin:0;font-size:17px}.x{border:0;background:#f0f2f7;border-radius:7px;padding:5px 10px;cursor:pointer}
@media(max-width:900px){.side{width:190px}.main{padding:23px 18px}.cards{grid-template-columns:repeat(2,1fr)}}
@media(max-width:620px){.layout{display:block}.side{width:100%;padding:15px}.subbrand{margin-bottom:12px}.nav{display:flex;overflow:auto}.navlabel{display:none}.nav button{white-space:nowrap;width:auto}.main{padding:18px 12px}.cards{gap:9px}.card{padding:14px}.card .value{font-size:22px}.grid2{grid-template-columns:1fr}.tablewrap{overflow:auto}table{min-width:620px}.top h1{font-size:21px}}
</style></head><body>
<div class="layout"><aside class="side"><div class="brand">Retail<span>Ops</span></div><div class="subbrand">INVENTORY & ORDER MANAGEMENT</div>
<div class="navlabel">WORKSPACE</div><nav class="nav">
<button class="active" data-page="overview">▦ &nbsp; Overview</button><button data-page="products">▣ &nbsp; Products</button>
<button data-page="customers">♙ &nbsp; Customers</button><button data-page="orders">▤ &nbsp; Orders</button></nav>
<div class="navlabel">SYSTEM</div><div style="font-size:11px;color:#9eabc4;padding:10px">● API connected<br><span style="padding-left:14px">PostgreSQL database</span></div>
</aside><main class="main"><header class="top"><div><div class="eyebrow">WORKSPACE / <span id="crumb">OVERVIEW</span></div><h1 id="pageTitle">Operations overview</h1></div><div class="live">● SYSTEM ONLINE</div></header>
<div id="alert" class="notice hidden"></div>
<section id="overviewPage"><div class="cards">
<div class="card"><div class="label">Total products</div><div class="value" id="sProducts">—</div><div class="hint">Product catalogue</div></div>
<div class="card"><div class="label">Customers</div><div class="value" id="sCustomers">—</div><div class="hint">Registered customers</div></div>
<div class="card"><div class="label">Orders</div><div class="value" id="sOrders">—</div><div class="hint">All-time orders</div></div>
<div class="card"><div class="label">Revenue</div><div class="value" id="sRevenue">—</div><div class="hint">Excluding cancelled orders</div></div></div>
<div class="grid2"><div class="panel"><div class="panelhead"><h2>Recent orders</h2><button class="btn secondary small" onclick="showPage('orders')">View all</button></div><div class="tablewrap"><table><thead><tr><th>Order</th><th>Customer</th><th>Status</th><th>Total</th></tr></thead><tbody id="recentRows"></tbody></table></div></div>
<div class="panel"><div class="panelhead"><h2>Inventory snapshot</h2><span class="muted" style="font-size:11px">Live stock</span></div><div style="display:flex;justify-content:space-between;padding:12px 0;border-bottom:1px solid var(--line)"><span class="muted">Units in stock</span><b id="sStock">—</b></div><div style="display:flex;justify-content:space-between;padding:12px 0"><span class="muted">Low-stock products (10 or less)</span><b id="sLow">—</b></div><button class="btn secondary small" style="margin-top:10px" onclick="showPage('products')">Manage inventory</button></div></div></section>
<section id="productsPage" class="hidden"><div class="panel"><div class="panelhead"><h2>Product catalogue</h2><div class="toolbar"><input class="search" id="productSearch" placeholder="Search products..." oninput="renderProducts()"><button class="btn" onclick="openProduct()">+ Add product</button></div></div><div class="tablewrap"><table><thead><tr><th>Product</th><th>SKU</th><th>Price</th><th>Stock</th><th>Created</th><th>Actions</th></tr></thead><tbody id="productRows"></tbody></table></div></div></section>
<section id="customersPage" class="hidden"><div class="panel"><div class="panelhead"><h2>Customer directory</h2><button class="btn" onclick="openCustomer()">+ Add customer</button></div><div class="tablewrap"><table><thead><tr><th>Customer</th><th>Email</th><th>Phone</th><th>Address</th><th>Joined</th></tr></thead><tbody id="customerRows"></tbody></table></div></div></section>
<section id="ordersPage" class="hidden"><div class="panel"><div class="panelhead"><h2>Order management</h2><button class="btn" onclick="openOrder()">+ Create order</button></div><div class="tablewrap"><table><thead><tr><th>Order</th><th>Customer</th><th>Items</th><th>Total</th><th>Status</th><th>Date</th><th>Update</th></tr></thead><tbody id="orderRows"></tbody></table></div></div></section>
</main></div>
<div class="modalback" id="modalback" onclick="if(event.target===this)closeModal()"><div class="modal"><div class="modalhead"><h2 id="modalTitle"></h2><button class="x" onclick="closeModal()">✕</button></div><div id="modalBody"></div></div></div>
<script>
const $=id=>document.getElementById(id);let products=[],customers=[],orders=[],editingProduct=null;
const money=n=>new Intl.NumberFormat('en-GB',{style:'currency',currency:'GBP'}).format(Number(n||0));
const date=s=>s?new Date(s).toLocaleDateString():'—';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url,opts={}){let r=await fetch(url,{headers:{'Content-Type':'application/json'},...opts});let d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d}
function alertMsg(m){$('alert').textContent=m;$('alert').classList.remove('hidden');setTimeout(()=>$('alert').classList.add('hidden'),4500)}
function showPage(p){['overview','products','customers','orders'].forEach(x=>$(x+'Page').classList.toggle('hidden',x!==p));document.querySelectorAll('.nav button').forEach(b=>b.classList.toggle('active',b.dataset.page===p));$('pageTitle').textContent={overview:'Operations overview',products:'Products & inventory',customers:'Customer directory',orders:'Order management'}[p];$('crumb').textContent=p.toUpperCase();loadPage(p)}
document.querySelectorAll('.nav button').forEach(b=>b.onclick=()=>showPage(b.dataset.page));
async function loadPage(p){try{if(p==='overview')await loadStats();if(p==='products'){products=await api('/api/v1/products');renderProducts()}if(p==='customers'){customers=await api('/api/v1/customers');renderCustomers()}if(p==='orders'){orders=await api('/api/v1/orders');renderOrders()}}catch(e){alertMsg(e.message)}}
async function loadStats(){let d=await api('/api/v1/dashboard/stats'),s=d.stats;$('sProducts').textContent=s.products;$('sCustomers').textContent=s.customers;$('sOrders').textContent=s.orders;$('sRevenue').textContent=money(s.revenue);$('sStock').textContent=s.units_in_stock;$('sLow').textContent=s.low_stock;$('recentRows').innerHTML=d.recent_orders.map(o=>`<tr><td>#${o.id}</td><td>${esc(o.customer_name)}</td><td><span class="pill ${o.status}">${o.status}</span></td><td>${money(o.total_amount)}</td></tr>`).join('')||'<tr><td colspan="4" class="empty">No orders yet</td></tr>'}
function renderProducts(){let q=($('productSearch')?.value||'').toLowerCase();$('productRows').innerHTML=products.filter(p=>(p.name+' '+(p.sku||'')).toLowerCase().includes(q)).map(p=>`<tr><td><b>${esc(p.name)}</b><br><span class="muted">${esc(p.description)}</span></td><td>${esc(p.sku||'—')}</td><td>${money(p.price)}</td><td><span class="pill ${p.quantity<=10?'processing':''}">${p.quantity}</span></td><td>${date(p.created_at)}</td><td><button class="btn secondary small" onclick="openProduct(${p.id})">Edit</button> <button class="btn danger small" onclick="removeProduct(${p.id})">Delete</button></td></tr>`).join('')||'<tr><td colspan="6" class="empty">No products found</td></tr>'}
function renderCustomers(){$('customerRows').innerHTML=customers.map(c=>`<tr><td><b>${esc(c.name)}</b></td><td>${esc(c.email||'—')}</td><td>${esc(c.phone||'—')}</td><td>${esc(c.address||'—')}</td><td>${date(c.created_at)}</td></tr>`).join('')||'<tr><td colspan="5" class="empty">No customers yet</td></tr>'}
function renderOrders(){$('orderRows').innerHTML=orders.map(o=>`<tr><td><b>#${o.id}</b></td><td>${esc(o.customer_name)}</td><td>${o.item_count}</td><td>${money(o.total_amount)}</td><td><span class="pill ${o.status}">${o.status}</span></td><td>${date(o.created_at)}</td><td><select onchange="changeStatus(${o.id},this.value)" ${o.status==='cancelled'?'disabled':''}><option value="${o.status}">${o.status}</option>${['pending','processing','completed','cancelled'].filter(x=>x!==o.status).map(x=>`<option value="${x}">${x}</option>`).join('')}</select></td></tr>`).join('')||'<tr><td colspan="7" class="empty">No orders yet</td></tr>'}
function modal(title,html){$('modalTitle').textContent=title;$('modalBody').innerHTML=html;$('modalback').classList.add('show')}function closeModal(){$('modalback').classList.remove('show')}
function openProduct(id){editingProduct=products.find(p=>p.id===id)||null;let p=editingProduct||{};modal(id?'Edit product':'Add product',`<form id="productForm" class="formgrid"><label class="wide">Product name<input name="name" required value="${esc(p.name||'')}"></label><label>SKU<input name="sku" value="${esc(p.sku||'')}"></label><label>Price (£)<input name="price" type="number" min="0" step=".01" required value="${p.price??''}"></label><label>Quantity<input name="quantity" type="number" min="0" step="1" required value="${p.quantity??0}"></label><label class="wide">Description<textarea name="description" rows="2">${esc(p.description||'')}</textarea></label><div class="wide"><button class="btn">Save product</button></div></form>`);$('productForm').onsubmit=async e=>{e.preventDefault();let f=Object.fromEntries(new FormData(e.target));try{await api(id?`/api/v1/products/${id}`:'/api/v1/products',{method:id?'PATCH':'POST',body:JSON.stringify(f)});closeModal();await loadPage('products');alertMsg('Product saved')}catch(x){alertMsg(x.message)}}}
async function removeProduct(id){if(!confirm('Delete this product?'))return;try{await api('/api/v1/products/'+id,{method:'DELETE'});await loadPage('products')}catch(e){alertMsg(e.message)}}
function openCustomer(){modal('Add customer',`<form id="customerForm" class="formgrid"><label class="wide">Full name<input name="name" required></label><label>Email<input name="email" type="email"></label><label>Phone<input name="phone"></label><label class="wide">Address<textarea name="address" rows="2"></textarea></label><div class="wide"><button class="btn">Save customer</button></div></form>`);$('customerForm').onsubmit=async e=>{e.preventDefault();try{await api('/api/v1/customers',{method:'POST',body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});closeModal();await loadPage('customers');alertMsg('Customer created')}catch(x){alertMsg(x.message)}}}
async function openOrder(){try{if(!customers.length)customers=await api('/api/v1/customers');if(!products.length)products=await api('/api/v1/products');if(!customers.length)throw Error('Add a customer before creating an order');if(!products.length)throw Error('Add a product before creating an order');modal('Create order',`<form id="orderForm" class="formgrid"><label class="wide">Customer<select name="customer_id" required>${customers.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select></label><label class="wide">Product<select id="orderProduct">${products.filter(p=>p.quantity>0).map(p=>`<option value="${p.id}">${esc(p.name)} — ${p.quantity} in stock (${money(p.price)})</option>`).join('')}</select></label><label>Quantity<input id="orderQty" type="number" min="1" value="1"></label><div style="align-self:end"><button type="button" class="btn secondary" id="addLine">Add item</button></div><div class="wide" id="orderLines" class="muted">No items added</div><div class="wide"><button class="btn">Create order</button></div></form>`);let lines=[];$('addLine').onclick=()=>{let pid=Number($('orderProduct').value),qty=Number($('orderQty').value),p=products.find(x=>x.id===pid);if(!p||qty<1||qty>p.quantity)return alertMsg('Choose a valid quantity within available stock');let old=lines.find(x=>x.product_id===pid);if(old)old.quantity+=qty;else lines.push({product_id:pid,quantity:qty});$('orderLines').innerHTML=lines.map(x=>{let p=products.find(y=>y.id===x.product_id);return `<div>${esc(p.name)} × ${x.quantity} — ${money(p.price*x.quantity)}</div>`}).join('')};$('orderForm').onsubmit=async e=>{e.preventDefault();if(!lines.length)return alertMsg('Add at least one item');try{await api('/api/v1/orders',{method:'POST',body:JSON.stringify({customer_id:Number(new FormData(e.target).get('customer_id')),items:lines})});closeModal();products=[];await loadPage('orders');alertMsg('Order created and inventory updated')}catch(x){alertMsg(x.message)}}}catch(e){alertMsg(e.message)}}
async function changeStatus(id,status){try{await api(`/api/v1/orders/${id}/status`,{method:'PATCH',body:JSON.stringify({status})});await loadPage('orders');alertMsg('Order status updated')}catch(e){alertMsg(e.message);await loadPage('orders')}}
showPage('overview');
</script></body></html>"""

# Gunicorn imports this module, so initialize the schema during application startup.
init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
