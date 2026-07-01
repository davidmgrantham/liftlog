#!/usr/bin/env python3
"""
LiftLog local server
Self-hosted workout, nutrition, and periodization tracker.
All data stored in liftlog.db (SQLite). Zero pip dependencies.
"""

import sqlite3, json, os, sys, uuid, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse
from datetime import datetime, date

DB_PATH   = os.path.join(os.path.dirname(__file__), "liftlog.db")
HTML_PATH = os.path.join(os.path.dirname(__file__), "liftlog.html")
PORT      = 8000

DEFAULT_EXERCISES = [
    ("Back","Lat Pull Down","Compound"),("Back","Bent Over Row","Compound"),
    ("Back","Seated Cable Row","Compound"),("Back","Deadlift","Compound"),
    ("Back","Single-Arm DB Row","Isolation"),("Chest","Bench Press","Compound"),
    ("Chest","Incline DB Press","Compound"),("Chest","Cable Fly","Isolation"),
    ("Legs","Squat","Compound"),("Legs","Leg Press","Compound"),
    ("Legs","Romanian Deadlift","Compound"),("Legs","Leg Extension","Isolation"),
    ("Shoulders","Overhead Press","Compound"),("Shoulders","Lateral Raise","Isolation"),
    ("Biceps","Barbell Curl","Isolation"),("Biceps","Hammer Curl","Isolation"),
    ("Triceps","Tricep Pushdown","Isolation"),("Triceps","Skull Crusher","Isolation"),
    ("Core","Plank","Isolation"),("Cardio","Treadmill Run","Cardio"),
]

DEFAULT_FOODS = [
    ("Chicken Breast (cooked)","per oz",47,8.9,0,1.0,"oz"),
    ("White Rice (cooked)","per cup",205,4.3,45,0.4,"cup"),
    ("Brown Rice (cooked)","per cup",216,5,45,1.8,"cup"),
    ("Egg (whole)","per egg",72,6.3,0.4,4.8,"item"),
    ("Egg White","per egg white",17,3.6,0.2,0.1,"item"),
    ("Greek Yogurt (plain, nonfat)","per cup",130,23,9,0.7,"cup"),
    ("Oats (dry)","per cup",307,11,55,5.3,"cup"),
    ("Banana","per banana",105,1.3,27,0.4,"item"),
    ("Apple","per apple",95,0.5,25,0.3,"item"),
    ("Almonds","per oz",164,6,6,14,"oz"),
    ("Peanut Butter","per tbsp",94,4,3.5,8,"tbsp"),
    ("Whey Protein","per scoop",120,24,3,1.5,"item"),
    ("Salmon (cooked)","per oz",58,6.2,0,3.7,"oz"),
    ("Ground Beef 90/10 (cooked)","per oz",50,5.7,0,2.8,"oz"),
    ("Broccoli (cooked)","per cup",55,3.7,11,0.6,"cup"),
    ("Sweet Potato (baked)","per potato",103,2.3,24,0.2,"item"),
    ("Whole Wheat Bread","per slice",81,4,14,1.1,"item"),
    ("Avocado","per half",120,1.5,6,11,"item"),
    ("Milk (2%)","per cup",122,8,12,5,"cup"),
    ("Olive Oil","per tbsp",119,0,0,14,"tbsp"),
    ("Black Beans (cooked)","per cup",227,15,41,0.9,"cup"),
    ("Tuna (canned, in water)","per can",128,29,0,0.8,"item"),
    ("Quinoa (cooked)","per cup",222,8,39,3.6,"cup"),
    ("Cottage Cheese (low fat)","per cup",163,28,6,2.3,"cup"),
    ("Protein Bar (generic)","per bar",200,20,22,7,"item"),
]

# ── Database ────────────────────────────────────────────────────────────────

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con

def _cols(cur, table):
    """Return set of column names for a table."""
    return {r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}

def init_db():
    con = get_db()
    cur = con.cursor()

    # ── exercises ────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS exercises (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        body_part TEXT NOT NULL,
        name TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL DEFAULT 'Compound',
        youtube_url TEXT DEFAULT '')""")
    if "youtube_url" not in _cols(cur, "exercises"):
        cur.execute("ALTER TABLE exercises ADD COLUMN youtube_url TEXT DEFAULT ''")
        print("  DB: added youtube_url to exercises")

    # ── history ──────────────────────────────────────────────────────────
    hist_cols = _cols(cur, "history")
    if not hist_cols:
        cur.execute("""CREATE TABLE history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL, exercise TEXT NOT NULL, body_part TEXT NOT NULL,
            set_number INTEGER NOT NULL DEFAULT 1,
            reps INTEGER NOT NULL DEFAULT 0, weight REAL NOT NULL DEFAULT 0,
            notes TEXT DEFAULT '', logged_at TEXT DEFAULT '',
            volume INTEGER GENERATED ALWAYS AS (reps * weight) STORED)""")
        print("  DB: created history")
    elif "sets" in hist_cols and "set_number" not in hist_cols:
        # Migrate from old single-row-per-session schema to per-set
        print("  DB: migrating history to per-set schema…")
        cur.execute("ALTER TABLE history RENAME TO history_v2")
        cur.execute("""CREATE TABLE history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL, exercise TEXT NOT NULL, body_part TEXT NOT NULL,
            set_number INTEGER NOT NULL DEFAULT 1,
            reps INTEGER NOT NULL DEFAULT 0, weight REAL NOT NULL DEFAULT 0,
            notes TEXT DEFAULT '', logged_at TEXT DEFAULT '',
            volume INTEGER GENERATED ALWAYS AS (reps * weight) STORED)""")
        old = cur.execute("SELECT date,exercise,body_part,sets,reps,weight,notes FROM history_v2").fetchall()
        migrated = 0
        for r in old:
            n = max(int(r["sets"]) if r["sets"] else 1, 1)
            for s in range(1, n+1):
                cur.execute(
                    "INSERT INTO history(date,exercise,body_part,set_number,reps,weight,notes) VALUES(?,?,?,?,?,?,?)",
                    (r["date"],r["exercise"],r["body_part"],s,
                     int(r["reps"] or 0),float(r["weight"] or 0),r["notes"] or ""))
                migrated += 1
        print(f"  DB: migrated {len(old)} rows → {migrated} set rows")
    else:
        if "logged_at" not in hist_cols:
            cur.execute("ALTER TABLE history ADD COLUMN logged_at TEXT DEFAULT ''")
            print("  DB: added logged_at to history")

    # ── bodyweight ───────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS bodyweight (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL UNIQUE,
        weight REAL NOT NULL,
        notes TEXT DEFAULT '')""")

    # ── water ────────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS water (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        amount_oz REAL NOT NULL,
        logged_at TEXT DEFAULT '')""")

    # ── foods ────────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS foods (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        serving_size TEXT NOT NULL DEFAULT '1 serving',
        calories REAL NOT NULL DEFAULT 0,
        protein REAL NOT NULL DEFAULT 0,
        carbs REAL NOT NULL DEFAULT 0,
        fat REAL NOT NULL DEFAULT 0)""")
    if "base_unit" not in _cols(cur, "foods"):
        cur.execute("ALTER TABLE foods ADD COLUMN base_unit TEXT DEFAULT 'serving'")
        print("  DB: added base_unit to foods")

    # ── meal_log ─────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS meal_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        food_id INTEGER NOT NULL,
        servings REAL NOT NULL DEFAULT 1,
        meal_type TEXT NOT NULL DEFAULT 'Snack',
        logged_at TEXT DEFAULT '')""")
    if "recipe_id" not in _cols(cur, "meal_log"):
        cur.execute("ALTER TABLE meal_log ADD COLUMN recipe_id INTEGER")
        print("  DB: added recipe_id to meal_log")

    # ── recipes ──────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS recipes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        servings_made REAL NOT NULL DEFAULT 1)""")

    cur.execute("""CREATE TABLE IF NOT EXISTS recipe_ingredients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipe_id INTEGER NOT NULL,
        food_id INTEGER NOT NULL,
        quantity REAL NOT NULL DEFAULT 1)""")

    # ── templates ────────────────────────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        template_id TEXT NOT NULL,
        name TEXT NOT NULL,
        exercise TEXT NOT NULL,
        body_part TEXT NOT NULL,
        set_number INTEGER NOT NULL DEFAULT 1,
        reps INTEGER NOT NULL DEFAULT 0,
        weight REAL NOT NULL DEFAULT 0)""")

    # ── programs (double progression) ────────────────────────────────────
    cur.execute("""CREATE TABLE IF NOT EXISTS programs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        weeks INTEGER NOT NULL DEFAULT 12,
        start_date TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        completed INTEGER NOT NULL DEFAULT 0,
        completed_date TEXT DEFAULT '')""")
    prog_cols = _cols(cur, "programs")
    if "completed" not in prog_cols:
        cur.execute("ALTER TABLE programs ADD COLUMN completed INTEGER NOT NULL DEFAULT 0")
        cur.execute("ALTER TABLE programs ADD COLUMN completed_date TEXT DEFAULT ''")
        print("  DB: added completed columns to programs")

    cur.execute("""CREATE TABLE IF NOT EXISTS program_exercises (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        program_id INTEGER NOT NULL,
        day_label TEXT NOT NULL DEFAULT 'Day 1',
        exercise TEXT NOT NULL,
        body_part TEXT NOT NULL DEFAULT '',
        sets INTEGER NOT NULL DEFAULT 3,
        rep_min INTEGER NOT NULL DEFAULT 8,
        rep_max INTEGER NOT NULL DEFAULT 12,
        start_weight REAL NOT NULL DEFAULT 45,
        weight_increment REAL NOT NULL DEFAULT 5,
        sort_order INTEGER NOT NULL DEFAULT 0)""")
    # Migrate old linear periodization schema if present
    pe_cols = _cols(cur, "program_exercises")
    if "week1_reps" in pe_cols:
        print("  DB: migrating program_exercises from linear to double-progression schema…")
        cur.execute("DROP TABLE IF EXISTS program_week_overrides")
        cur.execute("DROP TABLE IF EXISTS program_exercises")
        cur.execute("""CREATE TABLE program_exercises (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            program_id INTEGER NOT NULL,
            day_label TEXT NOT NULL DEFAULT 'Day 1',
            exercise TEXT NOT NULL,
            body_part TEXT NOT NULL DEFAULT '',
            sets INTEGER NOT NULL DEFAULT 3,
            rep_min INTEGER NOT NULL DEFAULT 8,
            rep_max INTEGER NOT NULL DEFAULT 12,
            start_weight REAL NOT NULL DEFAULT 45,
            weight_increment REAL NOT NULL DEFAULT 5,
            sort_order INTEGER NOT NULL DEFAULT 0)""")
        print("  DB: program_exercises rebuilt (old linear programs cleared)")

    # ── seed data ─────────────────────────────────────────────────────────
    if cur.execute("SELECT COUNT(*) FROM exercises").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO exercises(body_part,name,category) VALUES(?,?,?)",
            DEFAULT_EXERCISES)
        print("  DB: seeded exercises")

    if cur.execute("SELECT COUNT(*) FROM foods").fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO foods(name,serving_size,calories,protein,carbs,fat,base_unit) VALUES(?,?,?,?,?,?,?)",
            DEFAULT_FOODS)
        print("  DB: seeded foods")

    con.commit()
    con.close()

# ── Helpers ─────────────────────────────────────────────────────────────────

def rows_to_list(rows):
    return [dict(r) for r in rows]

def recipe_macros_per_serving(con, recipe_id, servings_made):
    """Compute total macros for a recipe divided by servings_made."""
    ings = con.execute(
        "SELECT ri.quantity,f.calories,f.protein,f.carbs,f.fat "
        "FROM recipe_ingredients ri JOIN foods f ON f.id=ri.food_id "
        "WHERE ri.recipe_id=?", (recipe_id,)).fetchall()
    total = {"calories":0,"protein":0,"carbs":0,"fat":0}
    for ing in ings:
        total["calories"] += ing["calories"] * ing["quantity"]
        total["protein"]  += ing["protein"]  * ing["quantity"]
        total["carbs"]    += ing["carbs"]    * ing["quantity"]
        total["fat"]      += ing["fat"]      * ing["quantity"]
    sm = servings_made or 1
    return {k: total[k]/sm for k in total}

# ── HTTP Handler ─────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"  {self.address_string()} {fmt%args}")

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",len(body))
        self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("Access-Control-Allow-Methods","GET,POST,PUT,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self):
        if not os.path.exists(HTML_PATH):
            self.send_error(404,"liftlog.html not found"); return
        with open(HTML_PATH,"rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",len(body))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length",0))
        return json.loads(self.rfile.read(n)) if n else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("Access-Control-Allow-Methods","GET,POST,PUT,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")
        self.end_headers()

    # ── GET ──────────────────────────────────────────────────────────────
    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/")

        if path in ("", "/", "/liftlog.html"):
            self.send_html()

        elif path == "/api/exercises":
            con = get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,body_part,name,category,youtube_url FROM exercises ORDER BY body_part,name").fetchall()))
            con.close()

        elif path == "/api/history":
            con = get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                "FROM history ORDER BY date ASC,exercise ASC,set_number ASC").fetchall()))
            con.close()

        elif path == "/api/bodyweight":
            con = get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,weight,notes FROM bodyweight ORDER BY date ASC").fetchall()))
            con.close()

        elif path == "/api/water":
            con = get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,amount_oz,logged_at FROM water ORDER BY date ASC,id ASC").fetchall()))
            con.close()

        elif path == "/api/foods":
            con = get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit "
                "FROM foods ORDER BY name ASC").fetchall()))
            con.close()

        elif path == "/api/recipes":
            con = get_db()
            recipes = con.execute(
                "SELECT id,name,servings_made FROM recipes ORDER BY name ASC").fetchall()
            ingredients = con.execute(
                "SELECT ri.recipe_id,ri.food_id,ri.quantity,"
                "f.name,f.serving_size,f.calories,f.protein,f.carbs,f.fat,f.base_unit "
                "FROM recipe_ingredients ri JOIN foods f ON f.id=ri.food_id "
                "ORDER BY ri.recipe_id,ri.id").fetchall()
            con.close()
            ing_by_recipe = {}
            for row in ingredients:
                ing_by_recipe.setdefault(row["recipe_id"],[]).append(dict(row))
            result = []
            for r in recipes:
                ings = ing_by_recipe.get(r["id"],[])
                total = {"calories":0,"protein":0,"carbs":0,"fat":0}
                for ing in ings:
                    for k in total: total[k] += ing[k] * ing["quantity"]
                sm = r["servings_made"] or 1
                result.append({
                    "id":r["id"],"name":r["name"],"servings_made":sm,
                    "ingredients":ings,
                    **{k:round(total[k]/sm,1) for k in total}})
            self.send_json(result)

        elif path == "/api/meals":
            con = get_db()
            food_rows = con.execute(
                "SELECT m.id,m.date,m.food_id,NULL as recipe_id,m.servings,m.meal_type,m.logged_at,"
                "f.name,f.serving_size,f.calories,f.protein,f.carbs,f.fat,f.base_unit "
                "FROM meal_log m JOIN foods f ON f.id=m.food_id "
                "WHERE m.recipe_id IS NULL").fetchall()
            recipe_rows = con.execute(
                "SELECT m.id,m.date,m.recipe_id,m.servings,m.meal_type,m.logged_at,r.name,r.servings_made "
                "FROM meal_log m JOIN recipes r ON r.id=m.recipe_id "
                "WHERE m.recipe_id IS NOT NULL").fetchall()
            # compute macros per serving for each recipe referenced
            seen_recipes = {}
            for rr in recipe_rows:
                rid = rr["recipe_id"]
                if rid not in seen_recipes:
                    seen_recipes[rid] = recipe_macros_per_serving(con, rid, rr["servings_made"])
            con.close()
            merged = [dict(r) for r in food_rows]
            for rr in recipe_rows:
                m = seen_recipes[rr["recipe_id"]]
                merged.append({
                    "id":rr["id"],"date":rr["date"],"food_id":None,"recipe_id":rr["recipe_id"],
                    "servings":rr["servings"],"meal_type":rr["meal_type"],"logged_at":rr["logged_at"],
                    "name":rr["name"],"serving_size":f"{rr['servings_made']} serving recipe",
                    **{k:round(m[k],1) for k in m}})
            merged.sort(key=lambda x:(x["date"],x["id"]))
            self.send_json(merged)

        elif path == "/api/templates":
            con = get_db()
            rows = con.execute(
                "SELECT id,template_id,name,exercise,body_part,set_number,reps,weight "
                "FROM templates ORDER BY template_id,exercise,set_number").fetchall()
            con.close()
            tmap = {}
            for r in rows:
                tid = r["template_id"]
                if tid not in tmap:
                    tmap[tid] = {"template_id":tid,"name":r["name"],"sets":[]}
                tmap[tid]["sets"].append({
                    "exercise":r["exercise"],"body_part":r["body_part"],
                    "set_number":r["set_number"],"reps":r["reps"],"weight":r["weight"]})
            self.send_json(list(tmap.values()))

        elif path.startswith("/api/programs"):
            parts = path.split("/")
            con = get_db()
            if len(parts) == 3:
                progs = con.execute(
                    "SELECT id,name,weeks,start_date,notes,completed,completed_date "
                    "FROM programs ORDER BY id DESC").fetchall()
                result = []
                for p in progs:
                    exs = con.execute(
                        "SELECT id,day_label,exercise,body_part,sets,"
                        "rep_min,rep_max,start_weight,weight_increment,sort_order "
                        "FROM program_exercises WHERE program_id=? "
                        "ORDER BY day_label,sort_order,id", (p["id"],)).fetchall()
                    result.append({**dict(p),"exercises":[dict(e) for e in exs]})
                con.close()
                self.send_json(result)
            else:
                con.close(); self.send_error(404)

        else:
            self.send_error(404)

    # ── POST ─────────────────────────────────────────────────────────────
    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        data = self.read_json()

        if path == "/api/exercises":
            bp  = (data.get("body_part") or "").strip()
            nm  = (data.get("name") or "").strip()
            cat = (data.get("category") or "Compound").strip()
            yt  = (data.get("youtube_url") or "").strip()
            if not bp or not nm:
                self.send_json({"error":"body_part and name required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO exercises(body_part,name,category,youtube_url) VALUES(?,?,?,?)",
                    (bp,nm,cat,yt))
                new_id = cur.lastrowid; con.commit()
                row = con.execute(
                    "SELECT id,body_part,name,category,youtube_url FROM exercises WHERE id=?",
                    (new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"Exercise already exists"},409)

        elif path == "/api/history":
            entries = data if isinstance(data,list) else [data]
            con = get_db(); inserted = []
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for e in entries:
                cur = con.execute(
                    "INSERT INTO history(date,exercise,body_part,set_number,reps,weight,notes,logged_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (e.get("date",""),e.get("exercise",""),e.get("body_part",""),
                     int(e.get("set_number",1)),int(e.get("reps",0)),
                     float(e.get("weight",0)),e.get("notes",""),
                     e.get("logged_at") or now_str))
                inserted.append(cur.lastrowid)
            con.commit()
            rows = con.execute(
                f"SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                f"FROM history WHERE id IN ({','.join('?'*len(inserted))})",
                inserted).fetchall()
            con.close(); self.send_json(rows_to_list(rows),201)

        elif path == "/api/bodyweight":
            dt = (data.get("date") or "").strip()
            wt = data.get("weight")
            if not dt or wt is None:
                self.send_json({"error":"date and weight required"},400); return
            try:
                con = get_db()
                con.execute(
                    "INSERT INTO bodyweight(date,weight,notes) VALUES(?,?,?) "
                    "ON CONFLICT(date) DO UPDATE SET weight=excluded.weight,notes=excluded.notes",
                    (dt,float(wt),data.get("notes","")))
                con.commit()
                row = con.execute(
                    "SELECT id,date,weight,notes FROM bodyweight WHERE date=?",
                    (dt,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        elif path == "/api/water":
            dt  = (data.get("date") or "").strip()
            amt = data.get("amount_oz")
            if not dt or amt is None:
                self.send_json({"error":"date and amount_oz required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO water(date,amount_oz,logged_at) VALUES(?,?,?)",
                    (dt,float(amt),datetime.now().strftime("%H:%M:%S")))
                new_id = cur.lastrowid; con.commit()
                row = con.execute(
                    "SELECT id,date,amount_oz,logged_at FROM water WHERE id=?",
                    (new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        elif path == "/api/foods":
            name = (data.get("name") or "").strip()
            if not name:
                self.send_json({"error":"name required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO foods(name,serving_size,calories,protein,carbs,fat,base_unit) VALUES(?,?,?,?,?,?,?)",
                    (name,
                     (data.get("serving_size") or "1 serving").strip(),
                     float(data.get("calories",0)),float(data.get("protein",0)),
                     float(data.get("carbs",0)),float(data.get("fat",0)),
                     (data.get("base_unit") or "serving").strip()))
                new_id = cur.lastrowid; con.commit()
                row = con.execute(
                    "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit FROM foods WHERE id=?",
                    (new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"A food with this name already exists"},409)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        elif path == "/api/meals":
            dt        = (data.get("date") or "").strip()
            food_id   = data.get("food_id")
            recipe_id = data.get("recipe_id")
            servings  = data.get("servings",1)
            if not dt or (food_id is None and recipe_id is None):
                self.send_json({"error":"date and food_id or recipe_id required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO meal_log(date,food_id,recipe_id,servings,meal_type,logged_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (dt,
                     int(food_id) if food_id is not None else 0,
                     int(recipe_id) if recipe_id is not None else None,
                     float(servings),
                     (data.get("meal_type") or "Snack").strip(),
                     datetime.now().strftime("%H:%M:%S")))
                new_id = cur.lastrowid; con.commit(); con.close()
                self.send_json({"id":new_id,"date":dt,"food_id":food_id,
                    "recipe_id":recipe_id,"servings":float(servings),
                    "meal_type":data.get("meal_type") or "Snack"},201)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        elif path == "/api/recipes":
            name         = (data.get("name") or "").strip()
            servings_made = data.get("servings_made",1)
            ingredients  = data.get("ingredients",[])
            if not name or not ingredients:
                self.send_json({"error":"name and at least one ingredient required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO recipes(name,servings_made) VALUES(?,?)",
                    (name,float(servings_made) or 1))
                new_id = cur.lastrowid
                for ing in ingredients:
                    con.execute(
                        "INSERT INTO recipe_ingredients(recipe_id,food_id,quantity) VALUES(?,?,?)",
                        (new_id,int(ing["food_id"]),float(ing.get("quantity",1))))
                con.commit(); con.close()
                self.send_json({"id":new_id,"name":name},201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"A recipe with this name already exists"},409)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        elif path == "/api/templates":
            name = (data.get("name") or "").strip()
            sets = data.get("sets",[])
            if not name or not sets:
                self.send_json({"error":"name and sets required"},400); return
            tid = str(uuid.uuid4())[:8]
            con = get_db()
            for s in sets:
                con.execute(
                    "INSERT INTO templates(template_id,name,exercise,body_part,set_number,reps,weight) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (tid,name,s.get("exercise",""),s.get("body_part",""),
                     int(s.get("set_number",1)),int(s.get("reps",0)),float(s.get("weight",0))))
            con.commit(); con.close()
            self.send_json({"template_id":tid,"name":name},201)

        elif path == "/api/programs":
            name = (data.get("name") or "").strip()
            if not name:
                self.send_json({"error":"name required"},400); return
            try:
                con = get_db()
                cur = con.execute(
                    "INSERT INTO programs(name,weeks,start_date,notes) VALUES(?,?,?,?)",
                    (name,int(data.get("weeks",12)),
                     (data.get("start_date") or "").strip(),
                     (data.get("notes") or "").strip()))
                prog_id = cur.lastrowid
                for i,ex in enumerate(data.get("exercises",[])):
                    con.execute(
                        "INSERT INTO program_exercises"
                        "(program_id,day_label,exercise,body_part,sets,"
                        "rep_min,rep_max,start_weight,weight_increment,sort_order)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (prog_id,
                         (ex.get("day_label") or "Day 1").strip(),
                         (ex.get("exercise") or "").strip(),
                         (ex.get("body_part") or "").strip(),
                         int(ex.get("sets",3)),
                         int(ex.get("rep_min",8)),
                         int(ex.get("rep_max",12)),
                         float(ex.get("start_weight",45)),
                         float(ex.get("weight_increment",5)),
                         i))
                con.commit(); con.close()
                self.send_json({"id":prog_id,"name":name},201)
            except Exception as e:
                self.send_json({"error":str(e)},500)

        else:
            self.send_error(404)

    # ── PATCH ────────────────────────────────────────────────────────────
    def do_PATCH(self):
        path  = urlparse(self.path).path.rstrip("/")
        parts = path.split("/")
        data  = self.read_json()

        if len(parts) != 4 or parts[1] != "api":
            self.send_error(404); return
        table, row_id_str = parts[2], parts[3]
        try: row_id = int(row_id_str)
        except ValueError: self.send_json({"error":"Invalid ID"},400); return

        if table == "exercises":
            yt = (data.get("youtube_url") or "").strip()
            con = get_db()
            con.execute("UPDATE exercises SET youtube_url=? WHERE id=?",(yt,row_id))
            con.commit()
            row = con.execute(
                "SELECT id,body_part,name,category,youtube_url FROM exercises WHERE id=?",
                (row_id,)).fetchone()
            con.close(); self.send_json(dict(row))

        elif table == "history":
            con = get_db()
            existing = con.execute("SELECT * FROM history WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Set not found"},404); return
            con.execute(
                "UPDATE history SET date=?,reps=?,weight=?,notes=? WHERE id=?",
                (data.get("date",existing["date"]),
                 int(data.get("reps",existing["reps"])),
                 float(data.get("weight",existing["weight"])),
                 data.get("notes",existing["notes"]),
                 row_id))
            con.commit()
            row = con.execute(
                "SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                "FROM history WHERE id=?", (row_id,)).fetchone()
            con.close(); self.send_json(dict(row))

        elif table == "foods":
            con = get_db()
            existing = con.execute("SELECT * FROM foods WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Food not found"},404); return
            try:
                con.execute(
                    "UPDATE foods SET name=?,serving_size=?,calories=?,protein=?,carbs=?,fat=?,base_unit=? "
                    "WHERE id=?",
                    ((data.get("name") or existing["name"]).strip(),
                     (data.get("serving_size") or existing["serving_size"]).strip(),
                     float(data.get("calories",existing["calories"])),
                     float(data.get("protein",existing["protein"])),
                     float(data.get("carbs",existing["carbs"])),
                     float(data.get("fat",existing["fat"])),
                     (data.get("base_unit") or existing["base_unit"] or "serving").strip(),
                     row_id))
                con.commit()
                row = con.execute(
                    "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit FROM foods WHERE id=?",
                    (row_id,)).fetchone()
                con.close(); self.send_json(dict(row))
            except sqlite3.IntegrityError:
                con.close()
                self.send_json({"error":"A food with this name already exists"},409)

        elif table == "programs":
            con = get_db()
            existing = con.execute("SELECT * FROM programs WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Program not found"},404); return
            completed = int(data.get("completed",existing["completed"]))
            completed_date = (data.get("completed_date") or
                (date.today().isoformat() if completed else existing["completed_date"] or ""))
            con.execute(
                "UPDATE programs SET completed=?,completed_date=? WHERE id=?",
                (completed,completed_date,row_id))
            con.commit()
            row = con.execute(
                "SELECT id,name,weeks,start_date,notes,completed,completed_date FROM programs WHERE id=?",
                (row_id,)).fetchone()
            con.close(); self.send_json(dict(row))

        else:
            self.send_error(404)

    # ── DELETE ───────────────────────────────────────────────────────────
    def do_DELETE(self):
        path  = urlparse(self.path).path.rstrip("/")
        parts = path.split("/")

        if len(parts) < 4 or parts[1] != "api":
            self.send_error(404); return
        table = parts[2]

        # DELETE /api/history/session/<date>/<exercise>
        if table == "history" and len(parts) == 6 and parts[3] == "session":
            dt = parts[4]; ex = urllib.parse.unquote(parts[5])
            con = get_db()
            con.execute("DELETE FROM history WHERE date=? AND exercise=?",(dt,ex))
            con.commit(); con.close()
            self.send_json({"deleted":f"{dt}/{ex}"})

        elif len(parts) == 4:
            row_id_str = parts[3]
            try: row_id = int(row_id_str) if table != "templates" else None
            except ValueError: self.send_json({"error":"Invalid ID"},400); return

            con = get_db()
            if table == "templates":
                con.execute("DELETE FROM templates WHERE template_id=?",(row_id_str,))
            elif table in ("exercises","history","bodyweight","water","foods"):
                con.execute(f"DELETE FROM {table} WHERE id=?",(row_id,))
            elif table == "meals":
                con.execute("DELETE FROM meal_log WHERE id=?",(row_id,))
            elif table == "recipes":
                con.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?",(row_id,))
                con.execute("DELETE FROM recipes WHERE id=?",(row_id,))
            elif table == "programs":
                con.execute("DELETE FROM program_exercises WHERE program_id=?",(row_id,))
                con.execute("DELETE FROM programs WHERE id=?",(row_id,))
            else:
                con.close(); self.send_error(404); return
            con.commit(); con.close()
            self.send_json({"deleted":row_id or row_id_str})

        else:
            self.send_error(404)

# ── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    try:
        local_ip = os.popen("hostname -I 2>/dev/null").read().split()[0]
    except Exception:
        local_ip = "localhost"
    print(f"\n  🏋️  LiftLog server running")
    print(f"  Local:   http://localhost:{PORT}/liftlog.html")
    print(f"  Network: http://{local_ip}:{PORT}/liftlog.html")
    print(f"  DB:      {DB_PATH}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server stopped.")
        sys.exit(0)
