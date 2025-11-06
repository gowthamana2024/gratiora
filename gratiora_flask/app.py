from flask import Flask, render_template, request, redirect, url_for, flash, session, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3, os, datetime

APP_NAME = "Gratiora"
ALLOWED_EXTENSIONS = {"png","jpg","jpeg","gif"}

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret"
app.config["UPLOAD_FOLDER"] = os.path.join(os.path.dirname(__file__), "uploads")

# --------------- DB Helpers -----------------
def get_db():
    conn = sqlite3.connect(os.path.join(os.path.dirname(__file__), "gratiora.db"),)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        username TEXT UNIQUE NOT NULL,
        email TEXT UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT CHECK(role IN ('donor','ngo','volunteer','admin')) NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS food_items(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category TEXT,
        quantity INTEGER NOT NULL,
        unit TEXT DEFAULT 'servings',
        expiry TEXT NOT NULL,
        address TEXT,
        city TEXT,
        image_path TEXT,
        donor_id INTEGER NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (donor_id) REFERENCES users(id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS donations(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        food_id INTEGER NOT NULL,
        ngo_id INTEGER,
        volunteer_id INTEGER,
        status TEXT CHECK(status IN ('pending','accepted','picked_up','delivered','cancelled')) DEFAULT 'pending',
        notes TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (food_id) REFERENCES food_items(id) ON DELETE CASCADE,
        FOREIGN KEY (ngo_id) REFERENCES users(id),
        FOREIGN KEY (volunteer_id) REFERENCES users(id)
    )""")
    conn.commit()
    conn.close()

init_db()

# --------------- Auth helpers ---------------
def current_user():
    uid = session.get("user_id")
    if not uid: return None
    conn = get_db()
    cur = conn.execute("SELECT * FROM users WHERE id=?", (uid,))
    u = cur.fetchone()
    conn.close()
    return u

def login_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def role_required(*roles):
    from functools import wraps
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            u = current_user()
            if not u or u["role"] not in roles:
                flash("You do not have permission for this page.", "danger")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator

def allowed_file(filename):
    return "." in filename and filename.rsplit(".",1)[1].lower() in ALLOWED_EXTENSIONS

# --------------- Routes ---------------------
@app.route("/")
def home():
    return render_template("home.html", user=current_user(), app_name=APP_NAME)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        username = request.form["username"].strip().lower()
        email = request.form.get("email","").strip()
        role = request.form["role"]
        password = request.form["password"]
        hashv = generate_password_hash(password)
        try:
            conn = get_db()
            conn.execute("INSERT INTO users(name,username,email,password_hash,role) VALUES(?,?,?,?,?)",
                         (name,username,email,hashv,role))
            conn.commit()
            conn.close()
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError as e:
            flash("Username or email already exists.", "danger")
    return render_template("register.html", app_name=APP_NAME)

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip().lower()
        password = request.form["password"]
        conn = get_db()
        cur = conn.execute("SELECT * FROM users WHERE username=?", (username,))
        u = cur.fetchone()
        conn.close()
        if u and check_password_hash(u["password_hash"], password):
            session["user_id"] = u["id"]
            session["role"] = u["role"]
            flash(f"Welcome back, {u['name']}!", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid credentials.", "danger")
    return render_template("login.html", app_name=APP_NAME)

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "info")
    return redirect(url_for("home"))

@app.route("/dashboard")
@login_required
def dashboard():
    u = current_user()
    conn = get_db()
    data = {}
    if u["role"] == "donor":
        data["my_foods"] = conn.execute("SELECT * FROM food_items WHERE donor_id=? ORDER BY created_at DESC", (u["id"],)).fetchall()
    elif u["role"] == "ngo":
        data["pending_foods"] = conn.execute("""
            SELECT f.*, u.name as donor_name FROM food_items f
            JOIN users u ON u.id=f.donor_id
            WHERE f.id NOT IN (SELECT food_id FROM donations WHERE status!='cancelled')
            ORDER BY f.created_at DESC
        """).fetchall()
        data["my_donations"] = conn.execute("""
            SELECT d.*, f.name as food_name FROM donations d
            JOIN food_items f ON f.id=d.food_id
            WHERE d.ngo_id=? ORDER BY d.updated_at DESC
        """,(u["id"],)).fetchall()
    elif u["role"] == "volunteer":
        data["available"] = conn.execute("""
            SELECT d.*, f.name as food_name FROM donations d
            JOIN food_items f ON f.id=d.food_id
            WHERE d.status='accepted' AND (d.volunteer_id IS NULL OR d.volunteer_id=?)
        """,(u["id"],)).fetchall()
        data["mine"] = conn.execute("""
            SELECT d.*, f.name as food_name FROM donations d
            JOIN food_items f ON f.id=d.food_id
            WHERE d.volunteer_id=? ORDER BY d.updated_at DESC
        """,(u["id"],)).fetchall()
    else:
        # admin overview
        data["recent"] = conn.execute("SELECT * FROM donations ORDER BY updated_at DESC LIMIT 20").fetchall()
    conn.close()
    return render_template("dashboard.html", user=u, data=data, app_name=APP_NAME)

# ----- Donor: add food -----
@app.route("/donor/add", methods=["GET","POST"])
@login_required
@role_required("donor")
def donor_add():
    if request.method == "POST":
        name = request.form["name"]
        category = request.form.get("category","")
        quantity = int(request.form["quantity"])
        unit = request.form.get("unit","servings")
        expiry = request.form["expiry"]
        address = request.form.get("address","")
        city = request.form.get("city","")
        image_path = None
        file = request.files.get("image")
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            # avoid collisions
            filename = f"{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}_{filename}"
            save_to = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(save_to)
            image_path = filename
        conn = get_db()
        conn.execute("""INSERT INTO food_items(name,category,quantity,unit,expiry,address,city,image_path,donor_id)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
                     (name,category,quantity,unit,expiry,address,city,image_path, session["user_id"]))
        conn.commit()
        conn.close()
        flash("Food listed successfully!", "success")
        return redirect(url_for("dashboard"))
    return render_template("donor_add.html", user=current_user(), app_name=APP_NAME)

# ----- NGO: accept donation -----
@app.route("/ngo/accept/<int:food_id>", methods=["POST"])
@login_required
@role_required("ngo")
def ngo_accept(food_id):
    conn = get_db()
    # create donation if not existing
    existing = conn.execute("SELECT * FROM donations WHERE food_id=?", (food_id,)).fetchone()
    if existing:
        flash("This item already has a donation record.", "warning")
    else:
        conn.execute("INSERT INTO donations(food_id, ngo_id, status, notes) VALUES(?, ?, 'accepted', 'Accepted by NGO')",
                     (food_id, session["user_id"]))
        conn.commit()
        flash("Donation accepted. Waiting for volunteer.", "success")
    conn.close()
    return redirect(url_for("dashboard"))

# ----- Volunteer: self-assign / pickup / deliver -----
@app.route("/volunteer/claim/<int:donation_id>", methods=["POST"])
@login_required
@role_required("volunteer")
def volunteer_claim(donation_id):
    conn = get_db()
    conn.execute("UPDATE donations SET volunteer_id=?, status='picked_up', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (session["user_id"], donation_id))
    conn.commit()
    conn.close()
    flash("Donation marked as picked up.", "success")
    return redirect(url_for("dashboard"))

@app.route("/volunteer/deliver/<int:donation_id>", methods=["POST"])
@login_required
@role_required("volunteer")
def volunteer_deliver(donation_id):
    conn = get_db()
    conn.execute("UPDATE donations SET status='delivered', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (donation_id,))
    conn.commit()
    conn.close()
    flash("Donation delivered. Thank you!", "success")
    return redirect(url_for("dashboard"))

# Serve uploaded images
@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

if __name__ == "__main__":
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    app.run(debug=True)
