#!/usr/bin/env python3
"""
LiftLog local server — v4
New tables: bodyweight, templates
All existing data preserved via automatic migration.
"""

import sqlite3, json, os, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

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

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con

def init_db():
    con = get_db()
    cur = con.cursor()

    # exercises
    cur.execute("""CREATE TABLE IF NOT EXISTS exercises (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        body_part TEXT NOT NULL, name TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL DEFAULT 'Compound',
        youtube_url TEXT DEFAULT '')""")

    # migrate: add youtube_url if missing
    ex_cols = {r[1] for r in cur.execute("PRAGMA table_info(exercises)").fetchall()}
    if "youtube_url" not in ex_cols:
        cur.execute("ALTER TABLE exercises ADD COLUMN youtube_url TEXT DEFAULT ''")
        print("  DB: added youtube_url column to exercises")

    # history — detect and migrate old schemas
    cols = {r[1] for r in cur.execute("PRAGMA table_info(history)").fetchall()}
    if not cols:
        cur.execute("""CREATE TABLE history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL, exercise TEXT NOT NULL, body_part TEXT NOT NULL,
            set_number INTEGER NOT NULL DEFAULT 1,
            reps INTEGER NOT NULL DEFAULT 0, weight REAL NOT NULL DEFAULT 0,
            notes TEXT DEFAULT '', logged_at TEXT DEFAULT '',
            volume INTEGER GENERATED ALWAYS AS (reps * weight) STORED)""")
        print("  DB: created history table")
    elif "sets" in cols and "set_number" not in cols:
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
                cur.execute("INSERT INTO history(date,exercise,body_part,set_number,reps,weight,notes) VALUES(?,?,?,?,?,?,?)",
                    (r["date"],r["exercise"],r["body_part"],s,
                     int(r["reps"] or 0),float(r["weight"] or 0),r["notes"] or ""))
                migrated += 1
        print(f"  DB: migrated {len(old)} rows → {migrated} set rows")
    elif "logged_at" not in cols:
        cur.execute("ALTER TABLE history ADD COLUMN logged_at TEXT DEFAULT ''")
        print("  DB: added logged_at column to history (for duration/calorie tracking)")
    else:
        print("  DB: history schema ok")

    # bodyweight table (new in v4)
    cur.execute("""CREATE TABLE IF NOT EXISTS bodyweight (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL UNIQUE,
        weight REAL NOT NULL,
        notes TEXT DEFAULT '')""")

    # water table (new in v5) — multiple entries per day, summed in the app
    cur.execute("""CREATE TABLE IF NOT EXISTS water (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        amount_oz REAL NOT NULL,
        logged_at TEXT DEFAULT '')""")

    # foods table (new in v6) — a personal food database with macros per serving
    cur.execute("""CREATE TABLE IF NOT EXISTS foods (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        serving_size TEXT NOT NULL DEFAULT '1 serving',
        calories REAL NOT NULL DEFAULT 0,
        protein REAL NOT NULL DEFAULT 0,
        carbs REAL NOT NULL DEFAULT 0,
        fat REAL NOT NULL DEFAULT 0)""")

    # migrate: add base_unit — the unit that calories/protein/carbs/fat are
    # PER ONE OF (e.g. "cup", "oz", "g", "item"). Logged/recipe quantities are
    # multiples of this unit so portions scale linearly (0.5 cup, 2 oz, etc).
    food_cols = {r[1] for r in cur.execute("PRAGMA table_info(foods)").fetchall()}
    if "base_unit" not in food_cols:
        cur.execute("ALTER TABLE foods ADD COLUMN base_unit TEXT DEFAULT 'serving'")
        print("  DB: added base_unit column to foods (existing foods default to 'serving')")

    # meal_log table (new in v6) — logs servings of a food eaten on a date
    cur.execute("""CREATE TABLE IF NOT EXISTS meal_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        food_id INTEGER NOT NULL,
        servings REAL NOT NULL DEFAULT 1,
        meal_type TEXT NOT NULL DEFAULT 'Snack',
        logged_at TEXT DEFAULT '')""")

    # migrate: allow meal_log rows to reference a recipe instead of a food.
    # SQLite can't drop a NOT NULL constraint via ALTER, so recipe-based
    # entries use food_id=0 as a sentinel and recipe_id holds the real ref.
    meal_cols = {r[1] for r in cur.execute("PRAGMA table_info(meal_log)").fetchall()}
    if "recipe_id" not in meal_cols:
        cur.execute("ALTER TABLE meal_log ADD COLUMN recipe_id INTEGER")
        print("  DB: added recipe_id column to meal_log")

    # recipes table (new in v7) — a named combo of foods with quantities
    cur.execute("""CREATE TABLE IF NOT EXISTS recipes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        servings_made REAL NOT NULL DEFAULT 1)""")

    # recipe_ingredients table (new in v7) — links a recipe to its component foods
    cur.execute("""CREATE TABLE IF NOT EXISTS recipe_ingredients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipe_id INTEGER NOT NULL,
        food_id INTEGER NOT NULL,
        quantity REAL NOT NULL DEFAULT 1)""")

    # seed common foods if empty
    cur.execute("SELECT COUNT(*) FROM foods")
    if cur.fetchone()[0] == 0:
        # (name, serving_size label, calories, protein, carbs, fat, base_unit)
        # Macros are PER 1 base_unit — e.g. rice is per 1 cup, chicken per 1 oz.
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
        cur.executemany(
            "INSERT INTO foods(name,serving_size,calories,protein,carbs,fat,base_unit) VALUES(?,?,?,?,?,?,?)",
            DEFAULT_FOODS)

    # templates table (new in v4)
    # each template row = one set blueprint; grouped by template_id
    cur.execute("""CREATE TABLE IF NOT EXISTS templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        template_id TEXT NOT NULL,
        name TEXT NOT NULL,
        exercise TEXT NOT NULL,
        body_part TEXT NOT NULL,
        set_number INTEGER NOT NULL DEFAULT 1,
        reps INTEGER NOT NULL DEFAULT 0,
        weight REAL NOT NULL DEFAULT 0)""")

    # programs table (new in v8, revised v9) — double progression program
    cur.execute("DROP TABLE IF EXISTS program_week_overrides")
    cur.execute("DROP TABLE IF EXISTS program_exercises")
    cur.execute("DROP TABLE IF EXISTS programs")
    cur.execute("""CREATE TABLE IF NOT EXISTS programs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        weeks INTEGER NOT NULL DEFAULT 12,
        start_date TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        completed INTEGER NOT NULL DEFAULT 0,
        completed_date TEXT DEFAULT '')""")

    # program_exercises (v9) — double progression settings per exercise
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

    # seed exercises
    cur.execute("SELECT COUNT(*) FROM exercises")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO exercises(body_part,name,category) VALUES(?,?,?)", DEFAULT_EXERCISES)

    con.commit()
    con.close()

def rows_to_list(rows): return [dict(r) for r in rows]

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
        with open(HTML_PATH,"rb") as f: body=f.read()
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",len(body))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n=int(self.headers.get("Content-Length",0))
        return json.loads(self.rfile.read(n)) if n else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("Access-Control-Allow-Methods","GET,POST,PUT,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/")

        if path in ("", "/", "/liftlog.html"):
            self.send_html()
        elif path == "/api/exercises":
            con=get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,body_part,name,category,youtube_url FROM exercises ORDER BY body_part,name").fetchall()))
            con.close()
        elif path == "/api/history":
            con=get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                "FROM history ORDER BY date ASC,exercise ASC,set_number ASC").fetchall()))
            con.close()
        elif path == "/api/bodyweight":
            con=get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,weight,notes FROM bodyweight ORDER BY date ASC").fetchall()))
            con.close()
        elif path == "/api/water":
            con=get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,date,amount_oz,logged_at FROM water ORDER BY date ASC,id ASC").fetchall()))
            con.close()
        elif path == "/api/foods":
            con=get_db()
            self.send_json(rows_to_list(con.execute(
                "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit FROM foods ORDER BY name ASC").fetchall()))
            con.close()
        elif path.startswith("/api/programs"):
            parts=path.split("/")
            con=get_db()
            if len(parts)==3:
                progs=con.execute("SELECT id,name,weeks,start_date,notes,completed,completed_date FROM programs ORDER BY id DESC").fetchall()
                result=[]
                for p in progs:
                    exs=con.execute(
                        "SELECT id,day_label,exercise,body_part,sets,"
                        "rep_min,rep_max,start_weight,weight_increment,sort_order "
                        "FROM program_exercises WHERE program_id=? "
                        "ORDER BY day_label,sort_order,id",(p["id"],)).fetchall()
                    result.append({**dict(p),"exercises":[dict(e) for e in exs]})
                con.close()
                self.send_json(result)
            else:
                con.close(); self.send_error(404)
        elif path == "/api/recipes":
            con=get_db()
            recipes=con.execute("SELECT id,name,servings_made FROM recipes ORDER BY name ASC").fetchall()
            ingredients=con.execute(
                "SELECT ri.recipe_id,ri.food_id,ri.quantity,"
                "f.name,f.serving_size,f.calories,f.protein,f.carbs,f.fat,f.base_unit "
                "FROM recipe_ingredients ri JOIN foods f ON f.id=ri.food_id "
                "ORDER BY ri.recipe_id,ri.id").fetchall()
            con.close()
            # attach ingredients + computed per-serving macros to each recipe
            ing_by_recipe={}
            for row in ingredients:
                ing_by_recipe.setdefault(row["recipe_id"],[]).append(dict(row))
            result=[]
            for r in recipes:
                ings=ing_by_recipe.get(r["id"],[])
                total={"calories":0,"protein":0,"carbs":0,"fat":0}
                for ing in ings:
                    total["calories"]+=ing["calories"]*ing["quantity"]
                    total["protein"]+=ing["protein"]*ing["quantity"]
                    total["carbs"]+=ing["carbs"]*ing["quantity"]
                    total["fat"]+=ing["fat"]*ing["quantity"]
                servings=r["servings_made"] or 1
                result.append({
                    "id":r["id"],"name":r["name"],"servings_made":servings,
                    "ingredients":ings,
                    "calories":round(total["calories"]/servings,1),
                    "protein":round(total["protein"]/servings,1),
                    "carbs":round(total["carbs"]/servings,1),
                    "fat":round(total["fat"]/servings,1),
                })
            self.send_json(result)
        elif path == "/api/meals":
            con=get_db()
            # food-based entries
            food_rows=con.execute(
                "SELECT m.id,m.date,m.food_id,NULL as recipe_id,m.servings,m.meal_type,m.logged_at,"
                "f.name,f.serving_size,f.calories,f.protein,f.carbs,f.fat,f.base_unit "
                "FROM meal_log m JOIN foods f ON f.id=m.food_id "
                "WHERE m.recipe_id IS NULL").fetchall()
            # recipe-based entries — compute macros same way as /api/recipes
            recipe_rows=con.execute(
                "SELECT m.id,m.date,m.recipe_id,m.servings,m.meal_type,m.logged_at,r.name,r.servings_made "
                "FROM meal_log m JOIN recipes r ON r.id=m.recipe_id "
                "WHERE m.recipe_id IS NOT NULL").fetchall()
            recipe_macros={}
            for rr in recipe_rows:
                rid=rr["recipe_id"]
                if rid not in recipe_macros:
                    ings=con.execute(
                        "SELECT ri.quantity,f.calories,f.protein,f.carbs,f.fat "
                        "FROM recipe_ingredients ri JOIN foods f ON f.id=ri.food_id "
                        "WHERE ri.recipe_id=?",(rid,)).fetchall()
                    total={"calories":0,"protein":0,"carbs":0,"fat":0}
                    for ing in ings:
                        total["calories"]+=ing["calories"]*ing["quantity"]
                        total["protein"]+=ing["protein"]*ing["quantity"]
                        total["carbs"]+=ing["carbs"]*ing["quantity"]
                        total["fat"]+=ing["fat"]*ing["quantity"]
                    sm=rr["servings_made"] or 1
                    recipe_macros[rid]={
                        "calories":total["calories"]/sm,"protein":total["protein"]/sm,
                        "carbs":total["carbs"]/sm,"fat":total["fat"]/sm}
            merged=[dict(r) for r in food_rows]
            for rr in recipe_rows:
                m=recipe_macros[rr["recipe_id"]]
                merged.append({
                    "id":rr["id"],"date":rr["date"],"food_id":None,"recipe_id":rr["recipe_id"],
                    "servings":rr["servings"],"meal_type":rr["meal_type"],"logged_at":rr["logged_at"],
                    "name":rr["name"],"serving_size":f"{rr['servings_made']} servings recipe",
                    "calories":round(m["calories"],1),"protein":round(m["protein"],1),
                    "carbs":round(m["carbs"],1),"fat":round(m["fat"],1)})
            merged.sort(key=lambda x:(x["date"],x["id"]))
            con.close()
            self.send_json(merged)
        elif path == "/api/templates":
            con=get_db()
            rows=con.execute(
                "SELECT id,template_id,name,exercise,body_part,set_number,reps,weight "
                "FROM templates ORDER BY template_id,exercise,set_number").fetchall()
            con.close()
            # group into {template_id: {name, exercises: [{exercise,body_part,sets:[...]}]}}
            tmap={}
            for r in rows:
                tid=r["template_id"]
                if tid not in tmap: tmap[tid]={"template_id":tid,"name":r["name"],"sets":[]}
                tmap[tid]["sets"].append({
                    "exercise":r["exercise"],"body_part":r["body_part"],
                    "set_number":r["set_number"],"reps":r["reps"],"weight":r["weight"]})
            self.send_json(list(tmap.values()))
        else:
            self.send_error(404)

    def do_POST(self):
        path=urlparse(self.path).path.rstrip("/")
        data=self.read_json()

        if path=="/api/exercises":
            bp=(data.get("body_part") or "").strip()
            nm=(data.get("name") or "").strip()
            cat=(data.get("category") or "Compound").strip()
            yt=(data.get("youtube_url") or "").strip()
            if not bp or not nm:
                self.send_json({"error":"body_part and name required"},400); return
            try:
                con=get_db()
                cur=con.execute("INSERT INTO exercises(body_part,name,category,youtube_url) VALUES(?,?,?,?)",(bp,nm,cat,yt))
                new_id=cur.lastrowid; con.commit()
                row=con.execute("SELECT id,body_part,name,category,youtube_url FROM exercises WHERE id=?",(new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"Exercise already exists"},409)

        elif path=="/api/history":
            entries=data if isinstance(data,list) else [data]
            con=get_db(); inserted=[]
            from datetime import datetime as _dt
            now_str=_dt.now().strftime("%Y-%m-%d %H:%M:%S")
            for e in entries:
                cur=con.execute(
                    "INSERT INTO history(date,exercise,body_part,set_number,reps,weight,notes,logged_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (e.get("date",""),e.get("exercise",""),e.get("body_part",""),
                     int(e.get("set_number",1)),int(e.get("reps",0)),
                     float(e.get("weight",0)),e.get("notes",""),
                     e.get("logged_at") or now_str))
                inserted.append(cur.lastrowid)
            con.commit()
            rows=con.execute(
                f"SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                f"FROM history WHERE id IN ({','.join('?'*len(inserted))})",inserted).fetchall()
            con.close(); self.send_json(rows_to_list(rows),201)

        elif path=="/api/bodyweight":
            dt=(data.get("date") or "").strip()
            wt=data.get("weight")
            if not dt or wt is None:
                self.send_json({"error":"date and weight required"},400); return
            try:
                con=get_db()
                cur=con.execute(
                    "INSERT INTO bodyweight(date,weight,notes) VALUES(?,?,?) "
                    "ON CONFLICT(date) DO UPDATE SET weight=excluded.weight,notes=excluded.notes",
                    (dt,float(wt),data.get("notes","")))
                con.commit()
                row=con.execute("SELECT id,date,weight,notes FROM bodyweight WHERE date=?",(dt,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/water":
            dt=(data.get("date") or "").strip()
            amt=data.get("amount_oz")
            if not dt or amt is None:
                self.send_json({"error":"date and amount_oz required"},400); return
            try:
                from datetime import datetime as _dt
                con=get_db()
                cur=con.execute(
                    "INSERT INTO water(date,amount_oz,logged_at) VALUES(?,?,?)",
                    (dt,float(amt),_dt.now().strftime("%H:%M:%S")))
                new_id=cur.lastrowid
                con.commit()
                row=con.execute("SELECT id,date,amount_oz,logged_at FROM water WHERE id=?",(new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/foods":
            name=(data.get("name") or "").strip()
            if not name:
                self.send_json({"error":"name required"},400); return
            try:
                con=get_db()
                cur=con.execute(
                    "INSERT INTO foods(name,serving_size,calories,protein,carbs,fat,base_unit) VALUES(?,?,?,?,?,?,?)",
                    (name,
                     (data.get("serving_size") or "1 serving").strip(),
                     float(data.get("calories",0)),float(data.get("protein",0)),
                     float(data.get("carbs",0)),float(data.get("fat",0)),
                     (data.get("base_unit") or "serving").strip()))
                new_id=cur.lastrowid
                con.commit()
                row=con.execute(
                    "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit FROM foods WHERE id=?",
                    (new_id,)).fetchone()
                con.close(); self.send_json(dict(row),201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"A food with this name already exists"},409)
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/meals":
            dt=(data.get("date") or "").strip()
            food_id=data.get("food_id")
            recipe_id=data.get("recipe_id")
            servings=data.get("servings",1)
            if not dt or (food_id is None and recipe_id is None):
                self.send_json({"error":"date and food_id or recipe_id required"},400); return
            try:
                from datetime import datetime as _dt
                con=get_db()
                cur=con.execute(
                    "INSERT INTO meal_log(date,food_id,recipe_id,servings,meal_type,logged_at) VALUES(?,?,?,?,?,?)",
                    (dt, int(food_id) if food_id is not None else 0,
                     int(recipe_id) if recipe_id is not None else None,
                     float(servings),(data.get("meal_type") or "Snack").strip(),
                     _dt.now().strftime("%H:%M:%S")))
                new_id=cur.lastrowid
                con.commit()
                con.close()
                # re-fetch via the same merged logic as GET /api/meals would build —
                # simplest is to just echo back what was sent plus the new id.
                self.send_json({"id":new_id,"date":dt,"food_id":food_id,"recipe_id":recipe_id,
                    "servings":float(servings),"meal_type":data.get("meal_type") or "Snack"},201)
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/programs":
            name=(data.get("name") or "").strip()
            if not name:
                self.send_json({"error":"name required"},400); return
            try:
                con=get_db()
                cur=con.execute(
                    "INSERT INTO programs(name,weeks,start_date,notes) VALUES(?,?,?,?)",
                    (name,int(data.get("weeks",12)),
                     (data.get("start_date") or "").strip(),
                     (data.get("notes") or "").strip()))
                prog_id=cur.lastrowid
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
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/recipes":
            name=(data.get("name") or "").strip()
            servings_made=data.get("servings_made",1)
            ingredients=data.get("ingredients",[])
            if not name or not ingredients:
                self.send_json({"error":"name and at least one ingredient required"},400); return
            try:
                con=get_db()
                cur=con.execute(
                    "INSERT INTO recipes(name,servings_made) VALUES(?,?)",
                    (name,float(servings_made) or 1))
                new_id=cur.lastrowid
                for ing in ingredients:
                    con.execute(
                        "INSERT INTO recipe_ingredients(recipe_id,food_id,quantity) VALUES(?,?,?)",
                        (new_id,int(ing["food_id"]),float(ing.get("quantity",1))))
                con.commit()
                con.close()
                self.send_json({"id":new_id,"name":name},201)
            except sqlite3.IntegrityError:
                self.send_json({"error":"A recipe with this name already exists"},409)
            except Exception as ex:
                self.send_json({"error":str(ex)},500)

        elif path=="/api/templates":
            # Expects {name, sets:[{exercise,body_part,set_number,reps,weight},...]}
            import uuid
            name=(data.get("name") or "").strip()
            sets=data.get("sets",[])
            if not name or not sets:
                self.send_json({"error":"name and sets required"},400); return
            tid=str(uuid.uuid4())[:8]
            con=get_db()
            for s in sets:
                con.execute(
                    "INSERT INTO templates(template_id,name,exercise,body_part,set_number,reps,weight) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (tid,name,s.get("exercise",""),s.get("body_part",""),
                     int(s.get("set_number",1)),int(s.get("reps",0)),float(s.get("weight",0))))
            con.commit()
            con.close()
            self.send_json({"template_id":tid,"name":name},201)

        else:
            self.send_error(404)

    def do_PATCH(self):
        path=urlparse(self.path).path.rstrip("/")
        parts=path.split("/")
        data=self.read_json()
        # PATCH /api/exercises/<id>  — update youtube_url
        if len(parts)==4 and parts[1]=="api" and parts[2]=="exercises":
            try: row_id=int(parts[3])
            except ValueError: self.send_json({"error":"Invalid ID"},400); return
            yt=(data.get("youtube_url") or "").strip()
            con=get_db()
            con.execute("UPDATE exercises SET youtube_url=? WHERE id=?",(yt,row_id))
            con.commit()
            row=con.execute("SELECT id,body_part,name,category,youtube_url FROM exercises WHERE id=?",(row_id,)).fetchone()
            con.close()
            self.send_json(dict(row))

        # PATCH /api/history/<id>  — edit a single set's reps/weight/notes/date
        elif len(parts)==4 and parts[1]=="api" and parts[2]=="history":
            try: row_id=int(parts[3])
            except ValueError: self.send_json({"error":"Invalid ID"},400); return
            con=get_db()
            existing=con.execute("SELECT * FROM history WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Set not found"},404); return
            new_date   = data.get("date", existing["date"])
            new_reps   = int(data.get("reps", existing["reps"]))
            new_weight = float(data.get("weight", existing["weight"]))
            new_notes  = data.get("notes", existing["notes"])
            con.execute(
                "UPDATE history SET date=?, reps=?, weight=?, notes=? WHERE id=?",
                (new_date, new_reps, new_weight, new_notes, row_id)
            )
            con.commit()
            row=con.execute(
                "SELECT id,date,exercise,body_part,set_number,reps,weight,notes,volume,logged_at "
                "FROM history WHERE id=?", (row_id,)
            ).fetchone()
            con.close()
            self.send_json(dict(row))

        # PATCH /api/foods/<id>  — edit a food's macros/serving info
        elif len(parts)==4 and parts[1]=="api" and parts[2]=="foods":
            try: row_id=int(parts[3])
            except ValueError: self.send_json({"error":"Invalid ID"},400); return
            con=get_db()
            existing=con.execute("SELECT * FROM foods WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Food not found"},404); return
            new_name    = (data.get("name") or existing["name"]).strip()
            new_serving = (data.get("serving_size") or existing["serving_size"]).strip()
            new_cal     = float(data.get("calories", existing["calories"]))
            new_protein = float(data.get("protein", existing["protein"]))
            new_carbs   = float(data.get("carbs", existing["carbs"]))
            new_fat     = float(data.get("fat", existing["fat"]))
            new_unit    = (data.get("base_unit") or existing["base_unit"] or "serving").strip()
            try:
                con.execute(
                    "UPDATE foods SET name=?,serving_size=?,calories=?,protein=?,carbs=?,fat=?,base_unit=? WHERE id=?",
                    (new_name,new_serving,new_cal,new_protein,new_carbs,new_fat,new_unit,row_id))
                con.commit()
                row=con.execute(
                    "SELECT id,name,serving_size,calories,protein,carbs,fat,base_unit FROM foods WHERE id=?",
                    (row_id,)).fetchone()
                con.close()
                self.send_json(dict(row))
            except sqlite3.IntegrityError:
                con.close()
                self.send_json({"error":"A food with this name already exists"},409)

        # PATCH /api/programs/<id> — mark program complete or update notes
        elif len(parts)==4 and parts[1]=="api" and parts[2]=="programs":
            try: row_id=int(parts[3])
            except ValueError: self.send_json({"error":"Invalid ID"},400); return
            from datetime import date as _date
            con=get_db()
            existing=con.execute("SELECT * FROM programs WHERE id=?",(row_id,)).fetchone()
            if not existing:
                con.close(); self.send_json({"error":"Program not found"},404); return
            completed=int(data.get("completed",existing["completed"]))
            completed_date=(data.get("completed_date") or
                (_date.today().isoformat() if completed else existing["completed_date"] or ""))
            con.execute(
                "UPDATE programs SET completed=?,completed_date=? WHERE id=?",
                (completed,completed_date,row_id))
            con.commit()
            row=con.execute("SELECT id,name,weeks,start_date,notes,completed,completed_date FROM programs WHERE id=?",(row_id,)).fetchone()
            con.close()
            self.send_json(dict(row))

        else:
            self.send_error(404)

    def do_DELETE(self):
        path=urlparse(self.path).path.rstrip("/")
        parts=path.split("/")

        if len(parts)>=4 and parts[1]=="api":
            table=parts[2]

            if table=="history" and len(parts)==6 and parts[3]=="session":
                dt=parts[4]; ex=urllib.parse.unquote(parts[5])
                con=get_db()
                con.execute("DELETE FROM history WHERE date=? AND exercise=?",(dt,ex))
                con.commit(); con.close()
                self.send_json({"deleted":f"{dt}/{ex}"})

            elif table=="templates" and len(parts)==4:
                tid=parts[3]
                con=get_db()
                con.execute("DELETE FROM templates WHERE template_id=?",(tid,))
                con.commit(); con.close()
                self.send_json({"deleted":tid})

            elif table in ("exercises","history","bodyweight","water","foods") and len(parts)==4:
                try: row_id=int(parts[3])
                except ValueError: self.send_json({"error":"Invalid ID"},400); return
                con=get_db()
                con.execute(f"DELETE FROM {table} WHERE id=?",(row_id,))
                con.commit(); con.close()
                self.send_json({"deleted":row_id})

            elif table=="meals" and len(parts)==4:
                try: row_id=int(parts[3])
                except ValueError: self.send_json({"error":"Invalid ID"},400); return
                con=get_db()
                con.execute("DELETE FROM meal_log WHERE id=?",(row_id,))
                con.commit(); con.close()
                self.send_json({"deleted":row_id})

            elif table=="recipes" and len(parts)==4:
                try: row_id=int(parts[3])
                except ValueError: self.send_json({"error":"Invalid ID"},400); return
                con=get_db()
                con.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?",(row_id,))
                con.execute("DELETE FROM recipes WHERE id=?",(row_id,))
                con.commit(); con.close()
                self.send_json({"deleted":row_id})

            elif table=="programs" and len(parts)==4:
                try: row_id=int(parts[3])
                except ValueError: self.send_json({"error":"Invalid ID"},400); return
                con=get_db()
                con.execute("DELETE FROM program_exercises WHERE program_id=?",(row_id,))
                con.execute("DELETE FROM programs WHERE id=?",(row_id,))
                con.commit(); con.close()
                self.send_json({"deleted":row_id})
            else:
                self.send_error(404)
        else:
            self.send_error(404)

if __name__=="__main__":
    init_db()
    server=HTTPServer(("0.0.0.0",PORT),Handler)
    try: local_ip=os.popen("hostname -I 2>/dev/null").read().split()[0]
    except: local_ip="localhost"
    print(f"\n  🏋️  LiftLog server running")
    print(f"  Local:   http://localhost:{PORT}/liftlog.html")
    print(f"  Network: http://{local_ip}:{PORT}/liftlog.html")
    print(f"  DB:      {DB_PATH}\n")
    try: server.serve_forever()
    except KeyboardInterrupt: print("\n  Server stopped."); sys.exit(0)
